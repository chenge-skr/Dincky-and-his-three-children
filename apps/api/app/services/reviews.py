# -*- coding: utf-8 -*-
"""复习队列：把错题和已掌握题排进确定性间隔复习，不依赖模型自信。"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from ..models.entities import Card, Concept, Question, Review, Stage, utcnow
from . import knowledge_tracing
from .policy import get_policy


def _is_admin_question(question: Question) -> bool:
    from .generation import is_blocked_question

    return is_blocked_question({"stem": question.stem, "options": question.options or []})


def _active(db: Session, course_id: int, question_id: int) -> Review | None:
    return (
        db.query(Review)
        .filter_by(course_id=course_id, question_id=question_id, completed=False)
        .order_by(Review.id.desc())
        .first()
    )


def schedule_after_attempt(db: Session, course, question: Question, correct: bool) -> Review:
    """答错立即到期；答对后把下一次复习按模式间隔推后。"""
    now = utcnow()
    active = _active(db, course.id, question.id)
    gap_days = max(1, int(get_policy(db, course.mode).get("review_gap_days", 3)))
    if correct:
        if active is not None:
            active.completed = True
        state = knowledge_tracing.concept_state(db, course.id, question.concept_code)
        gap_days = knowledge_tracing.review_gap_days(state, gap_days)
        fresh = Review(
            course_id=course.id,
            concept_code=question.concept_code,
            question_id=question.id,
            due_at=now + timedelta(days=gap_days),
            completed=False,
        )
        db.add(fresh)
        db.flush()
        return fresh
    if active is not None:
        active.due_at = now
        active.completed = False
        db.flush()
        return active
    fresh = Review(
        course_id=course.id,
        concept_code=question.concept_code,
        question_id=question.id,
        due_at=now,
        completed=False,
    )
    db.add(fresh)
    db.flush()
    return fresh


def due_rows(db: Session, course_id: int, limit: int = 30):
    now = utcnow()
    rows = (
        db.query(Review)
        .filter(
            Review.course_id == course_id,
            Review.completed.is_(False),
            Review.due_at <= now,
        )
        .order_by(Review.due_at, Review.id)
        .limit(limit)
        .all()
    )
    filtered = []
    for review in rows:
        question = db.get(Question, review.question_id) if review.question_id else None
        if question is not None and _is_admin_question(question):
            continue
        filtered.append(review)
    return filtered


def due_payload(db: Session, course_id: int, limit: int = 30) -> list[dict]:
    concepts = {
        concept.code: concept.name
        for concept in db.query(Concept).filter_by(course_id=course_id).all()
    }
    stages = {
        stage.concept_id: stage.id
        for stage in db.query(Stage).filter_by(course_id=course_id).all()
    }
    concept_stage = {}
    for concept in db.query(Concept).filter_by(course_id=course_id).all():
        concept_stage[concept.code] = stages.get(concept.id)
    rows = []
    seen_questions: set[int] = set()
    for review in due_rows(db, course_id, limit):
        if review.question_id in seen_questions:
            continue
        question = db.get(Question, review.question_id) if review.question_id else None
        if question is None:
            continue
        seen_questions.add(question.id)
        rows.append(
            {
                "review_id": review.id,
                "question_id": question.id,
                "concept_code": question.concept_code,
                "concept_name": concepts.get(question.concept_code, question.concept_code),
                "stem": question.stem,
                "options": [
                    {"id": option.get("id"), "text": option.get("text", "")}
                    for option in (question.options or [])
                    if isinstance(option, dict)
                ],
                "due_at": review.due_at,
                "stage_id": concept_stage.get(question.concept_code),
            }
        )
    return rows


def upcoming_count(db: Session, course_id: int) -> int:
    rows = (
        db.query(Review)
        .filter(Review.course_id == course_id, Review.completed.is_(False))
        .all()
    )
    count = 0
    for review in rows:
        question = db.get(Question, review.question_id) if review.question_id else None
        if question is not None and _is_admin_question(question):
            continue
        count += 1
    return count
