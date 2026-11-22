"""Draw numbered highlight boxes on the guide screenshots.

Usage: python annotate.py <raw_dir> <out_dir>

Reads shots.json (written by capture.mjs): for each screenshot, the boxes to
highlight in page pixels and the device scale. Each box gets a coloured outline
and a numbered badge that the guide text refers to.
"""

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HIGHLIGHT = (232, 89, 12)  # orange: stands out against the app's teal and grey
HALO = (255, 255, 255)


def font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("segoeuib.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default()


def annotate(raw: Path, out: Path, boxes: list[dict], scale: float) -> None:
    image = Image.open(raw).convert("RGB")
    draw = ImageDraw.Draw(image)
    width = max(3, round(2.2 * scale))
    radius = round(13 * scale)
    label = font(round(15 * scale))
    for box in boxes:
        x0, y0 = box["x"] * scale, box["y"] * scale
        x1, y1 = x0 + box["w"] * scale, y0 + box["h"] * scale
        draw.rounded_rectangle((x0 - 1, y0 - 1, x1 + 1, y1 + 1), radius=round(6 * scale), outline=HALO, width=width + 2)
        draw.rounded_rectangle((x0, y0, x1, y1), radius=round(6 * scale), outline=HIGHLIGHT, width=width)
        # Badge sits on the box's top-left corner (or top-right), kept inside the image.
        cx = x1 if box.get("side") == "right" else x0
        cx = min(max(cx, radius + 2), image.width - radius - 2)
        cy = min(max(y0, radius + 2), image.height - radius - 2)
        draw.ellipse((cx - radius - 2, cy - radius - 2, cx + radius + 2, cy + radius + 2), fill=HALO)
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=HIGHLIGHT)
        text = str(box["n"])
        left, top, right, bottom = draw.textbbox((0, 0), text, font=label)
        draw.text((cx - (right - left) / 2 - left, cy - (bottom - top) / 2 - top), text, fill="white", font=label)
    image.save(out, optimize=True)


def main() -> None:
    raw_dir, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((raw_dir / "shots.json").read_text(encoding="utf-8"))
    for shot_id, entry in manifest.items():
        raw = raw_dir / f"{shot_id}.png"
        if raw.exists():
            annotate(raw, out_dir / f"{shot_id}.png", entry["boxes"], entry.get("scale", 1.5))
            print("annotated", shot_id, len(entry["boxes"]))


if __name__ == "__main__":
    main()
