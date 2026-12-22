# ASCII Eye Animation

A terminal-based ASCII video player for Windows and other platforms. It uses FFmpeg to decode `vid-eye.mp4` and renders each frame in the terminal, with optional truecolor output and interactive controls.

## Features

- Monochrome ASCII and ANSI truecolor rendering
- Adjustable character ramps, contrast, gamma, and brightness inversion
- Interactive pause, restart, ramp, color, and quit controls
- Looping playback or a one-shot mode
- Configurable terminal output width and height

## Requirements

- Python 3.9 or newer
- FFmpeg and FFprobe available on `PATH`

FFmpeg can be installed with a package manager or downloaded from the official FFmpeg website.

## Run

From this project directory, run:

```powershell
python ascii.py
```

The included default video is `vid-eye.mp4`, located next to `ascii.py`.

To render a specific video:

```powershell
python ascii.py path/to/video.mp4
```

## Command-Line Options

```text
--width WIDTH          Output width in terminal columns
--height HEIGHT        Output height in terminal rows
--fps FPS              Playback FPS (defaults to source FPS)
--mono                 Disable ANSI truecolor
--invert               Invert brightness mapping
--ramp {detailed,simple,blocks}
                       ASCII character ramp
--contrast CONTRAST    Contrast multiplier around midpoint (default: 1.3)
--gamma GAMMA          Gamma correction (default: 1.0)
--char-aspect RATIO    Terminal character width/height ratio (default: 0.5)
--once                 Play once instead of looping
--no-hud               Hide the bottom status and controls bar
```

Show the built-in help:

```powershell
python ascii.py --help
```

## Controls

| Key | Action |
| --- | --- |
| `Space` | Pause or resume |
| `c` | Toggle truecolor and monochrome modes |
| `m` | Cycle the character ramp |
| `i` | Invert brightness mapping |
| `r` | Restart playback |
| `q`, `Esc`, or `Ctrl+C` | Quit |

## Video License

The license for `vid-eye.mp4` is according to the terms set by the person or source from whom the video was taken. Please verify those terms before redistributing or using the video. No separate license is claimed by this project for the included video.

## Source Code

The source code is provided in `ascii.py`. Review the repository license and applicable third-party terms before reuse.
