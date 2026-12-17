import hashlib
import os
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.config import DATA_DIR
from ..core.db import get_db
from ..models.entities import Course, Evidence, Resource
from ..schemas import ResourceOut, ResourcesOut, TextMaterialIn, UploadOut
from ..services.resources import resource_available
from ..services.uploads import ALLOWED_EXTS, ingest_file, ingest_text
from ..services import jobs, video_jobs
from ..services import uploads as upload_service

router = APIRouter()

MAX_BYTES = 200 * 1024 * 1024
MAX_TEXT_BYTES = 20 * 1024 * 1024


async def _upload_video(db: Session, course_id: int, file: UploadFile) -> UploadOut:
    directory = video_jobs.UPLOADS / str(course_id)
    directory.mkdir(parents=True, exist_ok=True)
    limit = int(os.environ.get("VIDEO_UPLOAD_MAX_BYTES", str(1024 * 1024 * 1024)))
    digest = hashlib.sha256()
    total = 0
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".upload", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise HTTPException(413, "视频文件太大")
                digest.update(chunk)
                stream.write(chunk)
            if not total:
                raise HTTPException(422, "文件为空")
            stream.close()
            resource, deduplicated = await run_in_threadpool(video_jobs.register, db, course_id, file.filename or "video.mp4", temporary, digest.hexdigest())
            await run_in_threadpool(video_jobs.enqueue, db, resource)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)
    count = _evidence_count(db, resource.id)
    return UploadOut(resource=ResourceOut(id=resource.id, kind="video", title=resource.title,
                     evidences=count, parser="video-index", note=(resource.meta or {}).get("note"),
                     license=resource.license, load_status=resource.load_status, available=True),
                     evidences=count, matched={}, unmatched=0, deduplicated=deduplicated)


def _evidence_count(db: Session, resource_id: int) -> int:
    return int(
        db.query(func.count(Evidence.id)).filter_by(resource_id=resource_id).scalar() or 0
    )


def _upload_response(db: Session, result: dict) -> UploadOut:
    resource = db.get(Resource, result["resource_id"])
    return UploadOut(
        resource=ResourceOut(
            id=resource.id,
            kind=resource.kind,
            title=resource.title,
            evidences=result["evidences"],
            note=(resource.meta or {}).get("note") or None,
            parser=(resource.meta or {}).get("parser") or None,
            license=resource.license,
            load_status=resource.load_status,
            available=resource_available(resource),
            authority=(resource.meta or {}).get("authority") or None,
        ),
        evidences=result["evidences"],
        matched=result["matched"],
        unmatched=result["unmatched"],
        concepts_created=result.get("concepts_created", 0),
        incremental=bool(result.get("incremental", False)),
        deduplicated=bool(result.get("deduplicated", False)),
        warning=result.get("warning"),
    )


@router.post("/courses/{course_id}/resources/text", response_model=UploadOut)
async def upload_text(
    course_id: int, body: TextMaterialIn, db: Session = Depends(get_db)
):
    """直接输入文字资料：不经过文件上传，但同样生成可引用的证据与知识点。"""
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    try:
        result = await run_in_threadpool(
            ingest_text, db, course_id, body.title, body.text
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _upload_response(db, result)


@router.post("/courses/{course_id}/resources/upload", response_model=UploadOut)
async def upload_resource(
    course_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    suffix = "." + (file.filename or "").lower().rsplit(".", 1)[-1]
    if suffix not in ALLOWED_EXTS:
        raise HTTPException(
            422,
            "支持 PDF、Word（doc/docx）、PPT/PPTX、Markdown、TXT、HTML、CSV、Excel（xls/xlsx）和 MP4/MOV/WEBM/MKV",
        )
    if suffix in {".mp4", ".mov", ".webm", ".mkv"}:
        return await _upload_video(db, course_id, file)
    limit = MAX_BYTES if suffix in {".mp4", ".mov", ".webm", ".mkv"} else MAX_TEXT_BYTES
    # 分块读取，超限立刻拒绝，避免先把超大文件整块读进内存。
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(413, "文件太大")
        chunks.append(chunk)
    payload = b"".join(chunks)
    if not payload:
        raise HTTPException(422, "文件为空")

    result = await run_in_threadpool(ingest_file, db, course_id, file.filename or "upload.pdf", payload)
    resource = db.get(Resource, result["resource_id"])
    return UploadOut(
        resource=ResourceOut(
            id=resource.id,
            kind=resource.kind,
            title=resource.title,
            evidences=result["evidences"],
            note=(resource.meta or {}).get("note") or None,
            parser=(resource.meta or {}).get("parser") or None,
            license=resource.license,
            load_status=resource.load_status,
            available=resource_available(resource),
            authority=(resource.meta or {}).get("authority") or None,
        ),
        evidences=result["evidences"],
        matched=result["matched"],
        unmatched=result["unmatched"],
        concepts_created=result.get("concepts_created", 0),
        incremental=bool(result.get("incremental", False)),
        deduplicated=bool(result.get("deduplicated", False)),
        warning=result.get("warning"),
    )


@router.post("/courses/{course_id}/resources/compile", status_code=202)
async def compile_materials(course_id: int, files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    """Save the entire batch before queueing, so parsing never blocks the upload request."""
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    if jobs.is_active(course_id):
        raise HTTPException(409, "已有编课任务正在运行")
    if not files:
        raise HTTPException(422, "请选择资料")
    base = upload_service.UPLOAD_DIR / str(course_id)
    directory = base / ".pending" / uuid.uuid4().hex
    directory.mkdir(parents=True, exist_ok=True)
    entries = []
    paths = []
    queued = False
    try:
        for file in files:
            filename = Path(file.filename or "").name
            suffix = Path(filename).suffix.lower()
            if suffix not in ALLOWED_EXTS:
                raise HTTPException(422, f"不支持的资料格式：{filename}")
            limit = int(os.environ.get("VIDEO_UPLOAD_MAX_BYTES", str(1024 * 1024 * 1024))) if suffix in upload_service.VIDEO_EXTS else MAX_TEXT_BYTES
            pending = directory / f"{uuid.uuid4().hex}.upload"
            paths.append(pending)
            digest = hashlib.sha256()
            total = 0
            with pending.open("wb") as stream:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > limit:
                        raise HTTPException(413, f"资料太大：{filename}")
                    digest.update(chunk)
                    stream.write(chunk)
            if not total:
                raise HTTPException(422, f"资料为空：{filename}")
            entries.append({"filename": filename, "path": pending.relative_to(base).as_posix(), "digest": digest.hexdigest()})
        queued = await run_in_threadpool(jobs.enqueue_material_build, db, course, entries)
        if not queued:
            raise HTTPException(409, "已有编课任务正在运行")
        return {"course_id": course_id, "status": "queued"}
    finally:
        if not queued:
            for path in paths:
                path.unlink(missing_ok=True)
            directory.rmdir()


@router.get("/courses/{course_id}/resources/{resource_id}/pages/{page}")
def resource_page(course_id: int, resource_id: int, page: int, db: Session = Depends(get_db)):
    """用户上传 PPT 的页图（按形状 bbox 渲染），供区域引用高亮。"""
    resource = db.get(Resource, resource_id)
    if not resource or resource.course_id != course_id:
        raise HTTPException(404, "资源不存在")
    page_dir = (resource.meta or {}).get("page_dir")
    if not page_dir:
        raise HTTPException(404, "这份资源没有页图")
    path = Path(DATA_DIR) / page_dir / f"slide-{page}.png"
    if not path.exists():
        raise HTTPException(404, "页图不存在")
    return FileResponse(path, media_type="image/png")


@router.get("/courses/{course_id}/resources", response_model=ResourcesOut)
def list_resources(course_id: int, db: Session = Depends(get_db)):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    rows = (
        db.query(Resource)
        .filter_by(course_id=course_id)
        .order_by(Resource.id.desc())
        .all()
    )
    return ResourcesOut(
        course_id=course_id,
        resources=[
            ResourceOut(
                id=r.id,
                kind=r.kind,
                title=r.title,
                evidences=_evidence_count(db, r.id),
                note=(r.meta or {}).get("note") or None,
                parser=(r.meta or {}).get("parser") or None,
                license=r.license,
                load_status=r.load_status,
                available=resource_available(r),
                authority=(r.meta or {}).get("authority") or None,
            )
            for r in rows
        ],
    )
