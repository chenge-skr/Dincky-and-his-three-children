# -*- coding: utf-8 -*-
"""运行期选关：先修图 + 独立掌握度 + Elo 信息量的确定性调度。

不改变编课/出题/质检逻辑；只决定下一次从哪个已经编译好的关卡开始。
当前关卡还没学完时优先继续当前关卡，避免把学习过程打断。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models.entities import (
    Card,
    Concept,
    ConceptEdge,
    Evidence,
    ItemParam,
    Question,
    Stage,
    StudyState,
)
from . import calibration, cards as cards_service, generation, llm
from .scoring import concept_accuracy


def _stage_cards(cards: list[Card], stage_id: int) -> list[Card]:
    return sorted(
        [card for card in cards if card.stage_id == stage_id],
        key=lambda card: card.order_index,
    )


def _stage_info(
    db: Session,
    course_id: int,
    concept_code: str,
    theta: float,
    items: dict[int, ItemParam],
) -> float:
    questions = (
        db.query(Question)
        .filter_by(course_id=course_id, concept_code=concept_code)
        .all()
    )
    infos = []
    for question in questions:
        item = items.get(question.id)
        if item:
            infos.append(calibration.information(item.a, theta, item.b))
        else:
            infos.append(
                calibration.information(
                    1.0, theta, calibration.prior_b(question.difficulty_prior)
                )
            )
    return sum(infos) / len(infos) if infos else 0.0


def _candidate(
    db: Session,
    course,
    stages: list[Stage],
    cards: list[Card],
    concepts: dict[int, Concept],
    prereq: dict[str, set[str]],
    min_order: int,
) -> dict | None:
    ability = calibration.ensure_ability(db, course.id)
    items = {
        item.question_id: item
        for item in db.query(ItemParam).filter_by(course_id=course.id).all()
    }
    best: dict | None = None
    for stage in stages:
        if stage.order_index < min_order:
            continue
        stage_cards = _stage_cards(cards, stage.id)
        if not stage_cards:
            continue
        concept = concepts.get(stage.concept_id)
        if not concept:
            continue
        accuracy = concept_accuracy(db, course.id, concept.code)
        if accuracy is not None and accuracy >= 80:
            continue
        if any(
            (concept_accuracy(db, course.id, code) or 0) < 60
            for code in prereq.get(concept.code, set())
        ):
            continue
        info = _stage_info(db, course.id, concept.code, ability.theta, items)
        priority = (
            2
            if stage.status == "qa_focus"
            else 1
            if stage.status == "needs_retest"
            else 0
        )
        key = (priority, info, -stage.order_index)
        if best is None or key > best["key"]:
            best = {
                "key": key,
                "stage": stage,
                "concept": concept,
                "info": round(info, 3),
                "priority": priority,
            }
    return best


def _backfill_stage(db: Session, course, stage: Stage, concept: Concept) -> None:
    """补上离线阶段缺少的 LLM 关卡内容/题目；已有模型内容则不重复调用。"""
    if course.pack_id != "custom" or not llm.enabled() or concept is None:
        return
    cards = _stage_cards(
        db.query(Card).filter_by(course_id=course.id).all(), stage.id
    )
    lecture = next((card for card in cards if card.type == "lecture"), None)
    authored = bool(lecture and (lecture.payload or {}).get("authored_by") == "llm")
    has_questions = (
        db.query(Question)
        .filter_by(course_id=course.id, concept_code=concept.code)
        .first()
        is not None
    )
    if authored and has_questions:
        return
    rows = (
        db.query(Evidence)
        .filter_by(course_id=course.id, concept_code=concept.code)
        .order_by(Evidence.id)
        .all()
    )
    if not rows:
        return
    payloads = [
        {
            "evidence_id": row.id,
            "text": row.text,
            "page": row.page,
            "bbox": row.bbox,
            "locator": row.locator or {},
        }
        for row in rows
    ]
    count = {"fast": 1, "steady": 2, "deep": 2}.get(course.mode, 2)
    generation.author_stage(
        db,
        course,
        stage,
        concept,
        payloads,
        count,
        allow_questions=not has_questions,
        allow_content=not authored,
    )
    cards_service.refresh_stage_estimate(db, stage, concept)


def select_next_stage(db: Session, course) -> dict:
    """选下一关；可能把尚未开始的未来关卡重排，让选中的关卡紧跟当前进度。"""
    state = db.get(StudyState, course.id)
    if not state:
        state = StudyState(course_id=course.id, cursor=0)
        db.add(state)
        db.flush()
    cards = (
        db.query(Card)
        .filter_by(course_id=course.id)
        .order_by(Card.order_index)
        .all()
    )
    current_card = next(
        (card for card in cards if card.order_index >= state.cursor), None
    )
    if current_card is None:
        return {
            "stage_id": None,
            "concept_code": None,
            "concept_name": None,
            "reason": "所有关卡都已经走完",
            "info": 0.0,
            "reordered": False,
        }

    stages = (
        db.query(Stage)
        .filter_by(course_id=course.id)
        .order_by(Stage.order_index)
        .all()
    )
    concepts = {
        concept.id: concept
        for concept in db.query(Concept).filter_by(course_id=course.id).all()
    }
    current_stage = next(
        (stage for stage in stages if stage.id == current_card.stage_id), None
    )
    if current_stage is None:
        return {
            "stage_id": None,
            "concept_code": None,
            "concept_name": None,
            "reason": "当前关卡缺少结构信息",
            "info": 0.0,
            "reordered": False,
        }
    stage_cards = _stage_cards(cards, current_stage.id)
    done_in_stage = sum(
        1 for card in stage_cards if card.order_index < state.cursor
    )
    current_concept = concepts.get(current_stage.concept_id)
    if 0 < done_in_stage < len(stage_cards):
        return {
            "stage_id": current_stage.id,
            "concept_code": current_concept.code if current_concept else None,
            "concept_name": current_concept.name if current_concept else None,
            "reason": "当前关卡还没学完，先继续当前关卡",
            "info": 0.0,
            "reordered": False,
        }

    edges = db.query(ConceptEdge).filter_by(course_id=course.id).all()
    prereq: dict[str, set[str]] = {}
    for edge in edges:
        prereq.setdefault(edge.dst, set()).add(edge.src)

    best = _candidate(
        db,
        course,
        stages,
        cards,
        concepts,
        prereq,
        current_stage.order_index,
    )
    if best is None:
        stage = current_stage
        concept = current_concept
        reason = "没有满足先修条件的候选关卡，保持当前顺序继续"
        reordered = False
        info = 0.0
    else:
        stage = best["stage"]
        concept = best["concept"]
        info = best["info"]
        reordered = stage.id != current_stage.id
        if best["priority"]:
            reason = (
                "先处理待复测/高频提问关卡；"
                f"当前能力下信息量 {info}，先修条件已满足"
            )
        else:
            reason = (
                f"当前能力下这一关的题目信息量最大（{info}），且先修条件已满足"
            )
        if reordered:
            future_stages = [
                item for item in stages if item.order_index >= current_stage.order_index
            ]
            ordered = [stage] + [
                item for item in future_stages if item.id != stage.id
            ]
            start_stage_order = current_stage.order_index
            for index, item in enumerate(ordered):
                item.order_index = start_stage_order + index
            cards_by_stage = {
                item.id: _stage_cards(cards, item.id) for item in ordered
            }
            future_cards = [
                card for item in ordered for card in cards_by_stage[item.id]
            ]
            # 理论上不会有漏网卡片；保留它们，避免数据丢失。
            included = {card.id for card in future_cards}
            future_cards.extend(
                card
                for card in cards
                if card.order_index >= current_card.order_index
                and card.id not in included
            )
            start_card_order = current_card.order_index
            for index, card in enumerate(future_cards):
                card.order_index = start_card_order + index
            state.cursor = start_card_order
            state.pending_help_level = 0

    # 已经进入关卡但尚未由模型编撰时，补本关内容与题目；一个阶段只补一次。
    _backfill_stage(db, course, stage, concept)
    db.commit()
    return {
        "stage_id": stage.id,
        "concept_code": concept.code if concept else None,
        "concept_name": concept.name if concept else None,
        "reason": reason,
        "info": round(info, 3),
        "reordered": reordered,
    }
