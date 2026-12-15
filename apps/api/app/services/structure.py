# -*- coding: utf-8 -*-
"""结构整理：只处理当前关卡之后的近似概念，先预览，再合并证据/题目/卡片。"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..models.entities import (
    Attempt,
    Card,
    Concept,
    ConceptEdge,
    Course,
    Evidence,
    Question,
    Stage,
    StudyState,
)
from .material import normalize_title


def _base_name(name: str) -> str:
    value = normalize_title(name or "")
    value = re.sub(r"^例题?\s*\d*(?:\.\d+)?\s*", "", value)
    value = re.sub(r"(?:[\-－—/]\s*\d+/\d+|[\-－—]\s*\d+|第\s*\d+\s*[题节章])$", "", value)
    return value.strip()


def _current_order(db: Session, course_id: int) -> tuple[int | None, int | None]:
    state = db.get(StudyState, course_id)
    cursor = state.cursor if state else 0
    card = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index >= cursor)
        .order_by(Card.order_index)
        .first()
    )
    if card is None:
        return None, None
    stage = db.get(Stage, card.stage_id)
    return (stage.order_index if stage else None, card.id)


def _eligible(db: Session, course_id: int) -> tuple[Stage | None, list[tuple[Stage, Concept]]]:
    current_order, active_card_id = _current_order(db, course_id)
    concepts = {
        concept.id: concept
        for concept in db.query(Concept).filter_by(course_id=course_id).all()
    }
    attempted = {
        row[0]
        for row in (
            db.query(Question.concept_code)
            .join(Attempt, Attempt.question_id == Question.id)
            .filter(Question.course_id == course_id)
            .all()
        )
    }
    rows = []
    for stage in db.query(Stage).filter_by(course_id=course_id).order_by(Stage.order_index).all():
        if current_order is not None and stage.order_index <= current_order:
            continue
        if current_order is None:
            continue
        concept = concepts.get(stage.concept_id)
        if concept is None or concept.code in attempted:
            continue
        rows.append((stage, concept))
    current = db.query(Stage).filter_by(course_id=course_id, order_index=current_order).first() if current_order is not None else None
    return current, rows


def preview(db: Session, course: Course) -> dict:
    current, rows = _eligible(db, course.id)
    buckets: dict[str, list[tuple[Stage, Concept]]] = {}
    for stage, concept in rows:
        key = _base_name(concept.name)
        if len(key) >= 2:
            buckets.setdefault(key, []).append((stage, concept))
    groups = []
    for key, members in buckets.items():
        if len(members) < 2:
            continue
        members.sort(key=lambda item: (item[0].order_index, item[0].id))
        keep_stage, keep_concept = members[0]
        groups.append(
            {
                "key": key,
                "keep": {
                    "stage_id": keep_stage.id,
                    "concept_code": keep_concept.code,
                    "name": keep_concept.name,
                    "order": keep_stage.order_index,
                },
                "merge": [
                    {
                        "stage_id": stage.id,
                        "concept_code": concept.code,
                        "name": concept.name,
                        "order": stage.order_index,
                    }
                    for stage, concept in members[1:]
                ],
            }
        )
    return {
        "course_id": course.id,
        "current_stage_id": current.id if current else None,
        "groups": groups,
        "eligible": len(rows),
    }


def apply(db: Session, course: Course) -> dict:
    plan = preview(db, course)
    if not plan["groups"]:
        return {"merged_groups": 0, "merged_stages": 0}
    active_card_id = _current_order(db, course.id)[1]
    state = db.get(StudyState, course.id)
    cards = db.query(Card).filter_by(course_id=course.id).all()
    next_order = max((card.order_index for card in cards), default=-1) + 1
    merged_stages = 0
    for group in plan["groups"]:
        keep_code = group["keep"]["concept_code"]
        keep_stage = db.get(Stage, group["keep"]["stage_id"])
        if keep_stage is None:
            continue
        for member in group["merge"]:
            secondary = db.get(Stage, member["stage_id"])
            if secondary is None:
                continue
            # 迁移证据与题目
            db.query(Evidence).filter_by(
                course_id=course.id, concept_code=member["concept_code"]
            ).update({Evidence.concept_code: keep_code}, synchronize_session=False)
            db.query(Question).filter_by(
                course_id=course.id, concept_code=member["concept_code"]
            ).update({Question.concept_code: keep_code}, synchronize_session=False)
            # 迁移卡片，保留内容，统一挂到保留关卡
            secondary_cards = (
                db.query(Card)
                .filter_by(course_id=course.id, stage_id=secondary.id)
                .order_by(Card.order_index)
                .all()
            )
            for card in secondary_cards:
                card.stage_id = keep_stage.id
                payload = dict(card.payload or {})
                if payload.get("concept") == member["concept_code"]:
                    payload["concept"] = keep_code
                    card.payload = payload
                card.order_index = next_order
                next_order += 1
            # 迁移先修边
            for edge in (
                db.query(ConceptEdge)
                .filter_by(course_id=course.id)
                .filter((ConceptEdge.src == member["concept_code"]) | (ConceptEdge.dst == member["concept_code"]))
                .all()
            ):
                if edge.src == member["concept_code"]:
                    edge.src = keep_code
                if edge.dst == member["concept_code"]:
                    edge.dst = keep_code
                if edge.src == edge.dst:
                    db.delete(edge)
            secondary_concept = (
                db.query(Concept)
                .filter_by(course_id=course.id, code=member["concept_code"])
                .first()
            )
            db.delete(secondary)
            db.flush()
            if secondary_concept is not None:
                db.delete(secondary_concept)
            merged_stages += 1
        db.flush()
    # 卡片和关卡重新编号，保持原有相对顺序；保留当前卡位置
    all_stages = db.query(Stage).filter_by(course_id=course.id).order_by(Stage.order_index, Stage.id).all()
    for index, stage in enumerate(all_stages):
        stage.order_index = index
    stage_order = {stage.id: stage.order_index for stage in all_stages}
    all_cards = db.query(Card).filter_by(course_id=course.id).all()
    for index, card in enumerate(
        sorted(
            all_cards,
            key=lambda card: (stage_order.get(card.stage_id, 10**9), card.order_index, card.id),
        )
    ):
        card.order_index = index
    if state is not None and active_card_id is not None:
        current_card = db.get(Card, active_card_id)
        if current_card is not None:
            state.cursor = current_card.order_index
    db.commit()
    return {"merged_groups": len(plan["groups"]), "merged_stages": merged_stages}
