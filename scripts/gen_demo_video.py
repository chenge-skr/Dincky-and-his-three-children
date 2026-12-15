# -*- coding: utf-8 -*-
"""生成示例讲课视频：用 Pillow 画每一段的画面，再用 ffmpeg 合成 MP4。"""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
OUT_DIR = Path(r"D:\软件创新大赛\apps\web\public\videos")
OUT_DIR.mkdir(parents=True, exist_ok=True)

# (开始ms, 结束ms, 字幕, 画面补充)
SEGMENTS = [
    (0, 12000, "这一讲我们把条件概率画成树状图，先看第一层分支。", ""),
    (12000, 30000, "从根出发，两条互斥的分支分别通向第一类来源和第二类来源。", "根 → 来源1 (0.6) / 来源2 (0.4)"),
    (30000, 52000, "第一类来源占 0.6，第二类占 0.4，这是先验。", "P(来源1)=0.6   P(来源2)=0.4"),
    (52000, 66000, "每条分支上再乘上对应的次品率，都是 0.2。", "P(次品|来源1)=0.2   P(次品|来源2)=0.2"),
    (66000, 82000, "注意这里是把条件概率缩小样本空间，所以是相乘而不是相加。", "P(B|A) = P(A∩B) / P(A)"),
    (82000, 101000, "现在看来到 B 的两条路径：上面是 0.12，下面是 0.08。", "路径一 0.6×0.2=0.12   路径二 0.4×0.2=0.08"),
    (101000, 118000, "那么 B 发生的概率，就是这两条互斥路径相加，0.12 加 0.08 等于 0.20。", "P(B) = 0.12 + 0.08 = 0.20"),
    (118000, 136000, "这一步就是全概率公式，分母的来源在这里。", "P(B) = Σ P(B|Ai)·P(Ai)"),
    (136000, 152000, "接下来要做贝叶斯：已知结果是 B，反过来问它来自第一类的概率。", "求 P(来源1 | B)"),
    (152000, 170000, "分子只用一条路径 0.12，分母是全部路径 0.20，所以是 0.60。", "P(来源1|B) = 0.12 / 0.20 = 0.60"),
    (170000, 188000, "很多同学只写 0.12，就是忘了除以分母。", "✗ 0.12        ✓ 0.12 / 0.20"),
    (188000, 210000, "小结：先数路径，再相乘，最后相加。", "数路径 → 相乘 → 相加"),
]


def mmss(ms: int) -> str:
    total = ms // 1000
    return f"{total // 60:02d}:{total % 60:02d}"


def wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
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


def render(index: int, subtitle: str, formula: str, start_ms: int, end_ms: int) -> Path:
    img = Image.new("RGB", (W, H), "#0b1220")
    d = ImageDraw.Draw(img)
    for x in range(0, W, 80):
        d.line([(x, 0), (x, H)], fill="#111c33", width=1)
    for y in range(0, H, 80):
        d.line([(0, y), (W, y)], fill="#111c33", width=1)

    f_small = ImageFont.truetype(FONT, 26)
    f_title = ImageFont.truetype(FONT_BOLD, 34)
    f_body = ImageFont.truetype(FONT, 40)
    f_formula = ImageFont.truetype(FONT_BOLD, 46)
    f_time = ImageFont.truetype(FONT, 24)

    d.text((60, 44), "概率论 · 第 3 讲  树状图与贝叶斯", font=f_title, fill="#e2e8f0")
    d.text((60, 96), "示例课包 · 人工校订", font=f_small, fill="#64748b")

    y = 220
    for line in wrap(d, subtitle, f_body, W - 140):
        d.text((60, y), line, font=f_body, fill="#f1f5f9")
        y += 58

    if formula:
        box_top = max(y + 24, 430)
        d.rounded_rectangle([60, box_top, W - 60, box_top + 120], radius=14, fill="#132a4a", outline="#1e40af")
        d.text((90, box_top + 34), formula, font=f_formula, fill="#93c5fd")

    d.text((W - 180, H - 56), f"{mmss(start_ms)} / {mmss(end_ms)}", font=f_time, fill="#475569")
    d.text((60, H - 56), f"#{index + 1:02d}", font=f_time, fill="#334155")

    path = Path(tempfile.mkdtemp()) / f"frame{index:02d}.png"
    img.save(path)
    return path


def main() -> None:
    frames = []
    for i, (start, end, subtitle, formula) in enumerate(SEGMENTS):
        frames.append((render(i, subtitle, formula, start, end), end - start))

    out = OUT_DIR / "probability-lecture.mp4"
    cmd = ["ffmpeg", "-y"]
    for path, duration_ms in frames:
        cmd += ["-loop", "1", "-t", f"{duration_ms / 1000:.3f}", "-i", str(path)]
    streams = "".join(f"[{i}:v]" for i in range(len(frames)))
    cmd += [
        "-filter_complex",
        f"{streams}concat=n={len(frames)}:v=1:a=0,fps=25,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
        "-movflags", "+faststart",
        str(out),
    ]
    print("running:", " ".join(cmd))
    subprocess.run(cmd, check=True, capture_output=True)
    print("wrote", out, out.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
