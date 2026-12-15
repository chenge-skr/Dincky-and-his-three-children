from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.config import DATA_DIR
from ..core.db import get_db
from ..models.entities import Course, Evidence, Resource
from ..schemas import ResourceOut, ResourcesOut, UploadOut
from ..services.uploads import ALLOWED_EXTS, ingest_file

router = APIRouter()

MAX_BYTES = 200 * 1024 * 1024
MAX_TEXT_BYTES = 20 * 1024 * 1024


def _evidence_count(db: Session, resource_id: int) -> int:
    return int(
        db.query(func.count(Evidence.id)).filter_by(resource_id=resource_id).scalar() or 0
    )


@router.post("/courses/{course_id}/resources/upload", response_model=UploadOut)
async def upload_resource(
    course_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    payload = await file.read()
    if not payload:
        raise HTTPException(422, "文件为空")
    suffix = "." + (file.filename or "").lower().rsplit(".", 1)[-1]
    if suffix not in ALLOWED_EXTS:
        raise HTTPException(422, "支持 PDF、PPT/PPTX、MP4/MOV/WEBM/MKV")
    limit = MAX_BYTES if suffix in {".mp4", ".mov", ".webm", ".mkv"} else MAX_TEXT_BYTES
    if len(payload) > limit:
        raise HTTPException(413, "文件太大")

    result = ingest_file(db, course_id, file.filename or "upload.pdf", payload)
    resource = db.get(Resource, result["resource_id"])
    return UploadOut(
        resource=ResourceOut(
            id=resource.id,
            kind=resource.kind,
            title=resource.title,
            evidences=result["evidences"],
        ),
        evidences=result["evidences"],
        matched=result["matched"],
        unmatched=result["unmatched"],
        concepts_created=result.get("concepts_created", 0),
    )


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
                id=r.id, kind=r.kind, title=r.title, evidences=_evidence_count(db, r.id)
            )
            for r in rows
        ],
    )
