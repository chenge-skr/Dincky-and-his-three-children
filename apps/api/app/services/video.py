"""视频暂停提问：帧文字 + 暂停前 40 秒字幕 + 当前关上下文，回答必须带引用。"""

from sqlalchemy.orm import Session

from ..models.entities import Evidence, Resource, SubtitleCue
from . import llm

BEFORE_MS = 40_000
AFTER_MS = 2_000
FRAME_WINDOW_MS = 3_000
BOOKMARK_TOLERANCE_MS = 8_000


def mmss(ms: int) -> str:
    total = max(0, ms) // 1000
    return f"{total // 60:02d}:{total % 60:02d}"


def _frame_at(db: Session, resource_id: int, t_ms: int) -> Evidence | None:
    frames = (
        db.query(Evidence)
        .filter(Evidence.resource_id == resource_id, Evidence.t_start.isnot(None))
        .all()
    )
    near = [f for f in frames if abs((f.t_start or 0) - t_ms) <= FRAME_WINDOW_MS]
    if not near:
        return None
    return min(near, key=lambda f: abs((f.t_start or 0) - t_ms))


def _cues_before(db: Session, resource_id: int, t_ms: int) -> list[SubtitleCue]:
    return (
        db.query(SubtitleCue)
        .filter(
            SubtitleCue.resource_id == resource_id,
            SubtitleCue.t_end >= t_ms - BEFORE_MS,
            SubtitleCue.t_start <= t_ms + AFTER_MS,
        )
        .order_by(SubtitleCue.t_start)
        .all()
    )


def ask(
    db: Session,
    resource: Resource,
    t_ms: int,
    question: str,
    bbox: list[float] | None = None,
) -> dict:
    from . import video_jobs, video_retrieval

    index = video_jobs.load_index(resource)
    if index:
        return video_retrieval.ask_indexed(db, resource, index, t_ms, question, bbox)
    if resource.license == "user-upload":
        state = (resource.meta or {}).get("video_index") or {}
        return {"mode": "preset", "declined": True,
                "answer": "视频分析尚未完成或没有可核验索引，待分析完成后再提问。", "citations": [],
                "trace": [{"stage": state.get("phase", "unindexed"), "sufficient": False}]}
    frame = _frame_at(db, resource.id, t_ms)
    cues = _cues_before(db, resource.id, t_ms)

    citations: list[dict] = []
    if frame:
        citations.append(
            {
                "kind": "frame",
                "t_start": frame.t_start or 0,
                "t_end": (frame.t_start or 0) + 1000,
                "text": frame.text,
                "evidence_id": frame.id,
            }
        )
    for cue in cues[-3:]:
        citations.append(
            {"kind": "cue", "t_start": cue.t_start, "t_end": cue.t_end, "text": cue.text, "evidence_id": None}
        )

    bookmarks = (resource.meta or {}).get("bookmarks", [])
    matched = None
    for b in bookmarks:
        near = abs(int(b.get("t_ms", 0)) - t_ms) <= BOOKMARK_TOLERANCE_MS
        hit = any(k in question for k in b.get("keywords", []))
        if near and hit:
            matched = b
            break

    # 证据不足时拒答（创新点 5：拒答优先）
    if matched is None and not frame and not cues:
        return {
            "mode": "preset",
            "declined": True,
            "answer": "这个时间点没有可核验的画面或字幕，先看讲义对应小节，或把问题换到有讲解的位置再问。",
            "citations": [],
        }

    answer = matched["answer"] if matched else ""

    if llm.enabled():
        evidence_text = "\n".join(
            f"[{i + 1}] {'画面' if c['kind'] == 'frame' else '字幕'} {mmss(c['t_start'])}：{c['text']}"
            for i, c in enumerate(citations)
        )
        system = (
            "你是学习助手。只能用给定证据回答，禁止补充证据之外的知识。"
            "回答里用 [1][2] 标注引用编号。证据不足就直说无法确认。"
        )
        user = f"问题：{question}\n暂停位置：{mmss(t_ms)}\n证据：\n{evidence_text}"
        model_answer = llm.chat(system, user)
        if model_answer:
            refused = bool(video_retrieval.UNCERTAIN.search(model_answer))
            return {"mode": "model", "declined": refused, "answer": model_answer, "citations": citations}

    if not answer:
        frame_text = frame.text if frame else "（这一帧没有可读文字）"
        cue_text = cues[-1].text if cues else "（暂停前没有字幕）"
        answer = (
            f"画面（{mmss(t_ms)}）：{frame_text}\n"
            f"字幕：{cue_text}\n"
            "把画面里的数值和字幕里的条件合起来看：先确认已知事件，再判断要求的是哪一类概率。"
        )

    return {"mode": "preset", "declined": False, "answer": answer, "citations": citations}

