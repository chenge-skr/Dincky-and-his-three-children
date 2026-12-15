from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import Course, Resource, SubtitleCue
from ..schemas import AskVideoIn, AskVideoOut, Citation, CueOut, CuesOut, VideoOut, VideosOut
from ..services import video as video_service

router = APIRouter()


@router.get("/courses/{course_id}/videos", response_model=VideosOut)
def list_videos(course_id: int, db: Session = Depends(get_db)):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    rows = db.query(Resource).filter_by(course_id=course_id, kind="video").all()
    videos = []
    for r in rows:
        cue_count = db.query(SubtitleCue).filter_by(resource_id=r.id).count()
        videos.append(
            VideoOut(
                resource_id=r.id,
                title=r.title,
                duration_ms=r.duration_ms,
                cue_count=cue_count,
                src=r.url or "",
            )
        )
    return VideosOut(course_id=course_id, videos=videos)


@router.get("/videos/{resource_id}/cues", response_model=CuesOut)
def list_cues(resource_id: int, db: Session = Depends(get_db)):
    resource = db.get(Resource, resource_id)
    if not resource or resource.kind != "video":
        raise HTTPException(404, "视频不存在")
    cues = (
        db.query(SubtitleCue)
        .filter_by(resource_id=resource_id)
        .order_by(SubtitleCue.t_start)
        .all()
    )
    return CuesOut(
        resource_id=resource_id,
        duration_ms=resource.duration_ms,
        cues=[
            CueOut(id=c.id, t_start=c.t_start, t_end=c.t_end, text=c.text) for c in cues
        ],
    )


@router.post("/courses/{course_id}/videos/ask", response_model=AskVideoOut)
def ask_video(course_id: int, body: AskVideoIn, db: Session = Depends(get_db)):
    """暂停提问：帧文字 + 暂停前 40 秒字幕 + 当前关上下文，回答必须带引用。"""
    resource = db.get(Resource, body.resource_id)
    if not resource or resource.course_id != course_id or resource.kind != "video":
        raise HTTPException(404, "视频不存在")
    result = video_service.ask(db, resource, body.t_ms, body.question)
    return AskVideoOut(
        mode=result["mode"],
        declined=result["declined"],
        answer=result["answer"],
        citations=[Citation(**c) for c in result["citations"]],
    )

