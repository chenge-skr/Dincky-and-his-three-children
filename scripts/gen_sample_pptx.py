# -*- coding: utf-8 -*-
"""生成一份演示用的 PPTX（线性代数 3 页），用于验证 PPT 解析与自动建课。"""
from pathlib import Path

from pptx import Presentation

OUT = Path(__file__).resolve().parents[1] / "fixtures" / "uploads" / "sample-lecture.pptx"
OUT.parent.mkdir(parents=True, exist_ok=True)

prs = Presentation()
slides = [
    ("矩阵与行列式", "矩阵是一个数表；行列式是对应方阵的一个数。行列式按行展开可以化简计算。"),
    ("向量空间", "向量空间对加法和数乘封闭。线性无关的向量组构成基。"),
    ("线性方程组", "高斯消元把增广矩阵化为阶梯形，再回代求解。"),
]
for title, body in slides:
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = title
    slide.placeholders[1].text = body
prs.save(OUT)
print("wrote", OUT)
