# -*- coding: utf-8 -*-
"""生成 PWA 图标（192 / 512）。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "apps" / "web" / "public" / "icons"
OUT.mkdir(parents=True, exist_ok=True)
FONT = "C:/Windows/Fonts/msyhbd.ttc"


def make(size: int, path: Path) -> None:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    radius = int(size * 0.22)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill="#0f172a")
    font = ImageFont.truetype(FONT, int(size * 0.52))
    text = "学"
    box = d.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], (size - h) / 2 - box[1]), text, font=font, fill="#ffffff")
    img.save(path)
    print("wrote", path)


if __name__ == "__main__":
    make(192, OUT / "icon-192.png")
    make(512, OUT / "icon-512.png")
