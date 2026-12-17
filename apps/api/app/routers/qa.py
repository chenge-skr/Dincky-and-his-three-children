import json
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..core.db import get_db, SessionLocal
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
    try:
        return QaOut(
            **qa_service.ask(
                db,
                course,
                body.question,
                body.card_id,
                body.help_level,
                explain=body.explain,
            )
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/courses/{course_id}/messages/stream")
def ask_stream(course_id: int, body: QuestionIn, db: Session = Depends(get_db)):
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "课程不存在")

    def event(kind, **payload):
        return json.dumps({"type": kind, **payload}, ensure_ascii=False) + "\n"

    async def generate():
        yield event("status", message="正在结合当前学习内容查找证据…")
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def publish(kind, **payload):
            loop.call_soon_threadsafe(queue.put_nowait, (kind, payload))

        def work():
            with SessionLocal() as session:
                try:
                    active_course = session.get(Course, course_id)
                    if not active_course:
                        raise ValueError("课程不存在。")
                    result = QaOut(
                        **qa_service.ask(
                            session,
                            active_course,
                            body.question,
                            body.card_id,
                            body.help_level,
                            explain=body.explain,
                            progress=lambda message: publish("status", message=message),
                        )
                    )
                except ValueError as exc:
                    publish("error", message=str(exc))
                    return
                except Exception:
                    publish("error", message="助教暂时无法完成回答，请稍后重试。")
                    return
                publish("result", data=result.model_dump(mode="json"))

        task = asyncio.create_task(asyncio.to_thread(work))
        while True:
            kind, payload = await queue.get()
            yield event(kind, **payload)
            if kind in ("result", "error"):
                break
        await task

    return StreamingResponse(generate(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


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
