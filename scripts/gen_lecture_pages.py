# -*- coding: utf-8 -*-
"""按预置课包里的证据块（page + bbox）生成讲义页图片，供区域级引用高亮使用。"""
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "fixtures" / "preset-packs" / "probability-v1" / "pack.json"
OUT = ROOT / "apps" / "web" / "public" / "docs"
OUT.mkdir(parents=True, exist_ok=True)

PAGE_W, PAGE_H = 595, 842
SCALE = 2
FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"


def wrap(draw, text, font, width):
    lines, current = [], ""
    for ch in text:
        if draw.textlength(current + ch, font=font) <= width:
            current += ch
        else:
            lines.append(current)
            current = ch
    if current:
        lines.append(current)
    return lines


def main() -> None:
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    evidences = pack["resource"]["evidences"]
    by_page: dict[int, list[dict]] = {}
    for ev in evidences:
        if ev.get("gap"):
            continue
        by_page.setdefault(ev["page"], []).append(ev)

    title_font = ImageFont.truetype(FONT_BOLD, 20 * SCALE)
    body_font = ImageFont.truetype(FONT, 13 * SCALE)
    small_font = ImageFont.truetype(FONT, 10 * SCALE)

    for page, evs in sorted(by_page.items()):
        img = Image.new("RGB", (PAGE_W * SCALE, PAGE_H * SCALE), "white")
        d = ImageDraw.Draw(img)
        d.text((72 * SCALE, 52 * SCALE), "概率论期末冲刺讲义", font=title_font, fill="#111827")
        d.text(
            (72 * SCALE, 88 * SCALE),
            f"第 {page} 页 · 预置课包（人工校订）",
            font=small_font,
            fill="#6b7280",
        )
        d.line(
            [(72 * SCALE, 2 * 62 * SCALE), ((PAGE_W - 72) * SCALE, 2 * 62 * SCALE)],
            fill="#d1d5db",
        )
        for ev in evs:
            x0, y0, x1, y1 = ev["bbox"]
            width = (x1 - x0) * SCALE
            lines = wrap(d, ev["text"], body_font, width)
            y = y0 * SCALE
            for line in lines:
                if y + 26 * SCALE > y1 * SCALE and len(lines) > 1:
                    break
                d.text((x0 * SCALE, y), line, font=body_font, fill="#1f2937")
                y += 24 * SCALE
        d.text(
            (72 * SCALE, (PAGE_H - 50) * SCALE),
            f"{page}",
            font=small_font,
            fill="#9ca3af",
        )
        out = OUT / f"lecture-p{page}.png"
        img.save(out)
        print("wrote", out, len(evs), "blocks")


if __name__ == "__main__":
    main()
