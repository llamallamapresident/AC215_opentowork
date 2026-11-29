"""Join demo.mjs's frames into one animated GIF (docs/milestone4/screenshots/demo.gif).

    uv run --with pillow python make-gif.py demo-frames ../docs/milestone4/screenshots/demo.gif

The hold times (ms per frame) are the ones demo.mjs printed; frames without one hold 1.5 s.
"""
import json
import sys
from pathlib import Path

from PIL import Image

WIDTH = 960


def main(frames_dir: str, out: str, holds_json: str | None = None) -> None:
    files = sorted(Path(frames_dir).glob("*.png"))
    holds = {Path(f["file"]).name: f["hold"] for f in json.loads(holds_json)["frames"]} if holds_json else {}
    images, durations = [], []
    for f in files:
        im = Image.open(f).convert("RGB")
        im = im.resize((WIDTH, round(im.height * WIDTH / im.width)), Image.LANCZOS)
        images.append(im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
        durations.append(holds.get(f.name, 1500))
    images[0].save(out, save_all=True, append_images=images[1:], duration=durations, loop=0, optimize=True)
    print(f"{out}: {len(images)} frames, {Path(out).stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
