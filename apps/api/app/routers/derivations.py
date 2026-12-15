from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import Course, Question
from ..schemas import DerivationIn, DerivationOut
from ..services import derivation as derivation_service

router = APIRouter()


@router.post("/courses/{course_id}/derivations", response_model=DerivationOut)
def check_derivation(course_id: int, body: DerivationIn, db: Session = Depends(get_db)):
    """提交推导步骤 → 逐步判定 → 定位最早错误 → 反事实修复。"""
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    question = db.get(Question, body.question_id)
    if not question or question.course_id != course_id:
        raise HTTPException(404, "题目不存在")
    result = derivation_service.check(question, body.steps)
    return DerivationOut(**result)
