# -*- coding: utf-8 -*-
"""学科能力判断：推导批改只面向形式化/数学类主题。"""
from __future__ import annotations

import re

FORMAL_DERIVATION_PATTERN = re.compile(
    r"数学|概率|统计|线性代数|微积分|高等数学|离散|逻辑|几何|代数|数论|"
    r"形式化|形式语言|自动机|证明|推导|运筹|博弈|"
    r"\bmath|mathematics|probability|statistics|algebra|calculus|discrete|"
    r"logic|geometry|number\s*theory|theorem|proof|formal\b",
    re.I,
)


def supports_derivation(subject: str | None) -> bool:
    return bool(FORMAL_DERIVATION_PATTERN.search(subject or ""))
