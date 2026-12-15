from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import Card, Course, Question, Stage, StudyState
from ..schemas import CalibrationOut, ItemOut, Recommendation
from ..services import calibration as cal

router = APIRouter()


@router.get("/courses/{course_id}/calibration", response_model=CalibrationOut)
def get_calibration(course_id: int, db: Session = Depends(get_db)):
    """能力 θ、每道题的难度与信息量、待回炉数量、下一关建议。"""
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    ability = cal.ensure_ability(db, course_id)
    items: list[ItemOut] = []
    for q in db.query(Question).filter_by(course_id=course_id).all():
        item = cal.ensure_item(db, course_id, q)
        accuracy = (
            round(100.0 * item.correct_count / item.attempts, 1)
            if item.attempts
            else None
        )
        items.append(
            ItemOut(
                question_id=q.id,
                stem=q.stem,
                concept_code=q.concept_code,
                a=item.a,
                b=item.b,
                prior_b=item.prior_b,
                attempts=item.attempts,
                correct_count=item.correct_count,
                accuracy=accuracy,
                needs_rework=item.needs_rework,
                info=round(cal.information(item.a, ability.theta, item.b), 3),
            )
        )

    state = db.get(StudyState, course_id)
    cursor = state.cursor if state else 0
    card = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index >= cursor)
        .order_by(Card.order_index)
        .first()
    )
    current_stage = db.get(Stage, card.stage_id) if card else None
    rec = cal.recommend_next_stage(db, course, current_stage)
    db.commit()
    return CalibrationOut(
        course_id=course_id,
        theta=round(ability.theta, 2),
        rework_count=sum(1 for i in items if i.needs_rework),
        items=items,
        recommendation=Recommendation(**rec) if rec else None,
    )
