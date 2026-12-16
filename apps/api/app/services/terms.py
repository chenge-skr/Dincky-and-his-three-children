# -*- coding: utf-8 -*-
"""双语术语：按课程资料生成学科重要概念及中英对照介绍。

取材料顺序：用户上传的资料 → 预置课包材料 → 其他课程材料 → 知识点名称。
模型不可用时优先回退到预置术语，自定义课至少保留知识点列表，绝不因术语生成失败拖垮课程。
"""
from __future__ import annotations

import hashlib
import os
import threading
from collections import defaultdict

from sqlalchemy.orm import Session

from ..models.entities import Concept, Course, Evidence, Resource
from . import llm
from .catalog import load_pack

TERM_SYSTEM = (
    "你是学科术语编辑。根据给定课程资料，整理这门学科中重要、常用、对理解本课程有帮助的概念。"
    "只输出 JSON：{\"terms\":[{\"zh\":\"中文术语\",\"en\":\"English term\","
    "\"note\":\"2-3 句中文概念介绍，说明定义、作用或关键区别\"}]}。"
    "要求：1) 优先覆盖资料中的主干概念，尽量覆盖大部分重要知识点，不只抄标题；"
    "2) 英文使用通行学术译名；3) note 要具体，不要空泛复述名称；"
    "4) 不要把资料没有依据的结论写成事实；5) 按由基础到进阶排序，最多 30 条。"
)
MAX_TERMS = 30
_CACHE: dict[tuple[int, str], dict] = {}
_CACHE_LOCK = threading.Lock()


def clear_course_cache(course_id: int) -> None:
    with _CACHE_LOCK:
        for key in [key for key in _CACHE if key[0] == course_id]:
            _CACHE.pop(key, None)


def _pack(course: Course) -> dict:
    if not course.pack_id or course.pack_id == "custom":
        return {}
    try:
        return load_pack(course.pack_id)
    except Exception:  # noqa: BLE001
        return {}


def _pick_source(
    db: Session, course: Course
) -> tuple[str, list[Evidence], dict, list[Concept], list[Resource], list[Resource]]:
    resources = db.query(Resource).filter_by(course_id=course.id).all()
    concepts = db.query(Concept).filter_by(course_id=course.id).all()
    pack = _pack(course)
    uploaded = [r for r in resources if r.license == "user-upload"]
    uploaded_ids = {r.id for r in uploaded}
    all_ids = {r.id for r in resources}
    if uploaded_ids:
        evidence = (
            db.query(Evidence)
            .filter(
                Evidence.course_id == course.id,
                Evidence.resource_id.in_(uploaded_ids),
            )
            .order_by(Evidence.id)
            .all()
        )
        if evidence:
            return "uploads", evidence, pack, concepts, resources, uploaded
    if pack:
        preset_ids = all_ids - uploaded_ids
        evidence = (
            db.query(Evidence)
            .filter(
                Evidence.course_id == course.id,
                Evidence.resource_id.in_(preset_ids),
            )
            .order_by(Evidence.id)
            .all()
            if preset_ids
            else []
        )
        return "preset", evidence, pack, concepts, resources, [
            r for r in resources if r.id in preset_ids
        ]
    if resources:
        evidence = (
            db.query(Evidence)
            .filter(
                Evidence.course_id == course.id,
                Evidence.resource_id.in_(all_ids),
            )
            .order_by(Evidence.id)
            .all()
        )
        if evidence:
            return "course", evidence, pack, concepts, resources, resources
    if concepts:
        return "concepts", [], pack, concepts, resources, []
    return "none", [], pack, concepts, resources, []


def _build_context(
    course: Course,
    evidence: list[Evidence],
    concepts: list[Concept],
    resources: list[Resource],
    pack: dict,
) -> str:
    concept_name = {c.code: c.name for c in concepts}
    lines = [
        f"学科：{course.subject}",
        "资料标题：" + "、".join(r.title for r in resources[:20]),
        "课程知识点：" + "、".join(c.name for c in concepts[:80]),
    ]
    if pack.get("terms"):
        lines.append(
            "预置术语参考："
            + "、".join(f"{t.get('zh')} / {t.get('en')}" for t in pack["terms"][:20])
        )
    lines.append("资料摘录：")
    grouped: dict[str, list[Evidence]] = defaultdict(list)
    for row in evidence:
        grouped[row.concept_code or f"resource:{row.resource_id}"].append(row)
    chunks: list[str] = []
    for round_index in range(4):
        for code, rows in grouped.items():
            if len(chunks) >= 80:
                break
            if round_index >= len(rows):
                continue
            row = rows[round_index]
            text = " ".join((row.text or "").split())[:240]
            if not text:
                continue
            label = concept_name.get(code, code)
            chunks.append(f"- [{label}] {text}")
        if len(chunks) >= 80:
            break
    if not chunks:
        chunks = [
            f"- {row.text[:240]}"
            for row in evidence[:80]
            if (row.text or "").strip()
        ]
    return "\n".join(lines + chunks)[:20000]


def _fingerprint(
    course: Course,
    source: str,
    evidence: list[Evidence],
    concepts: list[Concept],
    pack: dict,
) -> str:
    digest = hashlib.sha256()
    digest.update(course.subject.encode("utf-8"))
    digest.update(source.encode("utf-8"))
    digest.update(os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").encode("utf-8"))
    digest.update(str(pack.get("pack_id", course.pack_id or "")).encode("utf-8"))
    for row in evidence:
        digest.update(f"{row.id}:{row.version_hash}".encode("utf-8"))
    for concept in concepts:
        digest.update(concept.name.encode("utf-8"))
    return digest.hexdigest()


def _clean_terms(items) -> list[dict]:
    if not isinstance(items, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        zh = str(item.get("zh") or "").strip()[:80]
        en = str(item.get("en") or "").strip()[:120]
        note = str(item.get("note") or "").strip()[:500]
        if not zh or not en or zh in seen:
            continue
        seen.add(zh)
        out.append({"zh": zh, "en": en, "note": note})
        if len(out) >= MAX_TERMS:
            break
    return out


def _fallback_terms(
    source: str, concepts: list[Concept], pack: dict
) -> tuple[list[dict], str]:
    # 预置课包的术语是人工校订的双语基线；即使用户上传了补充资料，
    # 没有模型时也不应该退化成只有中文名、没有英文的空术语表。
    if pack.get("terms"):
        return (
            [
                {
                    "zh": str(t.get("zh") or ""),
                    "en": str(t.get("en") or ""),
                    "note": str(t.get("note") or ""),
                }
                for t in pack["terms"]
                if t.get("zh")
            ],
            "preset",
        )
    if concepts:
        return (
            [
                {
                    "zh": c.name,
                    "en": "",
                    "note": "模型暂时不可用：只显示本课程知识点，未生成英文对照与概念介绍。",
                }
                for c in concepts[:MAX_TERMS]
            ],
            "concepts",
        )
    return [], "none"


def build_terms(db: Session, course: Course, refresh: bool = False) -> dict:
    source, evidence, pack, concepts, resources, _used = _pick_source(db, course)
    fingerprint = _fingerprint(course, source, evidence, concepts, pack)
    if not refresh and llm.enabled():
        with _CACHE_LOCK:
            cached = _CACHE.get((course.id, fingerprint))
        if cached:
            return {**cached, "cached": True}

    generated: list[dict] = []
    if llm.enabled() and (evidence or concepts):
        context = _build_context(course, evidence, concepts, resources, pack)
        data = llm.chat_json(
            TERM_SYSTEM,
            context,
            timeout=90.0,
            max_tokens=4000,
        )
        generated = _clean_terms(data.get("terms") if isinstance(data, dict) else None)
        if generated and source != "uploads" and pack.get("terms"):
            known = {item["zh"] for item in generated}
            for item in pack["terms"]:
                zh = str(item.get("zh") or "").strip()
                if zh and zh not in known:
                    generated.append(
                        {
                            "zh": zh,
                            "en": str(item.get("en") or ""),
                            "note": str(item.get("note") or ""),
                        }
                    )
                    known.add(zh)
                if len(generated) >= MAX_TERMS:
                    break
    if generated:
        result = {
            "source": source,
            "generated_by": "llm",
            "terms": generated[:MAX_TERMS],
        }
        with _CACHE_LOCK:
            _CACHE[(course.id, fingerprint)] = result
        return {**result, "cached": False}

    terms, generated_by = _fallback_terms(source, concepts, pack)
    return {
        "source": source,
        "generated_by": generated_by,
        "terms": terms,
        "cached": False,
    }
