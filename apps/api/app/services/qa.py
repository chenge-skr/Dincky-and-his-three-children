"""创新点 5：拒答优先的课内问答。

流程：问题 → 证据检索 → 证据充分性门 → 有依据才回答并给引用；
没有依据就拒答，同时把这次拒答写成缺口事件，回哺覆盖矩阵。
"""

from sqlalchemy.orm import Session

import math
import re
import uuid

from ..models.entities import (
    Card,
    BuildJob,
    Concept,
    Evidence,
    GapEvent,
    Message,
    Question,
    Resource,
    Stage,
    StudyState,
)
from .catalog import ensure_conversation
from .cards import card_to_dict, question_help
from .debate import normalize
from .resources import resource_available

STOP_GRAMS = {
    "什么", "为什", "么是", "怎么", "如何", "的是", "是什", "这个", "那个",
    "可以", "是否", "一下", "请问", "我们", "你能", "不能", "多少", "哪些",
}

DECLINE_TEXT = "现有资料里没有找到能支撑这个问题的证据，先记为缺口。可以点“换源”补资料，或换一个问法。"
CONTEXTUAL_QUESTION = re.compile(r"这个|这一|这里|这道|这题|这[步段句]|它|上述|刚才|没懂|不懂|看不懂|再讲|换(?:一)?个例|举(?:一)?个例|提示|引导|怎么算|怎么做|\b(?:this|that|it)\b|^(?:为什么|什么意思|如何理解|然后呢|具体呢)[？?。！!]*$", re.I)


def _runtime(db: Session, course_id: int):
    """运行期 Agent 复用课程任务账本，但不改变已发布构建任务的 phase。"""
    from .agents.runtime import AgentRuntime

    job = (
        db.query(BuildJob)
        .filter_by(course_id=course_id)
        .order_by(BuildJob.id.desc())
        .first()
    )
    return (
        AgentRuntime(
            db,
            job,
            course_id,
            max_workers=2,
            update_job_phase=False,
            commit_changes=False,
        )
        if job
        else None
    )


def _plan_gap(db: Session, course_id: int, concept_code: str, question: str, reason: str) -> None:
    from .agents.workers import GapScoutAgent

    runtime = _runtime(db, course_id)
    if runtime is None:
        return
    runtime.run(
        f"qa-gap-{uuid.uuid4().hex[:12]}",
        GapScoutAgent(),
        {"concept_code": concept_code, "question": question, "reason": reason},
        scope=f"concept:{concept_code or 'unknown'}",
        priority=85,
    )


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
    return _card_context(db, course_id, card)


def _card_context(db: Session, course_id: int, card: Card | None):
    if not card:
        return None, None, None
    stage = db.get(Stage, card.stage_id)
    code = (card.payload or {}).get("concept")
    concept = (
        db.query(Concept).filter_by(course_id=course_id, code=code).first()
        if code
        else None
    )
    if concept is None and stage:
        concept = db.get(Concept, stage.concept_id)
    return stage, concept, card


def _learning_context(db: Session, course_id: int, card_id: int | None):
    stage, concept, current = _current_context(db, course_id)
    if card_id is None or (current and current.id == card_id):
        return stage, concept, current, True
    card = db.get(Card, card_id)
    state = db.get(StudyState, course_id)
    if not card or card.course_id != course_id or card.order_index >= (state.cursor if state else 0):
        raise ValueError("学习卡片已变更，请刷新后再提问。")
    stage, concept, card = _card_context(db, course_id, card)
    return stage, concept, card, False


def _context_evidence(db: Session, course_id: int, card_data: dict, concept: Concept | None, evidence: list[Evidence]) -> list[Evidence]:
    payload = card_data.get("payload") or {}
    ids = [item.get("evidence_id") for item in payload.get("citations") or [] if isinstance(item, dict) and item.get("evidence_id")]
    direct = []
    for ident in ids:
        row = db.get(Evidence, ident)
        if row and row.course_id == course_id and resource_available(db.get(Resource, row.resource_id)):
            direct.append(row)
    if concept:
        direct.extend(row for row in evidence if row.concept_code == concept.code)
        rows = db.query(Evidence).filter_by(course_id=course_id, concept_code=concept.code).order_by(Evidence.id).all()
        direct.extend(row for row in rows if resource_available(db.get(Resource, row.resource_id)))
    unique = {row.id: row for row in direct + evidence}
    return list(unique.values())[:3]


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


def ask(db: Session, course, question: str, card_id: int | None = None, help_level: int | None = None, progress=None) -> dict:
    question = question.strip()
    if not question:
        raise ValueError("请输入问题。")
    stage, current_concept, current_card, active = _learning_context(db, course.id, card_id)
    card_data = card_to_dict(db, current_card) if current_card else {}
    card_payload = card_data.get("payload") or {}
    context = "\n".join(str(card_payload[key])[:1600] for key in ("title", "text", "stem") if card_payload.get(key))
    assessment = active and current_card is not None and current_card.type == "question"
    assistance = 0
    hint = ""
    if assessment:
        item = db.get(Question, card_payload.get("question_id")) if card_payload.get("question_id") else None
        if item and item.course_id == course.id:
            assistance = help_level or (3 if re.search(r"完整|直接.*答案|正确答案", question) else 2 if re.search(r"分步|步骤|推导", question) else 1)
            state = db.get(StudyState, course.id)
            if state is None:
                state = StudyState(course_id=course.id, cursor=current_card.order_index, pending_help_level=assistance)
                db.add(state)
            else:
                state.pending_help_level = max(state.pending_help_level, assistance)
            db.commit()
            hint = question_help(item, assistance)
    context_meta = {"card_id": current_card.id if current_card else None, "help_level": assistance}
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
    if card_id is not None and (assessment or CONTEXTUAL_QUESTION.search(question)):
        evidence = _context_evidence(db, course.id, card_data, current_concept, evidence)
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
                **context_meta,
            },
        )
    )
    _mark_qa_focus(db, course.id, stage, current_concept)

    if not evidence and not hint:
        if progress:
            progress("当前证据不足，正在查找补充资料…")
        code = _concept_of(db, course.id, question) or (current_concept.code if card_id and current_concept and CONTEXTUAL_QUESTION.search(question) else "")
        _plan_gap(db, course.id, code, question, "evidence_missing")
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
                    **context_meta,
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
            **context_meta,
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
    dialogue = "\n".join(
        f"{'学生' if m.role == 'user' else '助手'}：{m.content[:240]}" for m in recent
    )
    if progress:
        progress(f"已找到 {len(citations)} 条相关证据，助教正在整理回答…" if citations else "正在整理这道题的课程提示…")
    runtime = _runtime(db, course.id)
    from .agents.workers import TutorAgent

    tutor_payload = {
        "question": question,
        "concept_name": current_concept.name if current_concept else "",
        "dialogue": dialogue,
        "citations": citations,
        "learning_context": context if card_id is not None or assessment else "",
        "hint": hint,
        "help_level": assistance,
    }
    if runtime:
        tutor = runtime.run(
            f"qa-tutor-{uuid.uuid4().hex[:12]}",
            TutorAgent(),
            tutor_payload,
            scope=f"concept:{current_concept.code if current_concept else 'unknown'}",
            priority=90,
        )
        answer = str(tutor.result.payload.get("answer") or "")
        mode = str(tutor.result.payload.get("mode") or "preset")
        refused = bool(tutor.result.payload.get("refused"))
    elif card_id is not None or assessment:
        result = TutorAgent().execute(tutor_payload).payload
        answer, mode, refused = result["answer"], result["mode"], result["refused"]
    else:
        answer = "；".join(f"依据当前证据：{item['text']}" for item in citations)
        mode = "preset"
        refused = False

    if refused:
        if progress:
            progress("助教未找到充分依据，正在尝试补充资料…")
        code = evidence[0].concept_code if evidence else (current_concept.code if current_concept else "")
        _plan_gap(db, course.id, code, question, "tutor_declined")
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
                    **context_meta,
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
            **context_meta,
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
                "mode": mode,
                **context_meta,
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
        "concept_code": evidence[0].concept_code if evidence else (current_concept.code if current_concept else None),
        **context_meta,
    }
