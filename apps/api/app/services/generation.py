"""P2：用 DeepSeek 结构化生成检查题，并做确定性校验、盲审比对、反事实修复。"""

from ..models.entities import Card, Concept, Course, Question, Stage
from . import llm, verify
from .catalog import DIMENSIONS
from .debate import quote_hit

QUESTION_SYSTEM = (
    "你是出题助手。只根据给定证据出一道选择题，只输出 JSON："
    '{"questions":[{"stem":"...","options":[{"id":"a","text":"...","correct":true},'
    '{"id":"b","text":"...","correct":false,"error_cause":"..."}],'
    '"dimension":"概念辨析","difficulty_prior":2,'
    '"hints":{"1":"一句话提示","2":["第一步","第二步"],"3":"完整讲解"},'
    '"source_quote":"从证据里逐字摘的一句"}]}。'
    "必须恰好一个正确项；每个错误选项都要有一个错因；不要编造证据里没有的结论。"
)
SOLVER_SYSTEM = "你是解题者。只看题面和选项，输出 JSON：{\"answer\":\"正确选项 id\"}。"
CONCEPT_SYSTEM = (
    "你是课程设计助手。根据给出的章节与摘要整理知识点，只输出 JSON："
    '{"concepts":[{"name":"规范名称","aliases":["别名"],"prereq":["前置知识点名称"],'
    '"source_names":["来源章节名"]}]}。'
    "source_names 只能使用给定章节名；按由浅入深排序；可以合并同义章节，但不要编造章节。"
)


def generate_concepts(sections: list[dict], max_concepts: int = 12) -> list[dict] | None:
    """用模型把章节/标题整理成概念图；失败或无 key 返回 None（由调用方降级）。"""
    if not llm.enabled() or not sections:
        return None
    listing = "\n".join(
        f"- {s['name']}：{str(s.get('body') or '')[:120]}" for s in sections[:20]
    )
    data = llm.chat_json(CONCEPT_SYSTEM, f"章节列表：\n{listing}")
    items = data.get("concepts") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    known = {s["name"] for s in sections}
    out: list[dict] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()[:40]
        sources = [s for s in (item.get("source_names") or []) if s in known]
        if not name or not sources or name in seen:
            continue
        seen.add(name)
        out.append(
            {
                "name": name,
                "aliases": [str(a) for a in (item.get("aliases") or [])][:4],
                "prereq": [str(p) for p in (item.get("prereq") or [])][:4],
                "source_names": sources,
            }
        )
        if len(out) >= max_concepts:
            break
    return out or None


def _question_prompt(concept_name: str, evidence: list[str], count: int) -> str:
    joined = "\n".join(evidence)[:1600]
    return f"知识点：{concept_name}\n证据：\n{joined}\n请出 {count} 道题。"


def _repair_question(item: dict) -> dict | None:
    """反事实修复的一小步：修补可由规则确定的缺陷，再交给校验。"""
    if not isinstance(item, dict):
        return None
    repairs: list[str] = []
    stem = str(item.get("stem") or "").strip()
    if not stem:
        return None
    options = item.get("options") or []
    if not isinstance(options, list):
        return None
    cleaned = []
    seen_ids = set()
    correct_seen = False
    for raw in options:
        if not isinstance(raw, dict):
            continue
        oid = str(raw.get("id") or "").strip()
        text = str(raw.get("text") or "").strip()
        if not oid or not text or oid in seen_ids:
            continue
        seen_ids.add(oid)
        is_correct = bool(raw.get("correct"))
        if is_correct and correct_seen:
            is_correct = False  # 多余的正确项降级为干扰项
            repairs.append("duplicate_correct_downgraded")
        if is_correct:
            correct_seen = True
        entry = {"id": oid, "text": text, "correct": is_correct}
        if not is_correct:
            cause = str(raw.get("error_cause") or "").strip()
            if not cause:
                repairs.append("missing_error_cause_filled")
            entry["error_cause"] = cause or "misconception"
        cleaned.append(entry)
    if len(cleaned) < 2 or not correct_seen:
        return None
    dimension = str(item.get("dimension") or "概念辨析")
    if dimension not in DIMENSIONS:
        dimension = "概念辨析"
        repairs.append("dimension_defaulted")
    try:
        difficulty = float(item.get("difficulty_prior") or 2)
    except Exception:  # noqa: BLE001
        difficulty = 2
    hints = item.get("hints") if isinstance(item.get("hints"), dict) else {}
    return {
        "stem": stem,
        "options": cleaned,
        "dimension": dimension,
        "difficulty_prior": max(1.0, min(5.0, difficulty)),
        "hints": hints,
        "source_quote": str(item.get("source_quote") or "").strip(),
        "_repairs": repairs,
    }


def parse_questions(data) -> list[dict]:
    items = data.get("questions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    out = []
    for raw in items:
        fixed = _repair_question(raw)
        if fixed:
            out.append(fixed)
    return out


def _solver_answer(question: dict) -> str | None:
    """盲审：只看题面与选项独立作答；模型不可用时返回 None。"""
    answer = next((o["id"] for o in question["options"] if o.get("correct")), None)
    if answer is None:
        return None
    options = "\n".join(f"{o['id']}. {o['text']}" for o in question["options"])
    data = llm.chat_json(
        SOLVER_SYSTEM,
        f"题目：{question['stem']}\n选项：\n{options}",
    )
    if not isinstance(data, dict) or not data.get("answer"):
        return None
    return str(data["answer"]).strip().lower()


def _solver_agrees(question: dict) -> bool:
    answer = next(o["id"] for o in question["options"] if o["correct"])
    solver = _solver_answer(question)
    if solver is None:
        return True
    return solver == str(answer).lower()


def _run_conflict_debate(
    db, q: dict, course_id: int, concept_code: str, solver_answer: str | None = None
) -> dict | None:
    """盲审与出题冲突时，触发规则裁判辩论（含 swap 双向）。"""
    from . import debate

    try:
        temp = Question(
            course_id=course_id,
            code="tmp",
            concept_code=concept_code,
            stem=q["stem"],
            options=q["options"],
            answer_key=next(o["id"] for o in q["options"] if o["correct"]),
            dimension=q["dimension"],
            difficulty_prior=q["difficulty_prior"],
        )
        verdict = debate.run(db, temp, solver_answer=solver_answer)["verdict"]
        return {
            "decision": verdict.get("decision"),
            "swap_consistent": verdict.get("swap_consistent"),
            "defects": [d.get("type") for d in verdict.get("defects", [])],
            "pass": verdict.get("decision") == "pass",
            "reason": verdict.get("reason"),
        }
    except Exception:  # noqa: BLE001
        return None


def generate_questions(
    concept_name: str,
    evidence,
    count: int,
    db=None,
    course_id: int | None = None,
    concept_code: str | None = None,
) -> list[dict]:
    """evidence 是带 evidence_id/page/bbox/locator 的字典列表。

    流程：模型出题 → 反事实修复门（规则找缺陷→最小补丁→重跑全部检查）。
    """
    if not llm.enabled() or not evidence:
        return []
    texts = []
    for e in evidence:
        texts.append(e.get("text", "") if isinstance(e, dict) else str(e))
    data = llm.chat_json(QUESTION_SYSTEM, _question_prompt(concept_name, texts, count))
    items = data.get("questions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    accepted = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        state: dict = {"solver_answer": None, "debate": None}

        def solver_fn(question: dict) -> bool:
            answer = _solver_answer(question)
            state["solver_answer"] = answer
            if answer is None:
                return True
            correct = next(o["id"] for o in question["options"] if o.get("correct"))
            return answer == str(correct).lower()

        debate_fn = None
        if db is not None and course_id is not None:
            def debate_fn(question: dict) -> dict | None:
                info = _run_conflict_debate(
                    db,
                    question,
                    course_id,
                    concept_code or "",
                    state["solver_answer"],
                )
                state["debate"] = info
                return info
        evidence_payload = evidence if isinstance(evidence[0], dict) else [
            {"evidence_id": None, "text": str(e), "page": None, "bbox": None}
            for e in evidence
        ]
        result = verify.counterfactual_repair(
            raw, evidence_payload, solver=solver_fn, debate=debate_fn, max_rounds=2
        )
        if not result["accepted"]:
            continue
        q = result["question"]
        q.setdefault("dimension", "概念辨析")
        q.setdefault("difficulty_prior", 2.0)
        q.setdefault("hints", {})
        q["repair_log"] = list(result["log"])
        if state["debate"]:
            q["repair_log"].append({"debate": state["debate"]})
        accepted.append(q)
        if len(accepted) >= count:
            break
    return accepted


def add_questions_to_stage(
    db, course: Course, stage: Stage, concept: Concept, questions: list[dict]
) -> int:
    if not questions:
        return 0
    db.flush()
    db.expire_all()
    summary = (
        db.query(Card)
        .filter_by(course_id=course.id, stage_id=stage.id, type="summary")
        .order_by(Card.order_index.desc())
        .first()
    )
    if not summary:
        return 0
    base = summary.order_index
    db.query(Card).filter(
        Card.course_id == course.id, Card.order_index >= base
    ).update(
        {Card.order_index: Card.order_index + len(questions)},
        synchronize_session=False,
    )
    db.expire_all()
    added = 0
    for i, q in enumerate(questions):
        code = f"gen_{concept.code}_{i + 1}"
        answer_key = next(o["id"] for o in q["options"] if o["correct"])
        db.add(
            Question(
                course_id=course.id,
                code=code,
                concept_code=concept.code,
                stem=q["stem"],
                options=q["options"],
                answer_key=answer_key,
                dimension=q["dimension"],
                difficulty_prior=q["difficulty_prior"],
                hints={str(k): v for k, v in (q.get("hints") or {}).items()},
                citations=q.get("citations") or [],
                repair_log=q.get("repair_log") or [],
            )
        )
        db.add(
            Card(
                course_id=course.id,
                stage_id=stage.id,
                order_index=base + i,
                type="question",
                payload={"question_code": code, "concept": concept.code},
            )
        )
        added += 1
    return added
