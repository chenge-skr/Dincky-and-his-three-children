# -*- coding: utf-8 -*-
"""结课验收与学习报告：所有结论都从独立证据、尝试和缺口确定性计算。"""
from __future__ import annotations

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
from .resources import resource_available
from .reviews import due_rows, upcoming_count
from .scoring import _first_evidence_per_question, mastery_for

REQUIREMENTS = {
    "期末备考": {"min_score": 70, "min_evidence": 6},
    "考研": {"min_score": 75, "min_evidence": 8},
    "补基础": {"min_score": 60, "min_evidence": 5},
    "就业": {"min_score": 65, "min_evidence": 5},
}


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
    attempts = db.query(Attempt).filter_by(course_id=course.id).all()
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
        "study_minutes": int(sum(row.minutes_used for row in db.query(StudyDay).filter_by(course_id=course.id).all())),
        "study_cards": int(sum(row.cards_done for row in db.query(StudyDay).filter_by(course_id=course.id).all())),
    }
