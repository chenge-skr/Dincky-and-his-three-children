# -*- coding: utf-8 -*-
"""错因分析与针对性反馈。

反馈内容是可解释的规则 + 原始证据引用；模型只在问答/内容生成环节做辅助，
不参与判分、错因归属和是否通过的结论。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models.entities import Concept, Evidence, Question, Resource
from .generation import is_admin_content_text, is_low_information_text
from .resources import resource_available

CAUSE_LABELS = {
    "confuse_conditional_with_joint": "混淆条件概率与联合概率",
    "numerator_only": "只算分子，漏除分母",
    "add_instead_of_multiply": "用加法代替乘法",
    "only_one_branch": "只考虑一条分支",
    "invalid_option": "无效选项",
    "confuse_register_addressing": "混淆寄存器寻址",
    "confuse_direct_addressing": "混淆直接寻址",
    "confuse_cf_zf": "混淆 CF 与 ZF",
    "confuse_sf_zf": "混淆 SF 与 ZF",
    "confuse_cf_of": "混淆 CF 与 OF",
    "confuse_sf_of": "混淆 SF 与 OF",
    "missed_concept": "遗漏关键概念",
    "misconception": "概念理解偏差",
    "confuse_concept": "概念混淆",
    "partial": "只覆盖了部分条件",
    "other_reason": "其他原因",
}

CAUSE_REMEDIES = {
    "confuse_conditional_with_joint": {
        "title": "先分清条件概率与联合概率",
        "text": "P(B|A) 是“在 A 已发生的前提下 B 发生”，P(A∩B) 是“两者同时发生”。前者是比值，后者是乘积的结果。",
        "target": "cond_prob",
        "action": "合上答案，用一句话分别说出 P(B|A) 和 P(A∩B) 的样本空间，再完成复测。",
    },
    "add_instead_of_multiply": {
        "title": "沿分支相乘，而不是相加",
        "text": "在树状图上，从根走到某个叶子要经过若干分支，概率是各分支条件概率相乘；只有互斥分支合并时才相加。",
        "target": "cond_prob",
        "action": "在树状图上标出当前题目要走几条分支，先写乘积再计算。",
    },
    "only_one_branch": {
        "title": "漏掉一条到达 B 的路径",
        "text": "全概率要把所有互斥且覆盖的路径都算上。先数清有几条分支能到 B，再逐条相乘后相加。",
        "target": "total_prob",
        "action": "把能到达目标的路径全部列出来，检查是否还有遗漏的互斥分支。",
    },
    "numerator_only": {
        "title": "贝叶斯要除以分母",
        "text": "P(A|B) = P(B|A)P(A) / P(B)。分子只是一条路径，分母是全部路径之和。",
        "target": "bayes",
        "action": "先单独写出分母 P(B)，确认它覆盖了所有能到达 B 的路径。",
    },
    "confuse_register_addressing": {
        "title": "先区分寄存器与内存操作数",
        "text": "寄存器寻址的操作数在寄存器里，直接寻址的操作数地址写在指令中、实际操作数在内存里。先判断操作数在哪里，再判断寻址方式。",
        "action": "逐项指出题目里每个操作数的存放位置，再重新判断寻址方式。",
    },
    "confuse_direct_addressing": {
        "title": "直接寻址不是立即数",
        "text": "直接寻址在指令中给出的是内存地址，立即数则是直接写进指令的数据。题目问“操作数在哪里”时，不要只看括号里有没有数字。",
        "action": "分别写出指令字段和实际取到的操作数，确认你判断的是地址还是数据本身。",
    },
    "confuse_cf_zf": {
        "title": "CF 与 ZF 记录的不是同一件事",
        "text": "CF 反映无符号运算的最高位进位/借位；ZF 只反映结果是否为零。结果为零不一定有进位，有进位也不一定结果为零。",
        "action": "分别计算“是否有进位”和“结果是否为零”，不要把两个条件合并成同一个判断。",
    },
    "confuse_sf_zf": {
        "title": "SF 看符号，ZF 看是否为零",
        "text": "SF 是结果的符号位；ZF 是结果全零标志。负数不一定为零，零也不一定由正数运算得到。",
        "action": "先写出结果的二进制，再分别检查最高位和是否全零。",
    },
    "confuse_cf_of": {
        "title": "CF 面向无符号，OF 面向有符号",
        "text": "CF 判断无符号数是否越过表示范围；OF 判断有符号数是否溢出。先看题目把操作数当作有符号还是无符号，再决定看哪个标志。",
        "action": "把同一道题分别按有符号、无符号计算一次，对照两个标志的含义。",
    },
    "confuse_sf_of": {
        "title": "符号位不等于溢出",
        "text": "SF 是结果本身的符号；OF 是结果是否超出有符号范围。结果变成负数不等于一定发生了有符号溢出。",
        "action": "先独立计算 OF，再看结果最高位是否变化，不要用符号直接代替溢出判断。",
    },
    "missed_concept": {
        "title": "先把缺失的定义补回来",
        "text": "你漏掉的是判断这道题所需的关键概念。先回到本关讲义或原句，把定义、条件和适用对象各写一句，再重新做一遍。",
        "action": "回到对应证据，用自己的话补全缺失概念，再完成复测。",
    },
    "misconception": {
        "title": "把结论和条件重新对齐",
        "text": "当前选项对应的理解偏离了资料中的条件限定。先找出资料原句里的“在什么条件下”以及“得到什么结论”，再检查自己的推理在哪一步跳过了条件。",
        "action": "在资料中圈出条件和结论，逐步对照自己的推理。",
    },
    "confuse_concept": {
        "title": "先做一次概念对照",
        "text": "你选中的选项与正确选项对应的是两个容易混淆的概念。先分别写出它们的定义、适用条件和典型例子，再回到题目判断它问的是哪一个。",
        "action": "完成两列概念对照表，再重新作答。",
    },
    "partial": {
        "title": "条件还没有覆盖完整",
        "text": "当前选项只覆盖了题目的一部分条件或分支。先把所有条件、分支和限制列全，再检查最终答案是否遗漏了其中任何一项。",
        "action": "把题干中的每个条件编号，逐一打勾确认后重新作答。",
    },
    "other_reason": {
        "title": "再检查一遍推理链",
        "text": "对照题干、本关讲义和证据原句，重新梳理已知条件、目标以及中间的每一步，再试一次。",
        "action": "把推理过程写成三行：已知、依据、结论，再检查有没有跳步。",
    },
}

DEFAULT_REMEDY = {
    "title": "再检查一遍",
    "text": "对照题干和本关讲义，重新梳理已知条件、目标以及对应的关键步骤，再试一次。",
    "action": "先说出卡住的是概念、条件还是计算，再重新作答。",
}


def cause_label(cause: str | None) -> str | None:
    value = (cause or "").strip()
    if not value:
        return None
    return CAUSE_LABELS.get(value, "其他原因")


def _entry(cause: str | None) -> dict:
    return CAUSE_REMEDIES.get((cause or "").strip(), DEFAULT_REMEDY)


def _evidence_citation(db: Session, course_id: int, concept_code: str) -> dict | None:
    if not concept_code:
        return None
    concept = db.query(Concept).filter_by(course_id=course_id, code=concept_code).first()
    rows = (
        db.query(Evidence)
        .filter_by(course_id=course_id, concept_code=concept_code)
        .order_by(Evidence.id)
        .all()
    )
    resources = {
        resource.id: resource
        for resource in db.query(Resource).filter_by(course_id=course_id).all()
    }
    name = concept.name if concept else ""
    best = None
    for row in rows:
        text = str(row.text or "").strip()
        if not text or not resource_available(resources.get(row.resource_id)):
            continue
        if is_admin_content_text(text) or is_low_information_text(text):
            continue
        score = 0
        if name and name in text:
            score += 2
        if len(text) >= 20:
            score += 1
        if score > 0 and (best is None or score > best[0]):
            best = (score, row)
    if best is None:
        return None
    row = best[1]
    return {
        "evidence_id": row.id,
        "page": row.page,
        "bbox": row.bbox,
        "locator": row.locator or {},
        "quote": str(row.text or "")[:180],
    }


def build_remedy(
    db: Session,
    course_id: int,
    question: Question,
    selected_option: dict | None,
    cause: str | None,
) -> dict:
    """优先使用题目自带的错因纠正；否则使用确定性的错因补救规则。"""
    selected = selected_option or {}
    base = _entry(cause)
    title = str(selected.get("remedy_title") or base["title"]).strip()
    text = str(selected.get("remedy") or base["text"]).strip() or base["text"]
    action = str(base.get("action") or "").strip()
    if action:
        text = f"{text}\n下一步：{action}"
    target = question.concept_code
    if selected.get("remedy") is None:
        concepts = {
            concept.code: concept
            for concept in db.query(Concept).filter_by(course_id=course_id).all()
        }
        if base.get("target") in concepts:
            target = base["target"]
    citation = _evidence_citation(db, course_id, target)
    return {
        "title": title,
        "text": text,
        "target": target,
        "cause": cause,
        "cause_label": cause_label(cause),
        "citations": [citation] if citation else [],
    }
