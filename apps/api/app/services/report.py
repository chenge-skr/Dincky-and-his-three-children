# -*- coding: utf-8 -*-
"""结课验收与学习报告：所有结论都从独立证据、尝试和缺口确定性计算。"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func

from ..models.entities import (
    Attempt,
    Concept,
    Evidence,
    LedgerEntry,
    Question,
    Resource,
    StudyDay,
)
from .catalog import course_dimensions, ensure_goal
from . import knowledge_tracing
from .resources import resource_available
from .reviews import due_rows, upcoming_count
from .scoring import _first_evidence_per_question, mastery_for

REQUIREMENTS = {
    "期末备考": {"min_score": 70, "min_evidence": 6},
    "考研": {"min_score": 75, "min_evidence": 8},
    "补基础": {"min_score": 60, "min_evidence": 5},
    "就业": {"min_score": 65, "min_evidence": 5},
}


def _percent(correct: int, total: int) -> float | None:
    return round(100.0 * correct / total, 1) if total else None


def _local_day(value: datetime) -> str:
    """把 UTC/naive 时间转成本地日期字符串，与 StudyDay.day 对齐。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().date().isoformat()


def _streak(active_days: set[str]) -> int:
    """从今天（或昨天）向前数连续学习天数；中断即停。"""
    if not active_days:
        return 0
    cursor = date.today()
    if cursor.isoformat() not in active_days:
        cursor -= timedelta(days=1)
        if cursor.isoformat() not in active_days:
            return 0
    days = 0
    while cursor.isoformat() in active_days:
        days += 1
        cursor -= timedelta(days=1)
    return days


def _independent_count(db, course_id: int) -> int:
    return int(
        db.query(func.count(func.distinct(Attempt.question_id)))
        .filter(Attempt.course_id == course_id, Attempt.independent.is_(True))
        .scalar()
        or 0
    )


def _unresolved_gaps(db, course_id: int) -> list[str]:
    names = {
        concept.code: concept.name
        for concept in db.query(Concept).filter_by(course_id=course_id).all()
    }
    resources = {
        resource.id: resource
        for resource in db.query(Resource).filter_by(course_id=course_id).all()
    }
    gaps = []
    for concept in db.query(Concept).filter_by(course_id=course_id).all():
        rows = db.query(Evidence).filter_by(course_id=course_id, concept_code=concept.code).all()
        if not any(resource_available(resources.get(row.resource_id)) for row in rows):
            gaps.append(names.get(concept.code, concept.name))
    return gaps


def build_report(db, course) -> dict:
    goal = ensure_goal(db, course)
    dimensions = course_dimensions(db, course)
    mastery = mastery_for(db, course.id, dimensions)
    requirement = REQUIREMENTS.get(course.goal_type, REQUIREMENTS["期末备考"])
    independent = _independent_count(db, course.id)
    total_questions = int(
        db.query(func.count(Question.id)).filter_by(course_id=course.id).scalar() or 0
    )
    attempts = (
        db.query(Attempt)
        .filter_by(course_id=course.id)
        .order_by(Attempt.id)
        .all()
    )
    ledger_rows = (
        db.query(LedgerEntry)
        .filter(LedgerEntry.course_id == course.id)
        .order_by(LedgerEntry.id)
        .all()
    )
    first_evidence = _first_evidence_per_question(ledger_rows)
    independent_attempts = [attempt for attempt in attempts if attempt.independent]
    overall = (
        round(sum(row.score for row in first_evidence) / len(first_evidence), 1)
        if first_evidence
        else None
    )
    unresolved = _unresolved_gaps(db, course.id)
    missing: list[str] = []
    for name, value in mastery.items():
        if not value["tested"]:
            missing.append(f"维度「{name}」还没有独立证据")
    if independent < requirement["min_evidence"]:
        missing.append(
            f"独立证据题数 {independent}/{requirement['min_evidence']}，还不够"
        )
    if overall is not None and overall < requirement["min_score"]:
        missing.append(
            f"综合正确率 {overall} 分，低于目标 {requirement['min_score']} 分"
        )
    if overall is None:
        missing.append("还没有任何独立作答，无法验收")
    if unresolved:
        missing.append(f"还有 {len(unresolved)} 个知识点未清缺口")
    passed = not missing
    cause_counts: dict[str, int] = {}
    for attempt in attempts:
        if attempt.correct or not attempt.error_cause:
            continue
        cause_counts[attempt.error_cause] = cause_counts.get(attempt.error_cause, 0) + 1

    # ---- 以下指标全部来自本课程 Attempt / LedgerEntry / StudyDay 真实记录 ----
    attempted_questions = len({attempt.question_id for attempt in attempts})
    wrong_questions = len(
        {attempt.question_id for attempt in attempts if not attempt.correct}
    )
    mastered_questions = sum(1 for row in first_evidence if row.score >= 100)
    first_attempt_by_question: dict[int, Attempt] = {}
    for attempt in attempts:
        first_attempt_by_question.setdefault(attempt.question_id, attempt)
    first_correct = sum(1 for attempt in first_attempt_by_question.values() if attempt.correct)

    study_days = db.query(StudyDay).filter_by(course_id=course.id).all()
    total_minutes = int(sum(row.minutes_used for row in study_days))
    total_cards = int(sum(row.cards_done for row in study_days))
    study_by_day = {row.day: row for row in study_days}
    active_days = {
        row.day
        for row in study_days
        if row.minutes_used > 0 or row.cards_done > 0
    }
    attempts_by_day: dict[str, list[Attempt]] = {}
    for attempt in attempts:
        day = _local_day(attempt.created_at)
        attempts_by_day.setdefault(day, []).append(attempt)
        active_days.add(day)

    today = date.today()
    daily = []
    for offset in range(6, -1, -1):
        day = (today - timedelta(days=offset)).isoformat()
        rows = attempts_by_day.get(day, [])
        day_study = study_by_day.get(day)
        correct = sum(1 for attempt in rows if attempt.correct)
        daily.append(
            {
                "day": day,
                "attempts": len(rows),
                "correct": correct,
                "accuracy": _percent(correct, len(rows)),
                "minutes": int(day_study.minutes_used) if day_study else 0,
                "cards": int(day_study.cards_done) if day_study else 0,
            }
        )

    evidence_by_concept: dict[str, list[LedgerEntry]] = {}
    for row in first_evidence:
        evidence_by_concept.setdefault(row.concept_code, []).append(row)
    bkt_states = knowledge_tracing.course_states(db, course.id)
    concepts = []
    for concept in (
        db.query(Concept).filter_by(course_id=course.id).order_by(Concept.id).all()
    ):
        rows = evidence_by_concept.get(concept.code, [])
        concepts.append(
            {
                "code": concept.code,
                "name": concept.name,
                "accuracy": round(sum(row.score for row in rows) / len(rows), 1)
                if rows
                else None,
                "samples": len(rows),
                "bkt": bkt_states.get(concept.code, {}),
            }
        )

    return {
        "course_id": course.id,
        "subject": course.subject,
        "goal_type": course.goal_type,
        "acceptance": goal.acceptance,
        "content_version": getattr(course, "content_version", 1) or 1,
        "passed": passed,
        "overall": overall,
        "independent_questions": independent,
        "question_count": total_questions,
        "attempt_count": len(attempts),
        "independent_attempt_count": len(independent_attempts),
        "review_due": len(due_rows(db, course.id, 200)),
        "review_upcoming": upcoming_count(db, course.id),
        "unresolved_gaps": len(unresolved),
        "unresolved_gap_names": unresolved,
        "dimensions": mastery,
        "requirements": requirement,
        "missing": missing,
        "error_causes": [
            {"cause": cause, "count": count}
            for cause, count in sorted(cause_counts.items(), key=lambda item: -item[1])
        ],
        "study_minutes": total_minutes,
        "study_cards": total_cards,
        "attempt_accuracy": _percent(
            sum(1 for attempt in attempts if attempt.correct), len(attempts)
        ),
        "independent_accuracy": _percent(
            sum(1 for attempt in independent_attempts if attempt.correct),
            len(independent_attempts),
        ),
        "first_attempt_accuracy": _percent(first_correct, len(first_attempt_by_question)),
        "attempted_questions": attempted_questions,
        "question_coverage": _percent(attempted_questions, total_questions),
        "mastered_questions": mastered_questions,
        "wrong_questions": wrong_questions,
        "average_attempts_per_question": round(
            len(attempts) / attempted_questions, 1
        )
        if attempted_questions
        else None,
        "helped_attempt_count": len(attempts) - len(independent_attempts),
        "active_days": len(active_days),
        "streak_days": _streak(active_days),
        "last_study_day": max(active_days) if active_days else None,
        "average_minutes_per_active_day": round(total_minutes / len(active_days), 1)
        if active_days
        else None,
        "daily": daily,
        "concepts": concepts,
    }
