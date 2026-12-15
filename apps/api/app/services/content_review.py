# -*- coding: utf-8 -*-
"""内容审核与冻结：冻结课程后，模型新生成的题目先入草稿，不直接进入学习卡。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models.entities import Card, Concept, Course, Question, Stage, utcnow


def freeze_course(course: Course) -> Course:
    if course.content_frozen_at is None:
        course.content_frozen_at = utcnow()
    if not course.content_version:
        course.content_version = 1
    return course


def _ensure_question_card(db: Session, course: Course, question: Question) -> bool:
    concept = (
        db.query(Concept)
        .filter_by(course_id=course.id, code=question.concept_code)
        .first()
    )
    if concept is None:
        return False
    stage = (
        db.query(Stage)
        .filter_by(course_id=course.id, concept_id=concept.id)
        .order_by(Stage.order_index)
        .first()
    )
    if stage is None:
        return False
    cards = db.query(Card).filter_by(course_id=course.id, stage_id=stage.id).all()
    if any(
        (card.payload or {}).get("question_code") == question.code
        for card in cards
        if card.type == "question"
    ):
        return True
    summary = next((card for card in cards if card.type == "summary"), None)
    if summary is None:
        return False
    base = summary.order_index
    db.query(Card).filter(
        Card.course_id == course.id,
        Card.order_index >= base,
    ).update(
        {Card.order_index: Card.order_index + 1},
        synchronize_session=False,
    )
    db.add(
        Card(
            course_id=course.id,
            stage_id=stage.id,
            order_index=base,
            type="question",
            payload={"question_code": question.code, "concept": question.concept_code},
        )
    )
    return True


def approve_question(db: Session, course: Course, question: Question) -> Question:
    if question.review_status == "approved":
        return question
    course.content_version = max(1, (course.content_version or 1) + 1)
    question.version = course.content_version
    question.review_status = "approved"
    _ensure_question_card(db, course, question)
    db.flush()
    return question


def reject_question(question: Question) -> Question:
    question.review_status = "rejected"
    return question


def drafts(db: Session, course_id: int) -> list[Question]:
    return (
        db.query(Question)
        .filter_by(course_id=course_id, review_status="draft")
        .order_by(Question.id)
        .all()
    )
