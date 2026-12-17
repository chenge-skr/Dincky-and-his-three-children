"""创新点 5：拒答优先的课内问答。

流程：问题 → 证据检索 → 证据充分性门 → 有依据才回答并给引用；
没有依据就拒答，同时把这次拒答写成缺口事件，进入后续补源流程。
"""

from sqlalchemy.orm import Session

import math
import re
import uuid

from ..models.entities import (
    Attempt,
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
from . import embeddings, feedback, knowledge_tracing, llm
from .catalog import ensure_conversation
from .cards import card_to_dict, question_help
from .debate import normalize
from .generation import is_admin_content_text, is_low_information_text
from .resources import resource_available

STOP_GRAMS = {
    "什么", "为什", "么是", "怎么", "如何", "的是", "是什", "这个", "那个",
    "可以", "是否", "一下", "请问", "我们", "你能", "不能", "多少", "哪些",
}

DECLINE_TEXT = "现有资料里没有找到能支撑这个问题的证据，先记为缺口。可以点“换源”补资料，或换一个问法。"
CONTEXTUAL_QUESTION = re.compile(r"这个|这一|这里|这道|这题|这[步段句]|它|上述|刚才|没懂|不懂|看不懂|再讲|换(?:一)?个例|举(?:一)?个例|提示|引导|怎么算|怎么做|\b(?:this|that|it)\b|^(?:为什么|什么意思|如何理解|然后呢|具体呢)[？?。！!]*$", re.I)
EXAMPLE_QUESTION = re.compile(r"(?:换|举|来|给)(?:一|一个|个)?(?:简单)?(?:例子|示例|例题)|能换个.{0,4}例子?|举个例子|举个简单例子|有例子吗")
KNOWLEDGE_QUESTION = re.compile(r"(?:这里|当前|这一?关|本关|这个).{0,8}(?:知识点|学什么|是什么)|知识点是什么|这关学什么")
COMPARISON_QUESTION = re.compile(r"区别|不同|差异|对比|比较|有何不同|有什么区别")
HELP_QUESTION = re.compile(r"提示|分步|引导|完整讲解|步骤|怎么算|怎么做|答案")
DEFINITION_QUESTION = re.compile(r"^(?:请问)?(?:什么是|是什么|什么叫|啥是|何谓|定义|含义)|是什么[？?。！!]?$|的含义")
WHY_QUESTION = re.compile(r"为什么|为何|原因|怎么会|导致")
CAUSAL_WORDS = re.compile(r"因为|由于|原因|所以|因此|导致|取决于|依据")
DEFINITION_AFTER = r"(?:是|指|为|属于|用于|用来|把|将|称为|包括|实现|即|主要|可|能|不)"
INTERROGATIVE_WORDS = (
    "知识点是什么", "这里的", "这里", "当前", "这一关", "本关", "请问", "请",
    "什么是", "是什么", "什么叫", "啥是", "何谓", "怎么理解", "解释一下", "解释",
    "能换个", "换个", "举个", "举一个", "能", "可以", "简单", "例子", "示例",
    "例题", "吗", "呢", "吧", "啊", "呀", "一下", "再", "为什么",
)
EXAMPLE_WORDS = re.compile(r"例如|比如|示例|例题|举例|例\s*\d|举个例子|举个例")


def _usable_text(text: str) -> bool:
    value = str(text or "").strip()
    return bool(value) and not is_admin_content_text(value) and not is_low_information_text(value)


def _query_focus(question: str) -> str:
    """去掉“什么是、这里的、换个例子”等问答外壳，保留可检索的知识点短语。"""
    value = normalize(question)
    for word in sorted(INTERROGATIVE_WORDS, key=len, reverse=True):
        value = value.replace(normalize(word), "")
    return value


def _sentences(text: str) -> list[str]:
    return [
        part.strip()
        for part in re.split(r"(?<=[。！？!?；;])|\n+", text or "")
        if part.strip()
    ]


def _comparison_terms(question: str) -> list[str]:
    """从“A和B的区别是什么”里拆出 A、B 两个对比对象。"""
    if not COMPARISON_QUESTION.search(question):
        return []
    value = normalize(question)
    value = re.sub(
        r"^(?:请问|请|比较一下|比较|对比一下|对比)", "", value
    )
    value = re.sub(
        r"(?:的区别是什么|有什么区别|有什么不同|有何不同|的区别|的差异|的不同|差异|区别)$",
        "",
        value,
    )
    parts = [part.strip() for part in re.split(r"和|与|跟|、|vs", value, flags=re.I)]
    terms = [
        part
        for part in parts
        if 2 <= len(part) <= 20
        and not is_admin_content_text(part)
        and not is_low_information_text(part)
    ]
    return terms if len(terms) >= 2 else []


def _best_sentence_for(
    term: str, citations: list[dict], *, example: bool = False
) -> tuple[int, str] | None:
    focus = normalize(term)
    focus_grams = _bigrams(focus)
    best: tuple[float, int, str] | None = None
    for index, item in enumerate(citations, start=1):
        for sentence in _sentences(str(item.get("text") or "")):
            if len(sentence) < 6 or not _usable_text(sentence):
                continue
            if example and not EXAMPLE_WORDS.search(sentence):
                continue
            norm = normalize(sentence)
            relevance = 0.0
            exact = bool(focus and focus in norm)
            standalone = bool(_standalone_positions(sentence, focus)) or (
                exact and len(focus) <= 2
            )
            if exact and standalone:
                relevance += 8.0
            elif exact:
                relevance += 3.0
            elif focus and focus_grams:
                coverage = len(focus_grams & _bigrams(norm)) / len(focus_grams)
                if coverage >= 0.75:
                    relevance += 3.0
            if focus:
                relevance += _definition_bonus(sentence, focus)
                if exact:
                    relevance += _embedded_definition_bonus(sentence, focus)
            if relevance <= 0:
                continue
            score = relevance
            if 10 <= len(sentence) <= 180:
                score += 1.0
            if len(sentence) < 20 and not re.search(r"[。；，,：:！？!?]", sentence):
                score -= 2.0
            if re.match(r"^\d+(?:\.\d+)*\s+", sentence) and len(sentence) < 30:
                continue
            candidate = (score, index, sentence)
            if best is None or candidate[0] > best[0]:
                best = candidate
    if best is None or best[0] <= 0:
        return None
    return best[1], best[2]


def _compose_comparison_answer(
    terms: list[str], citations: list[dict]
) -> str | None:
    parts: list[str] = []
    missing: list[str] = []
    for term in terms:
        found = _best_sentence_for(term, citations)
        if found is None:
            missing.append(term)
            continue
        index, sentence = found
        parts.append(f"{term}：{sentence}[{index}]")
    if not parts:
        return None
    if missing:
        parts.append(f"资料中没有找到「{'、'.join(missing)}」的直接说明。")
    return "\n".join(parts)


def _standalone_positions(text: str, focus: str) -> list[int]:
    """找出不作为更长词一部分出现的 focus 位置（如“标志寄存器传送指令”里的“传送指令”不算）。"""
    raw = text or ""
    focus = focus or ""
    if not raw or not focus:
        return []
    positions: list[int] = []
    for match in re.finditer(re.escape(focus), raw, flags=re.I):
        start = match.start()
        previous = raw[start - 1] if start > 0 else ""
        if previous and (previous.isalnum() or "\u4e00" <= previous <= "\u9fff"):
            continue
        positions.append(start)
    return positions


def _embedded_definition_bonus(text: str, focus: str) -> float:
    """比较题里允许“算术运算指令”命中“运算指令”，但仍要求后面有定义/说明动词。"""
    if not focus:
        return 0.0
    raw = text or ""
    for match in re.finditer(re.escape(focus), raw, flags=re.I):
        tail = re.sub(
            r"^[\s,，。；;：:、（）()\[\]【】]+",
            "",
            raw[match.start() + len(focus):],
        )
        if re.match(DEFINITION_AFTER, tail):
            return 6.0
    return 0.0


def _definition_bonus(text: str, focus: str) -> float:
    if not focus:
        return 0.0
    raw = text or ""
    positions = _standalone_positions(raw, focus)
    if len(focus) <= 2:
        positions = [
            match.start() for match in re.finditer(re.escape(focus), raw, flags=re.I)
        ]
    for start in positions:
        tail = re.sub(
            r"^[\s,，。；;：:、（）()\[\]【】]+",
            "",
            raw[start + len(focus):],
        )
        if re.match(DEFINITION_AFTER, tail):
            return 6.0
    normalized = normalize(raw)
    if focus and focus in normalized:
        return 0.0
    focus_grams = _bigrams(focus)
    if focus_grams:
        coverage = len(focus_grams & _bigrams(normalized)) / len(focus_grams)
        if coverage >= 0.75 and re.search(
            r"(?:用来|是|指|为|用于|属于|包括|称为|把|将)", normalized
        ):
            return 3.0
    return 0.0


def _example_evidence(db: Session, course_id: int, concept_code: str | None) -> list[Evidence]:
    """给“换个例子”补充当前知识点里带示例标记的原文证据，不编造新例子。"""
    if not concept_code:
        return []
    rows = (
        db.query(Evidence)
        .filter_by(course_id=course_id, concept_code=concept_code)
        .order_by(Evidence.page, Evidence.id)
        .all()
    )
    resources = {
        resource.id: resource
        for resource in db.query(Resource).filter_by(course_id=course_id).all()
    }
    found: list[Evidence] = []
    for row in rows:
        if not resource_available(resources.get(row.resource_id)):
            continue
        if not _usable_text(row.text):
            continue
        if EXAMPLE_WORDS.search(row.text or ""):
            found.append(row)
        if len(found) >= 4:
            break
    return found


def _compose_local_answer(
    question: str,
    citations: list[dict],
    concept_name: str | None,
    hint: str,
    explicit_help: bool,
) -> str:
    """本地抽取式回答：先答问题，再附引用，不再把证据片段整段罗列。"""
    if hint and explicit_help:
        return hint
    if KNOWLEDGE_QUESTION.search(question) and concept_name:
        return f"当前知识点是「{concept_name}」。"
    comparison_terms = _comparison_terms(question)
    if comparison_terms:
        comparison = _compose_comparison_answer(comparison_terms, citations)
        if comparison:
            return comparison
    focus = _query_focus(question)
    focus_norm = normalize(focus)
    example_intent = bool(EXAMPLE_QUESTION.search(question))
    definition_intent = bool(DEFINITION_QUESTION.search(question))
    why_intent = bool(WHY_QUESTION.search(question))
    query_grams = _bigrams(normalize(question)) - STOP_GRAMS
    candidates: list[tuple[float, int, str]] = []
    for index, item in enumerate(citations, start=1):
        for sentence in _sentences(str(item.get("text") or "")):
            if len(sentence) < 6 or not _usable_text(sentence):
                continue
            norm = normalize(sentence)
            score = 0.0
            exact_focus = bool(focus_norm and focus_norm in norm)
            standalone = bool(_standalone_positions(sentence, focus_norm)) or (
                exact_focus and len(focus_norm) <= 2
            )
            if exact_focus and standalone:
                score += 8.0
                score += _definition_bonus(sentence, focus_norm)
            elif focus_norm and not exact_focus:
                focus_grams = _bigrams(focus_norm)
                coverage = (
                    len(focus_grams & _bigrams(norm)) / len(focus_grams)
                    if focus_grams
                    else 0.0
                )
                if coverage >= 0.75:
                    score += 3.0
                    score += _definition_bonus(sentence, focus_norm)
            if example_intent and EXAMPLE_WORDS.search(sentence):
                score += 9.0
            if why_intent and CAUSAL_WORDS.search(sentence):
                score += 4.0
            if query_grams:
                score += 2.0 * len(query_grams & _bigrams(norm)) / max(1, len(query_grams))
            if 10 <= len(sentence) <= 180:
                score += 1.0
            if len(sentence) < 20 and not re.search(r"[。；，,：:！？!?]", sentence):
                score -= 2.0
            if re.match(r"^\d+(?:\.\d+)*\s+", sentence) and len(sentence) < 30:
                score -= 3.0
            candidates.append((score, index, sentence))
    if example_intent:
        candidates = [
            item for item in candidates if EXAMPLE_WORDS.search(item[2])
        ]
    candidates.sort(key=lambda item: (-item[0], item[1]))
    picked: list[tuple[int, str]] = []
    seen: set[str] = set()
    max_picked = 1 if (example_intent or definition_intent or why_intent) else 2
    for score, index, sentence in candidates:
        if score <= 0:
            continue
        key = normalize(sentence)
        if key in seen:
            continue
        seen.add(key)
        picked.append((index, sentence))
        if len(picked) >= max_picked:
            break
    if picked:
        prefix = "一个资料中的例子：" if example_intent else ""
        if why_intent and not any(CAUSAL_WORDS.search(sentence) for _, sentence in picked):
            prefix = "资料只说明了相关结论，没有直接解释原因："
        return prefix + " ".join(
            f"{sentence}[{index}]" for index, sentence in picked
        )
    if hint:
        return hint
    if citations:
        first = _sentences(str(citations[0].get("text") or ""))
        if first:
            return first[0]
    return "资料里没有找到能直接回答这个问题的句子。"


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


def _vector_scores(question: str, docs: list[tuple[Evidence, set[str]]]) -> list[float]:
    """向量召回分数；检索层只依赖 embeddings 模块，不绑定任何本机模型。"""
    try:
        return embeddings.similarities(question, [row.text for row, _ in docs])
    except Exception:  # noqa: BLE001
        return [0.0 for _ in docs]


def _bm25_and_rule_score(
    row: Evidence,
    tokens: set[str],
    q_grams: set[str],
    focus_norm: str,
    preferred_concept: str | None,
    *,
    total: int,
    avg_len: float,
    df: dict[str, int],
) -> float:
    """BM25 + 产物侧规则信号；规则信号在后面的 rerank 阶段继续使用。"""
    k1, b = 1.2, 0.75
    score = 0.0
    for token in q_grams:
        tf = 1 if token in tokens else 0
        if not tf:
            continue
        idf = math.log((total - df[token] + 0.5) / (df[token] + 0.5) + 1.0)
        denom = tf + k1 * (1 - b + b * len(tokens) / avg_len)
        score += idf * (tf * (k1 + 1) / denom)
    score += 1.5 if preferred_concept and row.concept_code == preferred_concept else 0.0
    overlap = len(q_grams & tokens)
    score += 0.5 * overlap / max(1, len(q_grams))
    text_norm = normalize(row.text)
    exact_focus = bool(focus_norm and focus_norm in text_norm)
    standalone = bool(_standalone_positions(row.text, focus_norm)) or (
        exact_focus and len(focus_norm) <= 2
    )
    if exact_focus and standalone:
        score += 4.0
        score += _definition_bonus(row.text, focus_norm)
    elif focus_norm and not exact_focus:
        focus_grams = _bigrams(focus_norm)
        coverage = (
            len(focus_grams & _bigrams(text_norm)) / len(focus_grams)
            if focus_grams
            else 0.0
        )
        if coverage >= 0.75:
            score += 1.5 + _definition_bonus(row.text, focus_norm)
    # 标题碎片容易被 BM25 抬得过高；答案通常需要更完整的证据块。
    if len(tokens) < 14:
        score -= (14 - len(tokens)) * 0.6
    if re.match(r"^\d+(?:\.\d+)*\s+", str(row.text or "")) and len(text_norm) < 20:
        score -= 2.0
    return score


def _rerank_candidates(
    candidates: list[tuple[float, float, int, Evidence]],
    *,
    limit: int,
) -> list[Evidence]:
    """混合重排：BM25+规则分 与 向量余弦分加权融合。

    候选集是 BM25 与向量检索两路的并集，因此即使某条证据 BM25 字面命中较弱，
    只要语义向量足够接近，也有机会进入最终 Top-K。
    """
    vector_weight = 2.5
    ranked = [
        (lexical + vector_weight * max(0.0, vector), row_id, row)
        for lexical, vector, row_id, row in candidates
    ]
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [row for _, _, row in ranked[:limit]]


def retrieve(
    db: Session,
    course_id: int,
    question: str,
    limit: int = 3,
    preferred_concept: str | None = None,
) -> list[Evidence]:
    """两阶段证据检索：BM25 + 向量双路召回 → 加权 rerank。"""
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
        and _usable_text(row.text)
    ]
    total = len(docs)
    if not total:
        return []
    avg_len = sum(len(tokens) for _, tokens in docs) / total or 1.0
    df = {
        token: sum(1 for _, tokens in docs if token in tokens)
        for token in q_grams
    }
    focus_norm = normalize(_query_focus(question))
    vector_scores = _vector_scores(question, docs)
    scored: list[tuple[float, float, int, Evidence]] = []
    lexical_eligible: list[tuple[float, float, int, Evidence]] = []
    vector_ranked: list[tuple[float, float, int, Evidence]] = []
    for index, (row, tokens) in enumerate(docs):
        text_norm = normalize(row.text)
        overlap = len(q_grams & tokens)
        focus_exact = bool(focus_norm and focus_norm in text_norm)
        lexical = _bm25_and_rule_score(
            row,
            tokens,
            q_grams,
            focus_norm,
            preferred_concept,
            total=total,
            avg_len=avg_len,
            df=df,
        )
        vector = vector_scores[index]
        item = (lexical, vector, row.id, row)
        scored.append(item)
        if overlap >= 2 or focus_exact:
            lexical_eligible.append(item)
        vector_ranked.append(item)

    # 阶段一：两路召回。小课程直接全量参与 rerank；大课程保留足够候选。
    # 向量召回必须有最低相似度；短标题（如“排序”）还需要更强相似度，
    # 否则只靠主题词相似就会被召回，破坏“证据不足就拒答”。
    recall_k = min(total, max(limit * 8, 24))
    lexical_top = sorted(lexical_eligible, key=lambda item: (-item[0], item[2]))[:recall_k]
    vector_top = sorted(
        (
            item
            for item in vector_ranked
            if item[1] >= 0.25
            and (len((item[3].text or "").strip()) >= 12 or item[1] >= 0.45)
        ),
        key=lambda item: (-item[1], item[2]),
    )[:recall_k]
    by_id = {item[2]: item for item in scored}
    candidate_ids = {item[2] for item in lexical_top} | {item[2] for item in vector_top}
    candidates = [by_id[row_id] for row_id in candidate_ids]

    # 阶段二：重排。向量分数进入最终排序，但不会绕过证据可用性/可用文本过滤。
    return _rerank_candidates(candidates, limit=limit)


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
        direct.extend(
            row
            for row in rows
            if resource_available(db.get(Resource, row.resource_id))
            and _usable_text(row.text)
        )
    unique = {row.id: row for row in direct + evidence}
    return [row for row in unique.values() if _usable_text(row.text)][:4]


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


def ask(
    db: Session,
    course,
    question: str,
    card_id: int | None = None,
    help_level: int | None = None,
    progress=None,
    explain: bool = False,
) -> dict:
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
    comparison_terms = _comparison_terms(question)
    preferred = current_concept.code if current_concept else None
    if comparison_terms:
        merged: dict[int, Evidence] = {}
        for term in comparison_terms:
            for row in retrieve(
                db, course.id, term, limit=2, preferred_concept=preferred
            ):
                merged.setdefault(row.id, row)
        evidence = list(merged.values()) or retrieve(
            db, course.id, question, preferred_concept=preferred
        )
    else:
        evidence = retrieve(
            db,
            course.id,
            question,
            preferred_concept=preferred,
        )
    if (
        card_id is not None
        and (assessment or CONTEXTUAL_QUESTION.search(question))
        and not comparison_terms
    ):
        evidence = _context_evidence(db, course.id, card_data, current_concept, evidence)
    if EXAMPLE_QUESTION.search(question):
        examples = _example_evidence(
            db, course.id, current_concept.code if current_concept else None
        )
        merged = {row.id: row for row in examples + evidence}
        evidence = list(merged.values())[:4]
    evidence = [row for row in evidence if _usable_text(row.text)]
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
                    "explain_requested": explain,
                    "ai_fallback": explain,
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
            "explain": explain,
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
        progress(f"已找到 {len(citations)} 条相关证据，正在整理资料回答…" if citations else "正在整理这道题的课程提示…")
    from .agents.workers import TutorAgent

    explicit_help = bool(help_level) or bool(HELP_QUESTION.search(question))

    def local_answer() -> str:
        return _compose_local_answer(
            question,
            citations,
            current_concept.name if current_concept else None,
            hint,
            explicit_help,
        )

    answer = local_answer()
    mode = "preset"
    refused = False
    diagnostics: dict = {}
    if current_concept:
        state = knowledge_tracing.concept_state(db, course.id, current_concept.code)
        diagnostics = {
            "mastery_probability": state.get("probability"),
            "mastery_label": state.get("label"),
            "evidence_count": state.get("evidence_count"),
        }
    attempt = None
    current_question_id = card_payload.get("question_id") if current_card else None
    if current_question_id:
        attempt = (
            db.query(Attempt)
            .filter_by(
                course_id=course.id,
                question_id=current_question_id,
                correct=False,
            )
            .order_by(Attempt.id.desc())
            .first()
        )
    if attempt is None and current_concept:
        attempt = (
            db.query(Attempt)
            .join(Question, Attempt.question_id == Question.id)
            .filter(
                Attempt.course_id == course.id,
                Question.concept_code == current_concept.code,
                Attempt.correct.is_(False),
            )
            .order_by(Attempt.id.desc())
            .first()
        )
    if attempt is not None:
        diagnostics["last_error_cause"] = attempt.error_cause
        diagnostics["last_error_label"] = feedback.cause_label(attempt.error_cause)
    if explain and llm.enabled() and citations:
        runtime = _runtime(db, course.id)
        tutor_payload = {
            "question": question,
            "concept_name": current_concept.name if current_concept else "",
            "dialogue": dialogue,
            "citations": citations,
            "learning_context": context if card_id is not None or assessment else "",
            "hint": hint,
            "help_level": assistance,
            "diagnostics": diagnostics,
        }
        if runtime:
            tutor = runtime.run(
                f"qa-tutor-{uuid.uuid4().hex[:12]}",
                TutorAgent(),
                tutor_payload,
                scope=f"concept:{current_concept.code if current_concept else 'unknown'}",
                priority=90,
            )
            result = tutor.result.payload
        else:
            result = TutorAgent().execute(tutor_payload).payload
        if result.get("mode") == "model":
            if result.get("refused"):
                answer = str(result.get("answer") or "")
                mode = "model"
                refused = True
            else:
                candidate = str(result.get("answer") or "").strip()
                if candidate:
                    answer = candidate
                    mode = "model"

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
                    "explain_requested": explain,
                    "ai_fallback": bool(explain and mode != "model"),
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
            "explain": explain,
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
                "explain_requested": explain,
                "ai_fallback": bool(explain and mode != "model"),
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
        "explain": explain,
        **context_meta,
    }
