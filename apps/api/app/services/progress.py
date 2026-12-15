"""每日学习量：预算与断点。业务上按“每张卡约 2 分钟”估算。"""

from datetime import date

from ..models.entities import Card, Concept, Question, Stage, StudyDay, StudyState

CARD_MINUTES = 2


def today_row(db, course_id: int) -> StudyDay:
    day = date.today().isoformat()
    row = db.query(StudyDay).filter_by(course_id=course_id, day=day).first()
    if not row:
        row = StudyDay(course_id=course_id, day=day, minutes_used=0, cards_done=0)
        db.add(row)
        db.flush()
    return row


def add_activity(db, course_id: int, minutes: int = CARD_MINUTES) -> StudyDay:
    row = today_row(db, course_id)
    row.minutes_used += minutes
    row.cards_done += 1
    return row


def payload(course, row: StudyDay) -> dict:
    remaining = max(0, course.daily_minutes - row.minutes_used)
    return {
        "day": row.day,
        "used_minutes": row.minutes_used,
        "daily_minutes": course.daily_minutes,
        "remaining_minutes": remaining,
        "cards_done": row.cards_done,
        "exhausted": remaining <= 0,
    }


def plan_for_today(db, course, limit: int = 6) -> list[dict]:
    """按今日剩余预算，从当前断点起安排下一批卡片。"""
    row = today_row(db, course.id)
    remaining = max(0, course.daily_minutes - row.minutes_used)
    if remaining <= 0:
        return []
    state = db.get(StudyState, course.id)
    cursor = state.cursor if state else 0
    cards = (
        db.query(Card)
        .filter(Card.course_id == course.id, Card.order_index >= cursor)
        .order_by(Card.order_index)
        .limit(limit * 2)
        .all()
    )
    concepts = {
        c.code: c.name
        for c in db.query(Concept).filter_by(course_id=course.id).all()
    }
    plan: list[dict] = []
    spent = 0
    for card in cards:
        if len(plan) >= limit or spent >= remaining:
            break
        payload = card.payload or {}
        code = payload.get("concept") or ""
        title = str(payload.get("title") or payload.get("text") or "").splitlines()
        title = (title[0] if title else "")[:50]
        if card.type == "question":
            question = (
                db.query(Question)
                .filter_by(course_id=course.id, code=payload.get("question_code"))
                .first()
            )
            if question:
                title = question.stem[:60]
        minutes = min(CARD_MINUTES, max(1, remaining - spent))
        plan.append(
            {
                "stage_id": card.stage_id,
                "concept_code": code,
                "concept_name": concepts.get(code, code),
                "card_type": card.type,
                "title": title or "本关卡片",
                "minutes": minutes,
            }
        )
        spent += minutes
    return plan
