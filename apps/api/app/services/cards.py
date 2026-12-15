"""卡片渲染：把题目数据合并进卡片 payload，前端一次拿全。"""

from sqlalchemy.orm import Session

from ..models.entities import Card, Question


def card_to_dict(db: Session, card: Card) -> dict:
    payload = dict(card.payload or {})
    if card.type == "question":
        q = (
            db.query(Question)
            .filter_by(course_id=card.course_id, code=payload.get("question_code"))
            .first()
        )
        if q:
            payload.update(
                {
                    "question_id": q.id,
                    "stem": q.stem,
                    "options": q.options,
                    "dimension": q.dimension,
                    "concept_code": q.concept_code,
                    "citations": q.citations or [],
                    "repair_log": q.repair_log or [],
                }
            )
    return {
        "id": card.id,
        "stage_id": card.stage_id,
        "order_index": card.order_index,
        "type": card.type,
        "payload": payload,
    }
