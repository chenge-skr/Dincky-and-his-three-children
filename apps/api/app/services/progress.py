"""每日学习量：预算与断点。业务上按“每张卡约 2 分钟”估算。"""

from datetime import date

from ..models.entities import StudyDay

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
