"""创新点 5：拒答优先的课内问答。

流程：问题 → 证据检索 → 证据充分性门 → 有依据才回答并给引用；
没有依据就拒答，同时把这次拒答写成缺口事件，回哺覆盖矩阵。
"""

from sqlalchemy.orm import Session

from ..models.entities import Concept, Evidence, GapEvent, Message, Resource
from . import llm
from .debate import normalize

STOP_GRAMS = {
    "什么", "为什", "么是", "怎么", "如何", "的是", "是什", "这个", "那个",
    "可以", "是否", "一下", "请问", "我们", "你能", "不能", "多少", "哪些",
}

DECLINE_TEXT = "现有资料里没有找到能支撑这个问题的证据，先记为缺口。可以点“换源”补资料，或换一个问法。"


def _bigrams(text: str) -> set[str]:
    return {text[i : i + 2] for i in range(len(text) - 1)}


def retrieve(db: Session, course_id: int, question: str, limit: int = 3) -> list[Evidence]:
    q = normalize(question)
    if len(q) < 2:
        return []
    q_grams = _bigrams(q) - STOP_GRAMS
    if not q_grams:
        return []
    scored: list[tuple[int, Evidence]] = []
    for ev in db.query(Evidence).filter_by(course_id=course_id).all():
        grams = _bigrams(normalize(ev.text))
        overlap = len(q_grams & grams)
        if overlap >= 2:
            scored.append((overlap, ev))
    scored.sort(key=lambda item: (-item[0], item[1].id))
    return [ev for _, ev in scored[:limit]]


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


def ask(db: Session, course, question: str) -> dict:
    evidence = retrieve(db, course.id, question)
    db.add(Message(course_id=course.id, role="user", content=question, meta={"kind": "qa"}))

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
                    "declined": True,
                    "concept_code": code,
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
        model_answer = llm.chat(
            "你是学习助手。只能用给定证据回答，必须用 [1] 这样的编号标注引用；证据不够就直说无法确认。",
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
                    "declined": True,
                    "model_declined": True,
                    "concept_code": code,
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
            meta={"kind": "qa", "declined": False, "citations": citations},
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
