from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import Course, Message
from ..schemas import MessageOut, MessagesOut, QaOut, QuestionIn
from ..services import qa as qa_service

router = APIRouter()


@router.post("/courses/{course_id}/messages", response_model=QaOut)
def ask(course_id: int, body: QuestionIn, db: Session = Depends(get_db)):
    """课内问答：有证据才回答并给引用；没有就拒答并记缺口。"""
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    return QaOut(**qa_service.ask(db, course, body.question))


@router.get("/courses/{course_id}/messages", response_model=MessagesOut)
def history(course_id: int, db: Session = Depends(get_db)):
    rows = (
        db.query(Message)
        .filter_by(course_id=course_id)
        .order_by(Message.id.desc())
        .limit(60)
        .all()
    )
    msgs = [MessageOut.model_validate(m) for m in rows if (m.meta or {}).get("kind") == "qa"]
    return MessagesOut(course_id=course_id, messages=list(reversed(msgs)))
