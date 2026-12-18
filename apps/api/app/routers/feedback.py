"""用户意见反馈：提交问题/建议，并按匿名客户端标识回看自己的记录。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import Feedback
from ..schemas import FeedbackIn, FeedbackOut, FeedbackListOut

router = APIRouter()

# 单张截图上限（base64 解码前，约 2MB）；最多 3 张
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_IMAGES = 3
MAX_CONTENT = 4000
MAX_CLIENT_ID = 64


def _to_out(item: Feedback) -> FeedbackOut:
    return FeedbackOut(
        id=item.id,
        type=item.type,
        rating=item.rating,
        content=item.content,
        images=item.images or [],
        page=item.page or "",
        contact=item.contact or "",
        status=item.status or "pending",
        created_at=item.created_at,
    )


@router.post("/feedback", response_model=FeedbackOut)
def create_feedback(payload: FeedbackIn, db: Session = Depends(get_db)):
    """提交一条反馈。图片为 data URL（base64 内嵌），逐张校验大小。"""
    client_id = (payload.client_id or "").strip()[:MAX_CLIENT_ID]
    if not client_id:
        raise HTTPException(400, "缺少客户端标识")

    content = (payload.content or "").strip()
    if not content:
        raise HTTPException(422, "反馈内容不能为空")
    if len(content) > MAX_CONTENT:
        raise HTTPException(413, "反馈内容过长")

    images = list(payload.images or [])[:MAX_IMAGES]
    for image in images:
        if not isinstance(image, str) or not image.startswith("data:image/"):
            raise HTTPException(422, "截图格式无效")
        # data:image/png;base64,xxxx —— 只估算 base64 负载大小
        head, _, data = image.partition(",")
        if not data:
            raise HTTPException(422, "截图数据为空")
        if len(data) * 3 // 4 > MAX_IMAGE_BYTES:
            raise HTTPException(413, "单张截图不能超过 2MB")

    item = Feedback(
        client_id=client_id,
        type=payload.type,
        rating=payload.rating,
        content=content[:MAX_CONTENT],
        images=images,
        page=(payload.page or "")[:256],
        contact=(payload.contact or "")[:128],
        status="pending",
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return _to_out(item)


@router.get("/feedback", response_model=FeedbackListOut)
def list_feedback(client_id: str = "", db: Session = Depends(get_db)):
    """按匿名客户端标识返回自己提交过的反馈（不含他人的记录）。"""
    client_id = (client_id or "").strip()[:MAX_CLIENT_ID]
    if not client_id:
        return FeedbackListOut(items=[], total=0)
    rows = (
        db.query(Feedback)
        .filter(Feedback.client_id == client_id)
        .order_by(Feedback.created_at.desc(), Feedback.id.desc())
        .all()
    )
    return FeedbackListOut(items=[_to_out(r) for r in rows], total=len(rows))
