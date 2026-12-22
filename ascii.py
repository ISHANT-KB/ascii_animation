#!/usr/bin/env python3
"""Play a video as a smooth ASCII animation in the terminal.

Zero third-party Python dependencies: uses ffmpeg/ffprobe via subprocess.
Defaults to playing `vid-eye.mp4` located next to this script.

Controls during playback:
  q / Esc / Ctrl+C   Quit
  Space              Pause / resume
  c                  Toggle truecolor / monochrome
  m                  Cycle character ramp (detailed / simple / blocks)
  i                  Invert brightness mapping
  r                  Restart from beginning
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

if os.name == "nt":
    import msvcrt

RAMPS: dict[str, str] = {
    "detailed": " .'`^\",:;Il!i><~+_-?][}{1)(|/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$",
    "simple": " .:-=+*#%@",
    "blocks": " ░▒▓█",
}
RAMP_ORDER = list(RAMPS.keys())

DEFAULT_VIDEO = Path(__file__).resolve().parent / "vid-eye.mp4"


def enable_windows_ansi() -> None:
    """Enable ANSI/VT escape sequences on Windows consoles."""
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def check_dependencies() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            sys.exit(f"Error: '{tool}' was not found on PATH. Please install FFmpeg.")


def probe_video(path: Path) -> tuple[int, int, float, float]:
    """Return (width, height, fps, duration_seconds) for the first video stream."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,r_frame_rate,avg_frame_rate,duration",
        "-show_entries",
        "format=duration",
        "-print_format",
        "json",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        sys.exit(f"Error: ffprobe failed to read '{path}'.\n{proc.stderr.strip()}")

    data = json.loads(proc.stdout)
    streams = data.get("streams") or []
    if not streams:
        sys.exit(f"Error: No video stream found in '{path}'.")

    stream = streams[0]
    width = int(stream["width"])
    height = int(stream["height"])

    fps_str = stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "24/1"
    if "/" in fps_str:
        num, den = fps_str.split("/", 1)
        fps = float(num) / float(den) if float(den) else 24.0
    else:
        fps = float(fps_str) or 24.0

    dur_raw = stream.get("duration") or (data.get("format") or {}).get("duration") or 0
    duration = float(dur_raw)
    return width, height, fps, duration


def compute_grid_size(
    src_w: int,
    src_h: int,
    max_w: int | None,
    max_h: int | None,
    char_aspect: float,
    reserve_rows: int,
) -> tuple[int, int]:
    """Compute target (cols, rows) preserving video aspect ratio in terminal cells."""
    term = shutil.get_terminal_size(fallback=(100, 32))
    avail_w = max_w if max_w else max(20, term.columns - 1)
    avail_h = max_h if max_h else max(10, term.lines - reserve_rows)

    # Display aspect ratio in character cells
    target_ratio = (src_w / src_h) / char_aspect

    if max_w and max_h:
        return max(10, max_w), max(5, max_h)

    if max_w:
        cols = max(10, max_w)
        rows = max(5, round(cols / target_ratio))
        return cols, rows

    if max_h:
        rows = max(5, max_h)
        cols = max(10, round(rows * target_ratio))
        return cols, rows

    cols = avail_w
    rows = round(cols / target_ratio)
    if rows > avail_h:
        rows = avail_h
        cols = max(10, round(rows * target_ratio))
    return max(10, cols), max(5, rows)


def build_lut(ramp: str, contrast: float, gamma: float, invert: bool) -> list[str]:
    """Precompute a 256-entry luminance -> ASCII character lookup table."""
    chars = ramp[::-1] if invert else ramp
    max_idx = len(chars) - 1
    lut: list[str] = []
    for i in range(256):
        val = i / 255.0
        # Gamma then contrast around midpoint 0.5
        if gamma != 1.0:
            val = val ** (1.0 / gamma) if val > 0 else 0.0
        if contrast != 1.0:
            val = (val - 0.5) * contrast + 0.5
        val = max(0.0, min(1.0, val))
        lut.append(chars[int(round(val * max_idx))])
    return lut


def start_ffmpeg(
    path: Path, cols: int, rows: int, fps: float, start_sec: float = 0.0
) -> subprocess.Popen[bytes]:
    """Spawn ffmpeg streaming raw RGB24 frames scaled to (cols, rows)."""
    cmd = ["ffmpeg", "-loglevel", "error"]
    if start_sec > 0.05:
        cmd += ["-ss", f"{start_sec:.3f}"]
    cmd += [
        "-i",
        str(path),
        "-vf",
        f"fps={fps:.4f},scale={cols}:{rows}:flags=area",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-an",
        "pipe:1",
    ]
    return subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=cols * rows * 3 * 4,
    )


def render_frame(
    raw: bytes,
    cols: int,
    rows: int,
    lut: list[str],
    color: bool,
    pad_left: int,
    pad_top: int,
    hud: str | None,
) -> str:
    """Convert a raw RGB24 frame buffer into an ANSI terminal frame string."""
    row_bytes = cols * 3
    prefix = " " * pad_left if pad_left > 0 else ""
    parts: list[str] = ["\x1b[H"]

    if pad_top > 0:
        parts.append("\x1b[2K\n" * pad_top)

    if not color:
        for y in range(rows):
            base = y * row_bytes
            line_chars = []
            for x in range(cols):
                idx = base + x * 3
                r = raw[idx]
                g = raw[idx + 1]
                b = raw[idx + 2]
                # ITU-R BT.709 integer luma approximation
                lum = (54 * r + 183 * g + 19 * b) >> 8
                line_chars.append(lut[lum])
            parts.append(f"{prefix}{''.join(line_chars)}\x1b[K\n")
    else:
        for y in range(rows):
            base = y * row_bytes
            out: list[str] = [prefix]
            prev_color = -1
            for x in range(cols):
                idx = base + x * 3
                r = raw[idx]
                g = raw[idx + 1]
                b = raw[idx + 2]
                lum = (54 * r + 183 * g + 19 * b) >> 8
                ch = lut[lum]
                if ch == " ":
                    out.append(" ")
                    continue
                # Slight color quantization reduces escape-code bandwidth noticeably
                # with virtually no visible banding on terminal cells.
                qr = r & 0xFC
                qg = g & 0xFC
                qb = b & 0xFC
                key = (qr << 16) | (qg << 8) | qb
                if key != prev_color:
                    out.append(f"\x1b[38;2;{qr};{qg};{qb}m")
                    prev_color = key
                out.append(ch)
            out.append("\x1b[0m\x1b[K\n")
            parts.append("".join(out))

    if hud is not None:
        parts.append(f"\x1b[0m\x1b[2m{hud}\x1b[0m\x1b[K")
    else:
        parts.append("\x1b[0m\x1b[J")

    return "".join(parts)


def read_key_nonblocking() -> str | None:
    """Return a single lowercased keypress on Windows if available, else None."""
    if os.name != "nt" or not sys.stdin.isatty():
        return None
    if not msvcrt.kbhit():
        return None
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        # Discard extended key prefix (arrows, F-keys)
        if msvcrt.kbhit():
            msvcrt.getwch()
        return None
    return ch.lower()


def play(args: argparse.Namespace) -> None:
    video_path = Path(args.video)
    if not video_path.exists():
        sys.exit(f"Error: Video file not found: {video_path}")

    check_dependencies()
    src_w, src_h, src_fps, duration = probe_video(video_path)
    fps = args.fps if args.fps is not None else src_fps
    frame_interval = 1.0 / fps

    color = not args.mono
    invert = args.invert
    ramp_idx = RAMP_ORDER.index(args.ramp)
    lut = build_lut(RAMPS[RAMP_ORDER[ramp_idx]], args.contrast, args.gamma, invert)

    is_tty = sys.stdout.isatty()
    reserve_rows = 2 if (args.hud and is_tty) else 1

    enable_windows_ansi()
    if is_tty:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    term_size = shutil.get_terminal_size(fallback=(100, 32))
    cols, rows = compute_grid_size(
        src_w, src_h, args.width, args.height, args.char_aspect, reserve_rows
    )
    pad_left = max(0, (term_size.columns - cols) // 2) if (is_tty and not args.width) else 0
    pad_top = max(0, (term_size.lines - rows - reserve_rows) // 2) if (is_tty and not args.height) else 0
    frame_bytes = cols * rows * 3

    def make_hud(elapsed: float, paused: bool) -> str | None:
        if not args.hud or not is_tty:
            return None
        state = "PAUSED" if paused else "PLAYING"
        mode = "COLOR" if color else "MONO"
        ramp_name = RAMP_ORDER[ramp_idx]
        total = f"{duration:4.1f}s" if duration > 0 else "  ?  "
        text = (
            f" {video_path.name}  {cols}x{rows} @ {fps:.1f}fps  "
            f"[{elapsed:4.1f}s/{total}]  {state}  {mode}  ramp:{ramp_name}"
            "  |  space:pause  c:color  m:ramp  i:invert  r:restart  q:quit"
        )
        return text[: max(10, term_size.columns - 1)]

    proc: subprocess.Popen[bytes] | None = None
    entered_alt = False
    try:
        if is_tty:
            # Enter alternate screen, hide cursor, clear once.
            sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[2J\x1b[H")
            sys.stdout.flush()
            entered_alt = True

        paused = False
        quit_requested = False
        last_frame_raw: bytes | None = None

        while not quit_requested:
            proc = start_ffmpeg(video_path, cols, rows, fps, start_sec=0.0)
            stdout = proc.stdout
            assert stdout is not None

            frame_idx = 0
            start_time = time.perf_counter()
            paused_at = 0.0

            while True:
                # Handle interactive keys
                while (key := read_key_nonblocking()) is not None:
                    if key in ("q", "\x1b", "\x03"):
                        quit_requested = True
                        break
                    elif key == " ":
                        paused = not paused
                        if paused:
                            paused_at = time.perf_counter()
                        else:
                            start_time += time.perf_counter() - paused_at
                        if last_frame_raw is not None:
                            elapsed = frame_idx * frame_interval
                            out = render_frame(
                                last_frame_raw,
                                cols,
                                rows,
                                lut,
                                color,
                                pad_left,
                                pad_top,
                                make_hud(elapsed, paused),
                            )
                            sys.stdout.write(out)
                            sys.stdout.flush()
                    elif key == "c":
                        color = not color
                        if paused and last_frame_raw is not None:
                            elapsed = frame_idx * frame_interval
                            sys.stdout.write(
                                render_frame(
                                    last_frame_raw,
                                    cols,
                                    rows,
                                    lut,
                                    color,
                                    pad_left,
                                    pad_top,
                                    make_hud(elapsed, paused),
                                )
                            )
                            sys.stdout.flush()
                    elif key == "m":
                        ramp_idx = (ramp_idx + 1) % len(RAMP_ORDER)
                        lut = build_lut(
                            RAMPS[RAMP_ORDER[ramp_idx]], args.contrast, args.gamma, invert
                        )
                        if paused and last_frame_raw is not None:
                            elapsed = frame_idx * frame_interval
                            sys.stdout.write(
                                render_frame(
                                    last_frame_raw,
                                    cols,
                                    rows,
                                    lut,
                                    color,
                                    pad_left,
                                    pad_top,
                                    make_hud(elapsed, paused),
                                )
                            )
                            sys.stdout.flush()
                    elif key == "i":
                        invert = not invert
                        lut = build_lut(
                            RAMPS[RAMP_ORDER[ramp_idx]], args.contrast, args.gamma, invert
                        )
                        if paused and last_frame_raw is not None:
                            elapsed = frame_idx * frame_interval
                            sys.stdout.write(
                                render_frame(
                                    last_frame_raw,
                                    cols,
                                    rows,
                                    lut,
                                    color,
                                    pad_left,
                                    pad_top,
                                    make_hud(elapsed, paused),
                                )
                            )
                            sys.stdout.flush()
                    elif key == "r":
                        paused = False
                        frame_idx = -1  # triggers break to outer loop restart
                        break

                if quit_requested or frame_idx == -1:
                    break

                # Detect terminal resize (when auto-sized)
                if is_tty and not args.width and not args.height:
                    new_term = shutil.get_terminal_size(fallback=(100, 32))
                    if new_term != term_size:
                        term_size = new_term
                        cols, rows = compute_grid_size(
                            src_w, src_h, None, None, args.char_aspect, reserve_rows
                        )
                        pad_left = max(0, (term_size.columns - cols) // 2)
                        pad_top = max(0, (term_size.lines - rows - reserve_rows) // 2)
                        frame_bytes = cols * rows * 3
                        resume_sec = frame_idx * frame_interval
                        proc.terminate()
                        proc.wait(timeout=2)
                        proc = start_ffmpeg(
                            video_path, cols, rows, fps, start_sec=resume_sec
                        )
                        stdout = proc.stdout
                        assert stdout is not None
                        start_time = time.perf_counter() - resume_sec
                        sys.stdout.write("\x1b[2J\x1b[H")
                        sys.stdout.flush()

                if paused:
                    time.sleep(0.03)
                    continue

                raw = stdout.read(frame_bytes)
                if len(raw) < frame_bytes:
                    break

                last_frame_raw = raw
                elapsed = frame_idx * frame_interval
                target_time = start_time + elapsed
                now = time.perf_counter()

                # Drop late frames so playback stays in sync with real time.
                if now - target_time > frame_interval * 1.5:
                    frame_idx += 1
                    continue

                out = render_frame(
                    raw,
                    cols,
                    rows,
                    lut,
                    color,
                    pad_left,
                    pad_top,
                    make_hud(elapsed, paused),
                )
                sys.stdout.write(out)
                sys.stdout.flush()

                frame_idx += 1
                remaining = (start_time + frame_idx * frame_interval) - time.perf_counter()
                if remaining > 0:
                    time.sleep(remaining)

            if proc is not None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                proc = None

            if args.once and frame_idx != -1:
                break

    except KeyboardInterrupt:
        pass
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        if entered_alt:
            sys.stdout.write("\x1b[0m\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render and play a video as an ASCII animation in the terminal."
    )
    parser.add_argument(
        "video",
        nargs="?",
        default=str(DEFAULT_VIDEO),
        help="Path to the video file (default: vid-eye.mp4 next to ascii.py).",
    )
    parser.add_argument("--width", type=int, default=None, help="Output width in columns.")
    parser.add_argument("--height", type=int, default=None, help="Output height in rows.")
    parser.add_argument(
        "--fps", type=float, default=None, help="Playback FPS (default: source video FPS)."
    )
    parser.add_argument(
        "--mono", action="store_true", help="Disable ANSI truecolor (classic monochrome ASCII)."
    )
    parser.add_argument(
        "--invert", action="store_true", help="Invert brightness mapping (for light themes)."
    )
    parser.add_argument(
        "--ramp",
        choices=RAMP_ORDER,
        default="detailed",
        help="ASCII character ramp (default: detailed).",
    )
    parser.add_argument(
        "--contrast",
        type=float,
        default=1.3,
        help="Contrast multiplier around midpoint (default: 1.3).",
    )
    parser.add_argument(
        "--gamma",
        type=float,
        default=1.0,
        help="Gamma correction (>1 brightens shadows, default: 1.0).",
    )
    parser.add_argument(
        "--char-aspect",
        type=float,
        default=0.5,
        help="Terminal character width/height ratio (default: 0.5).",
    )
    parser.add_argument(
        "--once", action="store_true", help="Play through once and exit instead of looping."
    )
    parser.add_argument(
        "--no-hud", dest="hud", action="store_false", help="Hide the bottom status/controls bar."
    )
    return parser.parse_args()


if __name__ == "__main__":
    play(parse_args())
