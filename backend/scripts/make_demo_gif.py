"""Convert a screen recording (.mkv / .mp4) into an optimized GitHub README demo GIF.

Usage:
    backend\\.venv\\Scripts\\python.exe backend\\scripts\\make_demo_gif.py --input path\\to\\recording.mkv

Prefers ffmpeg (2-pass palettegen/paletteuse for sharp, compact GIFs) and falls
back to PyAV + Pillow if ffmpeg is not on PATH.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "docs" / "demo.gif"


def convert_with_ffmpeg(
    src: Path,
    dst: Path,
    *,
    width: int,
    fps: float,
    start: float,
    duration: float | None,
) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf = f"fps={fps},scale={width}:-1:flags=lanczos"

    with tempfile.TemporaryDirectory() as tmp:
        palette = Path(tmp) / "palette.png"
        base_args = ["ffmpeg", "-y", "-ss", str(start)]
        if duration is not None:
            base_args += ["-t", str(duration)]
        base_args += ["-i", str(src)]

        subprocess.run(
            [*base_args, "-vf", f"{vf},palettegen=stats_mode=diff", str(palette)],
            check=True,
        )
        subprocess.run(
            [
                *base_args,
                "-i",
                str(palette),
                "-lavfi",
                f"{vf} [x]; [x][1:v] paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
                str(dst),
            ],
            check=True,
        )


def convert_with_pyav(
    src: Path,
    dst: Path,
    *,
    width: int,
    fps: float,
    start: float,
    duration: float | None,
) -> None:
    import av
    from PIL import Image

    dst.parent.mkdir(parents=True, exist_ok=True)
    frames: list[Image.Image] = []
    frame_interval = 1.0 / fps
    next_t = start
    end_t = (start + duration) if duration is not None else float("inf")

    with av.open(str(src)) as container:
        stream = container.streams.video[0]
        time_base = float(stream.time_base)
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            t = frame.pts * time_base
            if t < next_t:
                continue
            if t > end_t:
                break

            img = frame.to_image()
            ratio = width / img.width
            new_h = max(1, int(round(img.height * ratio)))
            img = img.resize((width, new_h), Image.Resampling.LANCZOS)
            img = img.convert("P", palette=Image.Palette.ADAPTIVE, colors=128)
            frames.append(img)
            next_t += frame_interval

    if not frames:
        raise RuntimeError(f"No video frames extracted from {src}")

    duration_ms = int(round(1000.0 / fps))
    frames[0].save(
        dst,
        save_all=True,
        append_images=frames[1:],
        optimize=True,
        duration=duration_ms,
        loop=0,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an optimized README demo GIF.")
    parser.add_argument("--input", type=Path, required=True, help="Input .mkv/.mp4 video path")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output GIF path")
    parser.add_argument("--width", type=int, default=960, help="Output width in pixels (default: 960)")
    parser.add_argument("--fps", type=float, default=6.0, help="Frames per second (default: 6)")
    parser.add_argument("--start", type=float, default=0.0, help="Start offset in seconds (default: 0)")
    parser.add_argument("--duration", type=float, default=18.0, help="Clip duration in seconds (default: 18)")
    args = parser.parse_args()

    src = args.input.resolve()
    dst = args.output.resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Input video not found: {src}")

    if shutil.which("ffmpeg"):
        print(f"Generating {dst} with ffmpeg (width={args.width}, fps={args.fps}) ...")
        convert_with_ffmpeg(
            src, dst, width=args.width, fps=args.fps, start=args.start, duration=args.duration
        )
    else:
        print(f"ffmpeg not found on PATH; generating {dst} with PyAV + Pillow ...")
        convert_with_pyav(
            src, dst, width=args.width, fps=args.fps, start=args.start, duration=args.duration
        )

    size_mb = dst.stat().st_size / (1024 * 1024)
    print(f"Done! Saved {dst} ({size_mb:.2f} MB)")
    if size_mb > 9.5:
        print("Tip: GitHub inline GIFs work best under 10 MB. Try --width 800 --fps 5 --duration 14.")


if __name__ == "__main__":
    main()
