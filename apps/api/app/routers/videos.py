import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import Course, GapEvent, Message, Resource, SubtitleCue
from ..schemas import AskVideoIn, AskVideoOut, Citation, CueOut, CuesOut, VideoOut, VideosOut
from ..services import video as video_service
from ..services import video_jobs, video_retrieval

router = APIRouter()


@router.get("/courses/{course_id}/videos", response_model=VideosOut)
def list_videos(course_id: int, db: Session = Depends(get_db)):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    rows = db.query(Resource).filter_by(course_id=course_id, kind="video").all()
    videos = []
    for r in rows:
        cue_count = db.query(SubtitleCue).filter_by(resource_id=r.id).count()
        state = (r.meta or {}).get("video_index") or {}
        videos.append(
            VideoOut(
                resource_id=r.id,
                title=r.title,
                duration_ms=r.duration_ms,
                cue_count=cue_count,
                src=f"/api/courses/{course_id}/videos/{r.id}/media" if r.license == "user-upload" else r.url or "",
                index_status=state.get("status", "unindexed"),
                index_phase=state.get("phase"),
                index_metrics=state.get("metrics") or {},
                index_warnings=state.get("warnings") or [],
                index_error=state.get("error"),
            )
        )
    return VideosOut(course_id=course_id, videos=videos)


def _resource(db, course_id, resource_id):
    resource = db.get(Resource, resource_id)
    if not resource or resource.course_id != course_id or resource.kind != "video":
        raise HTTPException(404, "视频不存在")
    return resource


@router.post("/courses/{course_id}/videos/{resource_id}/index")
def retry_index(course_id: int, resource_id: int, db: Session = Depends(get_db)):
    resource = _resource(db, course_id, resource_id)
    if video_jobs.local_path(resource) is None:
        raise HTTPException(422, "只有本地可读取上传视频能建立索引")
    queued = video_jobs.enqueue(db, resource, retry=True)
    return {"queued": queued, "status": (resource.meta or {}).get("video_index", {}).get("status")}


@router.get("/courses/{course_id}/videos/{resource_id}/timeline")
def video_timeline(course_id: int, resource_id: int, db: Session = Depends(get_db)):
    resource = _resource(db, course_id, resource_id)
    index = video_jobs.load_index(resource)
    state = (resource.meta or {}).get("video_index") or {}
    if not index:
        return {"status": state.get("status", "unindexed"), "segments": [], "frames": []}
    return {"status": state.get("status"), "metrics": index["metrics"], "segments": [
        {key: segment[key] for key in ("id", "start", "end", "frame_ids", "links", "gates", "text")} for segment in index["segments"]],
        "frames": [{**{key: frame[key] for key in ("id", "t", "score", "lines")},
                    "rule_score": frame.get("rule_score"), "gain_probability": frame.get("gain_probability"), "structured": frame.get("structured", [])} for frame in index["frames"]],
        "knowledge_anchors": [{key: anchor[key] for key in ("id", "segment_ids", "terms")} for anchor in index.get("knowledge_anchors", [])]}


@router.get("/courses/{course_id}/videos/{resource_id}/frames/{generation}/{filename}")
def video_frame(course_id: int, resource_id: int, generation: str, filename: str, db: Session = Depends(get_db)):
    resource = _resource(db, course_id, resource_id)
    if resource.license != "user-upload" or not re.fullmatch(r"[a-f0-9]{32}", generation) or not re.fullmatch(r"(?:frame-\d+|query-[a-f0-9]{16})\.jpg", filename):
        raise HTTPException(404, "画面不存在")
    directory = video_jobs.UPLOADS / str(course_id) / f"video-{resource_id}" / generation
    target = (directory / filename).resolve()
    if target.parent != directory.resolve() or not target.is_file():
        raise HTTPException(404, "画面不存在")
    return FileResponse(target, media_type="image/jpeg")


@router.get("/courses/{course_id}/videos/{resource_id}/media")
def video_media(course_id: int, resource_id: int, request: Request, db: Session = Depends(get_db)):
    resource = _resource(db, course_id, resource_id)
    path = video_jobs.local_path(resource)
    if path is None:
        raise HTTPException(404, "视频文件不存在")
    size = path.stat().st_size
    media_type = {".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".mkv": "video/x-matroska"}.get(path.suffix.lower(), "application/octet-stream")
    header = request.headers.get("range")
    if not header:
        return FileResponse(path, media_type=media_type, headers={"Accept-Ranges": "bytes"})
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
    if not match or not size or not (match[1] or match[2]):
        raise HTTPException(416, "无效视频范围", headers={"Content-Range": f"bytes */{size}"})
    start = int(match[1]) if match[1] else max(0, size - int(match[2]))
    end = min(size - 1, int(match[2])) if match[1] and match[2] else size - 1
    if start > end or start >= size:
        raise HTTPException(416, "无效视频范围", headers={"Content-Range": f"bytes */{size}"})
    def chunks():
        with path.open("rb") as file:
            file.seek(start)
            remaining = end - start + 1
            while remaining:
                chunk = file.read(min(512 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
    return StreamingResponse(chunks(), status_code=206, media_type=media_type, headers={"Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(end-start+1)})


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
    try:
        bbox = video_retrieval.valid_bbox(body.bbox)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    result = video_service.ask(db, resource, body.t_ms, body.question, bbox, explain=body.explain)
    if resource.license == "user-upload" and video_jobs.directory_for(resource):
        from ..services.catalog import ensure_conversation
        from ..services.qa import _concept_of

        course = db.get(Course, course_id)
        conversation = ensure_conversation(db, course)
        meta = {"kind": "video_qa", "conversation_id": conversation.id, "resource_id": resource.id, "t_ms": body.t_ms, "bbox": bbox}
        db.add(Message(course_id=course_id, role="user", content=body.question, meta=meta))
        db.add(Message(course_id=course_id, role="assistant", content=result["answer"],
                       meta={**meta, "declined": result["declined"], "citations": result["citations"], "trace": result.get("trace", [])}))
        if result["declined"]:
            code = _concept_of(db, course_id, body.question)
            db.add(GapEvent(course_id=course_id, concept_code=code, reason="video_evidence_insufficient"))
        db.commit()
    return AskVideoOut(
        mode=result["mode"],
        declined=result["declined"],
        answer=result["answer"],
        citations=[Citation(**c) for c in result["citations"]],
        trace=result.get("trace") or [],
    )

