# -*- coding: utf-8 -*-
"""演示脚本专用：从预置课包读取正确答案。

产品接口已经不再向答题卡下发 correct/error_cause（防作弊），
演示/冒烟脚本只用于概率论预置课包，所以这里按 question_code 从 fixtures 里取标准答案。
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKS = ROOT / "fixtures" / "preset-packs"


def _load_maps():
    by_code = {}
    by_stem = {}
    for pack in sorted(PACKS.glob("*/pack.json")):
        data = json.loads(pack.read_text(encoding="utf-8"))
        for question in data.get("questions", []):
            correct = next(
                (o["id"] for o in question.get("options", []) if o.get("correct")),
                None,
            )
            if not correct:
                continue
            if question.get("id"):
                by_code[question["id"]] = correct
            if question.get("stem"):
                by_stem[question["stem"]] = correct
    return by_code, by_stem


BY_CODE, BY_STEM = _load_maps()


def correct_id(payload: dict) -> str:
    code = payload.get("question_code")
    if code in BY_CODE:
        return BY_CODE[code]
    stem = payload.get("stem")
    if stem in BY_STEM:
        return BY_STEM[stem]
    raise KeyError(f"预置课包里找不到题目 {code or stem!r} 的答案")


def wrong_id(payload: dict) -> str:
    answer = correct_id(payload)
    for option in payload.get("options", []):
        if option.get("id") != answer:
            return option["id"]
    raise KeyError("题目没有可选的错误选项")
