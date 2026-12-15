"""创新点 5：拒答优先的课内问答。

流程：问题 → 证据检索 → 证据充分性门 → 有依据才回答并给引用；
没有依据就拒答，同时把这次拒答写成缺口事件，回哺覆盖矩阵。
"""

from sqlalchemy.orm import Session

import math

from ..models.entities import (
    Card,
    Concept,
    Evidence,
    GapEvent,
    Message,
    Resource,
    Stage,
    StudyState,
)
from . import llm
from .catalog import ensure_conversation
from .debate import normalize
from .resources import resource_available

STOP_GRAMS = {
    "什么", "为什", "么是", "怎么", "如何", "的是", "是什", "这个", "那个",
    "可以", "是否", "一下", "请问", "我们", "你能", "不能", "多少", "哪些",
}

DECLINE_TEXT = "现有资料里没有找到能支撑这个问题的证据，先记为缺口。可以点“换源”补资料，或换一个问法。"


def _bigrams(text: str) -> set[str]:
    return {text[i : i + 2] for i in range(len(text) - 1)}


def retrieve(
    db: Session,
    course_id: int,
    question: str,
    limit: int = 3,
    preferred_concept: str | None = None,
) -> list[Evidence]:
    q = normalize(question)
    if len(q) < 2:
        return []
    q_grams = _bigrams(q) - STOP_GRAMS
    if not q_grams:
        return []
    rows = db.query(Evidence).filter_by(course_id=course_id).all()
    resources = {
        resource.id: resource
        for resource in db.query(Resource).filter_by(course_id=course_id).all()
    }
    docs = [
        (row, _bigrams(normalize(row.text)))
        for row in rows
        if resource_available(resources.get(row.resource_id))
    ]
    total = len(docs)
    if not total:
        return []
    avg_len = sum(len(tokens) for _, tokens in docs) / total or 1.0
    df = {
        token: sum(1 for _, tokens in docs if token in tokens)
        for token in q_grams
    }
    scored: list[tuple[float, int, Evidence]] = []
    k1, b = 1.2, 0.75
    for row, tokens in docs:
        overlap = len(q_grams & tokens)
        if overlap < 2:
            continue
        score = 0.0
        for token in q_grams:
            tf = 1 if token in tokens else 0
            if not tf:
                continue
            idf = math.log((total - df[token] + 0.5) / (df[token] + 0.5) + 1.0)
            denom = tf + k1 * (1 - b + b * len(tokens) / avg_len)
            score += idf * (tf * (k1 + 1) / denom)
        # 轻量 rerank：BM25 的基础上，优先当前关卡概念，再做问题覆盖率归一化。
        score += 1.5 if preferred_concept and row.concept_code == preferred_concept else 0.0
        score += 0.5 * overlap / max(1, len(q_grams))
        scored.append((score, row.id, row))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [row for _, _, row in scored[:limit]]


def _current_context(db: Session, course_id: int) -> tuple[Stage | None, Concept | None, Card | None]:
    state = db.get(StudyState, course_id)
    cursor = state.cursor if state else 0
    card = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index >= cursor)
        .order_by(Card.order_index)
        .first()
    )
    if not card:
        return None, None, None
    stage = db.get(Stage, card.stage_id)
    code = (card.payload or {}).get("concept")
    concept = (
        db.query(Concept).filter_by(course_id=course_id, code=code).first()
        if code
        else None
    )
    return stage, concept, card


def _concept_of(db: Session, course_id: int, question: str) -> str:
    q = normalize(question)
    best_code, best = "", 0
    for c in db.query(Concept).filter_by(course_id=course_id).all():
        score = sum(1 for k in (c.keywords or []) if normalize(k) and normalize(k) in q)
        if score > best:
            best_code, best = c.code, score
    return best_code


def _local_swap(db: Session, course, concept_code: str) -> bool:
    """先从课包候选池换源。"""
    from .catalog import load_pack

    try:
        pack = load_pack(course.pack_id or "")
    except Exception:  # noqa: BLE001
        return False
    alternatives = (pack.get("alternatives") or {}).get(concept_code) or []
    if not alternatives:
        return False
    existing = {
        r.title for r in db.query(Resource).filter_by(course_id=course.id).all()
    }
    for alt in alternatives:
        if alt.get("title") in existing:
            continue
        resource = Resource(
            course_id=course.id,
            kind=alt.get("kind", "web"),
            title=alt["title"],
            url=alt.get("url", ""),
            license=alt.get("license", "preset-alt"),
        )
        db.add(resource)
        db.flush()
        db.add(
            Evidence(
                course_id=course.id,
                resource_id=resource.id,
                concept_code=concept_code,
                page=alt.get("page"),
                bbox=alt.get("bbox"),
                text=alt["text"],
                norm_text=alt["text"],
            )
        )
        db.flush()
        return True
    return False


def _add_web_evidence(db: Session, course, concept_code: str, item: dict, query: str, body: str) -> None:
    resource = Resource(
        course_id=course.id,
        kind="web",
        title=(item.get("title") or "检索来源")[:60],
        url=item.get("url", ""),
        license="web",
        meta={"source": "auto_search", "query": query},
    )
    db.add(resource)
    db.flush()
    db.add(
        Evidence(
            course_id=course.id,
            resource_id=resource.id,
            concept_code=concept_code,
            text=body,
            norm_text=body,
            version_hash="auto-search-v1",
            locator={
                "kind": "web",
                "url": item.get("url", ""),
                "title": item.get("title", ""),
                "quote": body[:200],
            },
        )
    )
    db.flush()


def _search_swap(db: Session, course, concept_code: str, question: str) -> bool:
    """在线/离线检索换源：查资料→抓正文→按问题挑段落→写证据和句子锚点。"""
    from . import search as search_service

    provider = search_service.get_provider()
    queries = []
    if course.subject:
        queries.append(f"{course.subject} {question}")
    queries.append(question)
    if course.subject:
        queries.append(f"{course.subject} 教学大纲")
    concept = db.query(Concept).filter_by(course_id=course.id, code=concept_code).first()
    concept_name = concept.name if concept else ""
    q_norm = normalize(question)
    q_grams = {q_norm[i : i + 2] for i in range(max(0, len(q_norm) - 1))} - STOP_GRAMS
    existing = {
        r.url for r in db.query(Resource).filter_by(course_id=course.id).all() if r.url
    }
    fallback: tuple[dict, str, str, str] | None = None
    for query in queries:
        try:
            results = provider.search(query, 4)
        except Exception:  # noqa: BLE001
            results = []
        for item in results:
            url = item.get("url", "")
            if not url or url in existing:
                continue
            try:
                content = provider.fetch(url)
            except Exception:  # noqa: BLE001
                content = None
            if not content:
                continue
            sections = search_service.parse_outline(content)
            candidates = [
                (s["name"], s.get("body") or s["name"]) for s in sections
            ] or [(concept_name or item.get("title", "来源"), content)]
            best: tuple[str, str] | None = None
            best_score = 0
            name_match: tuple[str, str] | None = None
            for name, body in candidates:
                body_norm = normalize(body)
                grams = {
                    body_norm[i : i + 2]
                    for i in range(max(0, len(body_norm) - 1))
                }
                score = len(q_grams & grams)
                if score > best_score:
                    best_score, best = score, (name, body)
                if name_match is None and concept_name and concept_name in name:
                    name_match = (name, body)
            if best and best_score >= 2:
                _add_web_evidence(db, course, concept_code, item, query, best[1][:800])
                return True
            if name_match and fallback is None:
                fallback = (item, query, name_match[0], name_match[1])
    if fallback:
        item, query, _name, body = fallback
        _add_web_evidence(db, course, concept_code, item, query, body[:800])
        return True
    return False


def _auto_swap(db: Session, course, concept_code: str, question: str = "") -> bool:
    """拒答后自动换源：先本地候选池，再检索（配置了 key 走在线，否则离线语料）。"""
    if not concept_code:
        return False
    if _local_swap(db, course, concept_code):
        return True
    return _search_swap(db, course, concept_code, question)


def _mark_qa_focus(
    db: Session,
    course_id: int,
    stage: Stage | None,
    concept: Concept | None,
) -> None:
    """同一小关同一知识点出现两条不同实质问题，下一次阶段检测优先验证。"""
    if stage is None or concept is None:
        return
    db.flush()
    seen: set[str] = set()
    for message in (
        db.query(Message)
        .filter_by(course_id=course_id, role="user")
        .order_by(Message.id)
        .all()
    ):
        meta = message.meta or {}
        if meta.get("kind") != "qa":
            continue
        if meta.get("stage_id") != stage.id:
            continue
        if meta.get("concept_code") != concept.code:
            continue
        normalized = normalize(message.content)
        if len(normalized) >= 4:
            seen.add(normalized)
    if len(seen) >= 2:
        stage.status = "qa_focus"


def ask(db: Session, course, question: str) -> dict:
    stage, current_concept, _current_card = _current_context(db, course.id)
    conversation = ensure_conversation(db, course)
    recent = (
        db.query(Message)
        .filter_by(course_id=course.id)
        .order_by(Message.id.desc())
        .limit(6)
        .all()
    )
    recent.reverse()
    evidence = retrieve(
        db,
        course.id,
        question,
        preferred_concept=current_concept.code if current_concept else None,
    )
    db.add(
        Message(
            course_id=course.id,
            role="user",
            content=question,
            meta={
                "kind": "qa",
                "conversation_id": conversation.id,
                "stage_id": stage.id if stage else None,
                "concept_code": current_concept.code if current_concept else None,
            },
        )
    )
    _mark_qa_focus(db, course.id, stage, current_concept)

    if not evidence:
        code = _concept_of(db, course.id, question)
        db.add(
            GapEvent(
                course_id=course.id,
                concept_code=code,
                reason="qa_declined",
            )
        )
        swapped = _auto_swap(db, course, code, question) if code else False
        message = (
            "现有资料里没有找到能支撑这个问题的证据，记为缺口；已自动换源补充资料，请再问一次。"
            if swapped
            else DECLINE_TEXT
        )
        db.add(
            Message(
                course_id=course.id,
                role="assistant",
                content=message,
                meta={
                    "kind": "qa",
                    "conversation_id": conversation.id,
                    "declined": True,
                    "concept_code": code,
                    "stage_id": stage.id if stage else None,
                    "auto_swapped": swapped,
                },
            )
        )
        db.commit()
        return {
            "question": question,
            "answer": message,
            "declined": True,
            "mode": "preset",
            "citations": [],
            "concept_code": code or None,
        }

    citations = []
    for ev in evidence:
        resource = db.get(Resource, ev.resource_id)
        image_url = None
        if resource and ev.page:
            pattern = (resource.meta or {}).get("page_image")
            if pattern:
                image_url = pattern.format(page=ev.page)
        citations.append(
            {
                "evidence_id": ev.id,
                "kind": "page"
                if ev.page is not None
                else ("frame" if ev.t_start is not None else "document"),
                "page": ev.page,
                "t_start": ev.t_start,
                "text": ev.text,
                "image_url": image_url,
                "locator": ev.locator or {},
                "source_url": resource.url if resource else None,
                "source_title": resource.title if resource else None,
            }
        )
    parts = []
    for c in citations:
        label = f"第 {c['page']} 页" if c["kind"] == "page" else "视频画面"
        parts.append(f"依据{label}：{c['text']}")
    answer = "；".join(parts)
    mode = "preset"
    if llm.enabled():
        ev_text = "\n".join(
            f"[{i + 1}] {('第 %s 页' % c['page']) if c['page'] else '视频'}：{c['text']}"
            for i, c in enumerate(citations)
        )
        dialogue = "\n".join(
            f"{'学生' if m.role == 'user' else '助手'}：{m.content[:240]}"
            for m in recent
        )
        model_answer = llm.chat(
            "你是学习助手。只能用给定证据回答，必须用 [1] 这样的编号标注引用；"
            "最近对话和当前关卡只用于理解代词与上下文，不能替代证据；证据不够就直说无法确认。",
            f"当前关卡：{current_concept.name if current_concept else '未知'}\n"
            f"最近对话：\n{dialogue or '（无）'}\n"
            f"问题：{question}\n证据：\n{ev_text}",
        )
        if model_answer:
            answer = model_answer
            mode = "model"

    refused = False
    strong_markers = ("不能据此回答", "无法据此回答", "证据不足，无法", "无法回答")
    prefix_markers = ("无法确认", "无法回答", "无法判断", "证据不足", "没有找到能", "没有相关资料")
    if mode == "model":
        refused = answer.lstrip().startswith(prefix_markers) or any(
            marker in answer for marker in strong_markers
        )

    if refused:
        code = evidence[0].concept_code or ""
        db.add(GapEvent(course_id=course.id, concept_code=code, reason="model_declined"))
        swapped = _auto_swap(db, course, code, question) if code else False
        note = "已自动换源补充资料，请再问一次。" if swapped else "已记为缺口。"
        answer = f"{answer}\n{note}"
        db.add(
            Message(
                course_id=course.id,
                role="assistant",
                content=answer,
                meta={
                    "kind": "qa",
                    "conversation_id": conversation.id,
                    "declined": True,
                    "model_declined": True,
                    "concept_code": code,
                    "stage_id": stage.id if stage else None,
                    "auto_swapped": swapped,
                    "citations": citations,
                },
            )
        )
        db.commit()
        return {
            "question": question,
            "answer": answer,
            "declined": True,
            "mode": mode,
            "citations": citations,
            "concept_code": code or None,
        }

    db.add(
        Message(
            course_id=course.id,
            role="assistant",
            content=answer,
            meta={
                "kind": "qa",
                "conversation_id": conversation.id,
                "declined": False,
                "stage_id": stage.id if stage else None,
                "concept_code": current_concept.code if current_concept else None,
                "citations": citations,
            },
        )
    )
    db.commit()
    return {
        "question": question,
        "answer": answer,
        "declined": False,
        "mode": mode,
        "citations": citations,
        "concept_code": evidence[0].concept_code,
    }
