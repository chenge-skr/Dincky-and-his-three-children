# -*- coding: utf-8 -*-
"""知识点掌握度追踪：BKT + 时间遗忘。

只使用独立作答（help_level=0）作为观测，和证据账本口径保持一致。
同一道题只取第一条独立证据，避免重复点击或重复复习把掌握度刷高。
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models.entities import Attempt, Concept, Question, utcnow

PRIOR = 0.15
LEARN = 0.15
GUESS = 0.20
SLIP = 0.10
HALF_LIFE_DAYS = 21.0
MASTERY_THRESHOLD = 0.80
PREREQ_THRESHOLD = 0.50
MIN_MASTERY_EVIDENCE = 2


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _difficulty(question: Question | None) -> float:
    raw = getattr(question, "difficulty_prior", 2.0) if question is not None else 2.0
    try:
        return _clamp(float(raw), 1.0, 3.0)
    except (TypeError, ValueError):
        return 2.0


def _emission(question: Question | None) -> tuple[float, float]:
    """难题降低猜测概率、提高失误概率，让一次答对/答错的信息量更合理。"""
    difficulty = _difficulty(question)
    offset = difficulty - 2.0
    guess = _clamp(GUESS - 0.025 * offset, 0.08, 0.30)
    slip = _clamp(SLIP + 0.020 * offset, 0.05, 0.25)
    return guess, slip


def _decay(probability: float, days: float) -> float:
    if days <= 0:
        return probability
    retention = math.exp(-math.log(2.0) * days / HALF_LIFE_DAYS)
    # 遗忘回到课程初始先验，而不是回到 0 或 0.5。
    return _clamp(PRIOR + (probability - PRIOR) * retention, 0.01, 0.99)


def bkt_update(
    probability: float,
    correct: bool,
    *,
    question: Question | None = None,
    days: float = 0.0,
) -> float:
    """一次独立观测后的 BKT 后验（含答后学习迁移）。"""
    p = _decay(_clamp(probability), max(0.0, days))
    guess, slip = _emission(question)
    if correct:
        numerator = p * (1.0 - slip)
        denominator = numerator + (1.0 - p) * guess
    else:
        numerator = p * slip
        denominator = numerator + (1.0 - p) * (1.0 - guess)
    posterior = numerator / denominator if denominator > 0 else p
    return _clamp(posterior + (1.0 - posterior) * LEARN, 0.01, 0.99)


def mastery_label(probability: float, evidence: int) -> str:
    if evidence <= 0:
        return "未测"
    if probability >= MASTERY_THRESHOLD and evidence >= MIN_MASTERY_EVIDENCE:
        return "已掌握"
    if probability < 0.50:
        return "待加强"
    return "巩固中"


def review_interval_days(probability: float, *, evidence: int) -> int:
    """BKT 掌握概率决定下次复习间隔（天）；答错题由复习队列立即到期。"""
    if evidence <= 0:
        return 1
    if probability < 0.55:
        return 1
    if probability < 0.75:
        return 3
    if probability < 0.90:
        return 7
    return 14


def _empty_state(concept_code: str) -> dict:
    return {
        "concept_code": concept_code,
        "probability": round(PRIOR, 4),
        "mastery_percent": round(PRIOR * 100, 1),
        "confidence": 0.0,
        "evidence_count": 0,
        "tested": False,
        "provisional": True,
        "label": "未测",
        "last_attempt_at": None,
        "next_review_days": 1,
        "params": {
            "prior": PRIOR,
            "learn": LEARN,
            "guess": GUESS,
            "slip": SLIP,
            "half_life_days": HALF_LIFE_DAYS,
        },
    }


def concept_state(db: Session, course_id: int, concept_code: str) -> dict:
    """计算一个知识点的 BKT 状态；没有独立证据时返回先验而不是 0 分。"""
    if not concept_code:
        return _empty_state("")
    rows = (
        db.query(Attempt, Question)
        .join(Question, Attempt.question_id == Question.id)
        .filter(
            Attempt.course_id == course_id,
            Attempt.independent.is_(True),
            Question.concept_code == concept_code,
        )
        .order_by(Attempt.id)
        .all()
    )
    if not rows:
        return _empty_state(concept_code)

    probability = PRIOR
    previous_at: datetime | None = None
    seen_questions: set[int] = set()
    attempts = 0
    for attempt, question in rows:
        if question.id in seen_questions:
            continue
        seen_questions.add(question.id)
        attempts += 1
        days = 0.0
        attempt_at = _naive_utc(attempt.created_at)
        if previous_at is not None and attempt_at is not None:
            days = max(
                0.0,
                (attempt_at - previous_at).total_seconds() / 86400.0,
            )
        probability = bkt_update(
            probability,
            bool(attempt.correct),
            question=question,
            days=days,
        )
        if attempt_at is not None:
            previous_at = attempt_at

    # 当前时刻相对最后一次证据的遗忘。
    last_at = previous_at
    if last_at is not None:
        now_naive = _naive_utc(utcnow())
        days_since_last = max(
            0.0,
            ((now_naive or last_at) - last_at).total_seconds() / 86400.0,
        )
        probability = _decay(probability, days_since_last)
    confidence = round(1.0 - math.exp(-attempts / 2.0), 3)
    return {
        "concept_code": concept_code,
        "probability": round(probability, 4),
        "mastery_percent": round(probability * 100, 1),
        "confidence": confidence,
        "evidence_count": attempts,
        "tested": attempts > 0,
        "provisional": attempts < MIN_MASTERY_EVIDENCE,
        "label": mastery_label(probability, attempts),
        "last_attempt_at": last_at.isoformat() if last_at else None,
        "next_review_days": review_interval_days(probability, evidence=attempts),
        "params": {
            "prior": PRIOR,
            "learn": LEARN,
            "guess": GUESS,
            "slip": SLIP,
            "half_life_days": HALF_LIFE_DAYS,
        },
    }


def course_states(db: Session, course_id: int) -> dict[str, dict]:
    concepts = db.query(Concept).filter_by(course_id=course_id).all()
    return {concept.code: concept_state(db, course_id, concept.code) for concept in concepts}


def mastered(state: dict) -> bool:
    return bool(
        state.get("evidence_count", 0) >= MIN_MASTERY_EVIDENCE
        and float(state.get("probability", 0.0)) >= MASTERY_THRESHOLD
    )


def prerequisite_ready(state: dict) -> bool:
    return bool(
        state.get("tested")
        and float(state.get("probability", 0.0)) >= PREREQ_THRESHOLD
    )


def review_gap_days(state: dict, base_gap: int) -> int:
    """按 BKT 概率调整复习间隔；高掌握度延长，低掌握度提前。"""
    base = max(1, int(base_gap))
    evidence = int(state.get("evidence_count") or 0)
    if evidence <= 0:
        return base
    probability = float(state.get("probability", PRIOR))
    if probability < 0.55:
        return 1
    if probability < 0.75:
        return base
    if probability < 0.90:
        return max(base, 7)
    return max(base, 14)
