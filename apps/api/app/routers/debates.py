from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import Concept, Course, DebateSession, Question
from ..schemas import DebateIn, DebateOut, QuestionBrief, QuestionsOut
from ..services import debate as debate_service

router = APIRouter()


@router.get("/courses/{course_id}/questions", response_model=QuestionsOut)
def list_questions(course_id: int, db: Session = Depends(get_db)):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    concepts = {
        c.code: c.name for c in db.query(Concept).filter_by(course_id=course_id).all()
    }
    questions = (
        db.query(Question).filter_by(course_id=course_id).order_by(Question.id).all()
    )
    return QuestionsOut(
        course_id=course_id,
        questions=[
            QuestionBrief(
                id=q.id,
                concept_code=q.concept_code,
                concept_name=concepts.get(q.concept_code, q.concept_code),
                stem=q.stem,
                has_derivation=bool(q.derivation),
            )
            for q in questions
        ],
    )


@router.post("/courses/{course_id}/debates", response_model=DebateOut)
def create_debate(course_id: int, body: DebateIn, db: Session = Depends(get_db)):
    """跑一次质检辩论：两方带引用、规则裁判、swap 双向。"""
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    if body.question_id is not None:
        question = db.get(Question, body.question_id)
        if not question or question.course_id != course_id:
            raise HTTPException(404, "题目不存在")
    else:
        question = (
            db.query(Question)
            .filter_by(course_id=course_id)
            .order_by(Question.id)
            .first()
        )
        if not question:
            raise HTTPException(404, "这门课还没有题目")

    result = debate_service.run(db, question)
    session = DebateSession(
        course_id=course_id,
        question_id=question.id,
        question=result["question"],
        answer=result["answer"],
        rounds=result["rounds"],
        verdict=result["verdict"],
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


@router.get("/courses/{course_id}/debates", response_model=list[DebateOut])
def list_debates(course_id: int, db: Session = Depends(get_db)):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    return (
        db.query(DebateSession)
        .filter_by(course_id=course_id)
        .order_by(DebateSession.id.desc())
        .limit(20)
        .all()
    )
