import secrets

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import (
    Card,
    Concept,
    ConceptEdge,
    Course,
    Evidence,
    HandoffLink,
    ShareLink,
    Stage,
    StudyState,
)
from ..schemas import (
    HandoffCreateOut,
    HandoffStateOut,
    ShareCreateOut,
    ShareEvidence,
    ShareOut,
    ShareStage,
)
from ..services.catalog import course_dimensions
from ..services.planner import build_plan
from ..services.scoring import concept_accuracy, mastery_for

router = APIRouter()


def _current_stage_id(db: Session, course_id: int) -> int | None:
    state = db.get(StudyState, course_id)
    cursor = state.cursor if state else 0
    card = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index >= cursor)
        .order_by(Card.order_index)
        .first()
    )
    return card.stage_id if card else None


@router.post("/courses/{course_id}/shares", response_model=ShareCreateOut)
def create_share(course_id: int, db: Session = Depends(get_db)):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    token = secrets.token_hex(4)
    db.add(ShareLink(token=token, course_id=course_id))
    db.commit()
    return ShareCreateOut(token=token, path=f"/share/{token}")


@router.get("/shares/{token}", response_model=ShareOut)
def read_share(token: str, db: Session = Depends(get_db)):
    """只读视图：没有写入接口，链接外的人只能看。"""
    link = db.query(ShareLink).filter_by(token=token).first()
    if not link:
        raise HTTPException(404, "分享链接不存在")
    course = db.get(Course, link.course_id)
    if not course:
        raise HTTPException(404, "课程不存在")

    concepts = db.query(Concept).filter_by(course_id=course.id).all()
    rows = [
        {"code": c.code, "name": c.name, "weight": c.weight, "minutes": c.minutes}
        for c in concepts
    ]
    edges = [
        (e.src, e.dst)
        for e in db.query(ConceptEdge).filter_by(course_id=course.id).all()
    ]
    plan = build_plan(db, course, rows, edges)
    state = db.get(StudyState, course.id)
    cursor = state.cursor if state else 0
    cards = db.query(Card).filter_by(course_id=course.id).order_by(Card.order_index).all()
    current_stage = _current_stage_id(db, course.id)

    stages: list[ShareStage] = []
    for stage in (
        db.query(Stage).filter_by(course_id=course.id).order_by(Stage.order_index).all()
    ):
        concept = next((c for c in concepts if c.id == stage.concept_id), None)
        stage_cards = [c for c in cards if c.stage_id == stage.id]
        done = sum(1 for c in stage_cards if c.order_index < cursor)
        if stage_cards and done == len(stage_cards):
            status = "done"
        elif stage.id == current_stage:
            status = "current"
        else:
            status = "locked"
        stages.append(
            ShareStage(
                stage_id=stage.id,
                concept_name=concept.name if concept else "",
                status=status,
                done_cards=done,
                total_cards=len(stage_cards),
                accuracy=concept_accuracy(db, course.id, concept.code) if concept else None,
            )
        )

    coverage = []
    for c in concepts:
        evs = db.query(Evidence).filter_by(course_id=course.id, concept_code=c.code).all()
        coverage.append(
            {
                "code": c.code,
                "name": c.name,
                "status": "ready" if evs else "gap",
                "materials": sorted({f"第 {e.page} 页" for e in evs if e.page}),
            }
        )

    evidences = [
        ShareEvidence(page=e.page, text=e.text)
        for e in db.query(Evidence)
        .filter(Evidence.course_id == course.id, Evidence.page.isnot(None))
        .order_by(Evidence.page, Evidence.id)
        .limit(6)
        .all()
    ]

    return ShareOut(
        token=token,
        course_id=course.id,
        subject=course.subject,
        goal_type=course.goal_type,
        mode=course.mode,
        budget_note=plan["budget_note"],
        stages=stages,
        mastery=mastery_for(db, course.id, course_dimensions(db, course)),
        coverage=coverage,
        evidences=evidences,
    )


@router.post("/courses/{course_id}/handoff", response_model=HandoffCreateOut)
def create_handoff(course_id: int, db: Session = Depends(get_db)):
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    token = secrets.token_hex(3)
    db.add(HandoffLink(token=token, course_id=course_id))
    db.commit()
    return HandoffCreateOut(
        token=token,
        path=f"/handoff/{token}",
        stage_id=_current_stage_id(db, course_id),
    )


@router.get("/handoff/{token}", response_model=HandoffStateOut)
def read_handoff(token: str, db: Session = Depends(get_db)):
    link = db.query(HandoffLink).filter_by(token=token).first()
    if not link:
        raise HTTPException(404, "接力码不存在")
    state = db.get(StudyState, link.course_id)
    return HandoffStateOut(
        course_id=link.course_id,
        stage_id=_current_stage_id(db, link.course_id),
        cursor=state.cursor if state else 0,
    )
