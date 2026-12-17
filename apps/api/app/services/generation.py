"""P2：用 DeepSeek 结构化生成检查题，并做确定性校验、盲审比对、反事实修复。"""
import re

from ..models.entities import Card, Concept, Course, Question, Stage
from . import llm, verify
from .catalog import DIMENSIONS
from .debate import quote_hit

QUESTION_SYSTEM = (
    "你是出题助手。只根据给定证据出一道选择题，只输出 JSON："
    '{"questions":[{"stem":"...","options":[{"id":"a","text":"...","correct":true},'
    '{"id":"b","text":"...","correct":false,"error_cause":"错因代码",'
    '"remedy_title":"针对这个错因的纠正标题","remedy":"针对这个错因的具体纠正建议"}],'
    '"dimension":"概念辨析","difficulty_prior":2,'
    '"hints":{"1":"一句话提示","2":["第一步","第二步"],"3":"完整讲解"},'
    '"source_quote":"从证据里逐字摘的一句"}]}。'
    "每道题给 3-4 个选项，正确项位置不要总固定在 a；必须恰好一个正确项；"
    "每个错误选项都要有错因、纠错标题和纠错正文，干扰项要针对概念误区而不是随便凑数；"
    "不要把解释写成泛泛的“再检查一遍”；不要编造证据里没有的结论。"
    "只考学科知识：定义、原理、方法、应用、辨析、计算或例题。"
    "禁止考教师/主讲人姓名、学校/学院、课程中英文名、QQ群/群号、联系方式、"
    "教材版本/页码、课程安排、考核方式/比例、学分学时、教学目的、课程介绍、"
    "“本课程属于哪一类”等课程管理信息；如果证据只有这些信息，不要出题。"
)
ADMIN_QUESTION_PATTERN = re.compile(
    r"主讲人|主讲教师|授课教师|任课教师|教师姓名|哪位老师|老师是谁|"
    r"QQ\s*群|群号|联系方式|英文名称|英文名是什么|"
    r"教学目的|课程目的|培养目标|课程信息|"
    r"本课程.{0,8}(?:属于|主要|内容|介绍)|"
    r"考核方式|考核比例|平时成绩|期末(?:成绩)?占比|学分|学时|"
    r"课程安排|上课时间|教材(?:名称|版本|第.{0,3}版)|第.{0,3}版教材"
)
ADMIN_CONCEPT_PATTERN = re.compile(
    r"主讲人|授课教师|任课教师|教师姓名|学院|学校|QQ\s*群|群号|联系方式|"
    r"课程名称|英文名|课程信息|课程介绍|教学目的|考核方式|考核比例|平时成绩|学分|学时|"
    r"课程安排|上课时间|教材版本|封面|目录|自我介绍|about\s*me|致谢",
    re.I,
)


def is_admin_question_text(text: str) -> bool:
    return bool(ADMIN_QUESTION_PATTERN.search(text or ""))


def is_admin_question(item: dict) -> bool:
    parts = [str(item.get("stem") or "")]
    parts.extend(
        str(option.get("text") or "")
        for option in (item.get("options") or [])
        if isinstance(option, dict)
    )
    return is_admin_question_text(" ".join(parts))


def is_admin_concept_name(name: str) -> bool:
    return bool(ADMIN_CONCEPT_PATTERN.search(name or ""))
SOLVER_SYSTEM = "你是解题者。只看题面和选项，输出 JSON：{\"answer\":\"正确选项 id\"}。"
STAGE_SYSTEM = (
    "你是课程讲义编写助手。只根据给定证据为这一关写学习目标、讲义、引导例题和小结，只输出 JSON："
    '{"goal":"学习目标","lecture":"可以直接教学的讲义正文","example":"一道由证据支持的引导例题与思路","summary":"本关小结",'
    '"citations":[{"evidence_id":1,"quote":"从对应证据里逐字摘录的一句"}]}。'
    "讲义要条理清楚、适合初学者，尽量给出一个由证据支持的具体例子或应用；"
    "只能使用给定证据，不得补充常识或编造结论；"
    "不要写教师姓名、学院/学校、QQ群、课程中英文名、课程安排、考核方式、教学目的等课程管理信息；"
    "如果证据只有这些信息，就写“本关暂无考试知识点”；"
    "citations 至少一条，quote 必须与对应证据原文一致；不要输出页码或虚构引用。"
)
CONCEPT_SYSTEM = (
    "你是课程设计助手。根据给出的章节与摘要整理知识点，只输出 JSON："
    '{"concepts":[{"name":"规范名称","aliases":["别名"],"prereq":["前置知识点名称"],'
    '"source_names":["来源章节名"]}]}。'
    "source_names 只能使用给定章节名；按由浅入深排序；可以合并同义章节，但不要编造章节。"
    "不要提取教师/主讲人、学院/学校、课程中英文名、QQ群/群号、联系方式、"
    "教材版本、课程安排、考核方式、学分学时、教学目的、课程介绍、封面目录等课程管理信息；"
    "只提取可考查的学科知识概念。"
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
        if not name or not sources or name in seen or is_admin_concept_name(name):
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


def _question_prompt(
    concept_name: str, evidence: list[str], count: int, dimensions: list[str] | None = None
) -> str:
    joined = "\n".join(evidence)[:1600]
    dims = "、".join(dimensions or DIMENSIONS)
    return (
        f"知识点：{concept_name}\n可选能力维度：{dims}（dimension 必须从中选一个）\n"
        f"证据：\n{joined}\n请出 {count} 道题。"
    )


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
            remedy_title = str(raw.get("remedy_title") or "").strip()
            remedy = str(raw.get("remedy") or "").strip()
            if remedy_title:
                entry["remedy_title"] = remedy_title
            if remedy:
                entry["remedy"] = remedy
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


def _solver_answer(question: dict, perspective: str = "standard") -> str | None:
    """盲审：只看题面与选项独立作答；模型不可用时返回 None。"""
    answer = next((o["id"] for o in question["options"] if o.get("correct")), None)
    if answer is None:
        return None
    options = "\n".join(f"{o['id']}. {o['text']}" for o in question["options"])
    system = SOLVER_SYSTEM
    if perspective == "adversarial":
        system = (
            "你是独立的反例解题者。先检查题目是否歧义、是否有多个可成立选项，再独立作答。"
            '只输出 JSON：{"answer":"正确选项 id","ambiguous":false}。'
        )
    data = llm.chat_json(
        system,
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


def _stage_prompt(concept_name: str, evidence: list[dict]) -> str:
    lines = []
    for item in evidence[:14]:
        label = f"第{item.get('page')}页" if item.get("page") else "文档/网页"
        lines.append(f"[{item.get('evidence_id')}] {label}：{str(item.get('text') or '')[:420]}")
    return f"知识点：{concept_name}\n证据：\n" + "\n".join(lines)


def generate_stage_content(concept_name: str, evidence: list[dict]) -> dict | None:
    """用模型编撰关卡目标/讲义/小结；引用必须能逐字命中证据，否则整体降级。"""
    if not llm.enabled() or not evidence:
        return None
    data = llm.chat_json(
        STAGE_SYSTEM,
        _stage_prompt(concept_name, evidence),
        timeout=50.0,
    )
    if not isinstance(data, dict):
        return None
    goal = str(data.get("goal") or "").strip()
    lecture = str(data.get("lecture") or "").strip()
    example = str(data.get("example") or "").strip()
    summary = str(data.get("summary") or "").strip()
    if not lecture or not summary:
        return None
    if not goal:
        goal = f"学完这一关，能说清「{concept_name}」的要点。"
    by_id = {}
    for item in evidence:
        try:
            by_id[int(item.get("evidence_id"))] = item
        except (TypeError, ValueError):
            continue
    citations = []
    seen_ids: set[int] = set()
    for raw in data.get("citations") or []:
        if not isinstance(raw, dict):
            continue
        try:
            evidence_id = int(raw.get("evidence_id"))
        except (TypeError, ValueError):
            continue
        quote = str(raw.get("quote") or "").strip()
        item = by_id.get(evidence_id)
        if item is None or evidence_id in seen_ids or not quote:
            continue
        if not quote_hit(quote, [str(item.get("text") or "")]):
            continue
        seen_ids.add(evidence_id)
        citations.append(
            {
                "evidence_id": evidence_id,
                "page": item.get("page"),
                "bbox": item.get("bbox"),
                "locator": item.get("locator") or {},
                "quote": quote,
            }
        )
        if len(citations) >= 4:
            break
    if not citations:
        return None
    return {
        "goal": goal,
        "lecture": lecture,
        "example": example,
        "summary": summary,
        "citations": citations,
    }


def apply_stage_content(db, stage: Stage, content: dict) -> bool:
    """替换 goal/lecture/summary，并在缺少时补一张引导例题卡。"""
    cards = (
        db.query(Card)
        .filter_by(course_id=stage.course_id, stage_id=stage.id)
        .order_by(Card.order_index)
        .all()
    )
    by_type = {card.type: card for card in cards}
    changed = False
    for card_type in ("goal", "lecture", "summary"):
        card = by_type.get(card_type)
        text = content.get(card_type)
        if not card or not text:
            continue
        payload = dict(card.payload or {})
        payload["text"] = text
        payload["authored_by"] = "llm"
        if card_type == "lecture":
            payload["citations"] = content.get("citations") or []
        card.payload = payload
        changed = True
    example = str(content.get("example") or "").strip()
    if example and "example" not in by_type:
        lecture = by_type.get("lecture")
        summary = by_type.get("summary")
        questions = [c for c in cards if c.type == "question"]
        candidates = []
        if lecture:
            candidates.append(lecture.order_index + 1)
        if questions:
            candidates.append(min(c.order_index for c in questions))
        if summary:
            candidates.append(summary.order_index)
        insert_at = min(candidates) if candidates else len(cards)
        db.query(Card).filter(
            Card.course_id == stage.course_id,
            Card.order_index >= insert_at,
        ).update({Card.order_index: Card.order_index + 1}, synchronize_session=False)
        code = ""
        if lecture:
            code = str((lecture.payload or {}).get("concept") or "")
        if not code:
            concept = db.get(Concept, stage.concept_id)
            code = concept.code if concept else ""
        db.add(
            Card(
                course_id=stage.course_id,
                stage_id=stage.id,
                order_index=insert_at,
                type="example",
                payload={
                    "text": example,
                    "concept": code,
                    "citations": content.get("citations") or [],
                    "authored_by": "llm",
                },
            )
        )
        changed = True
    elif example and by_type.get("example"):
        card = by_type["example"]
        payload = dict(card.payload or {})
        payload["text"] = example
        payload["citations"] = content.get("citations") or []
        payload["authored_by"] = "llm"
        card.payload = payload
        changed = True
    return changed


def author_stage(
    db,
    course: Course,
    stage: Stage,
    concept: Concept,
    evidence: list[dict],
    question_count: int = 2,
    *,
    allow_questions: bool = True,
    allow_content: bool = True,
) -> dict:
    """LLM 编撰一个关卡 + 出题；失败时保留原有规则卡片。"""
    result = {"authored": False, "questions": 0}
    if not llm.enabled() or not evidence:
        return result
    if allow_content:
        content = generate_stage_content(concept.name, evidence)
        if content and apply_stage_content(db, stage, content):
            result["authored"] = True
    if allow_questions:
        existing = (
            db.query(Question)
            .filter_by(course_id=course.id, concept_code=concept.code)
            .first()
        )
        if existing is None:
            questions = generate_questions(
                concept.name,
                evidence,
                question_count,
                db=db,
                course_id=course.id,
                concept_code=concept.code,
            )
            result["questions"] = add_questions_to_stage(
                db, course, stage, concept, questions
            )
    return result


def generate_questions(
    concept_name: str,
    evidence,
    count: int,
    db=None,
    course_id: int | None = None,
    concept_code: str | None = None,
    dimensions: list[str] | None = None,
    run_solver: bool = True,
) -> list[dict]:
    """evidence 是带 evidence_id/page/bbox/locator 的字典列表。

    流程：模型出题 → 反事实修复门（规则找缺陷→最小补丁→重跑全部检查）。
    """
    if not llm.enabled() or not evidence:
        return []
    if dimensions is None and db is not None and course_id is not None:
        course = db.get(Course, course_id)
        if course is not None:
            from .catalog import course_dimensions

            dimensions = course_dimensions(db, course)
    texts = []
    for e in evidence:
        texts.append(e.get("text", "") if isinstance(e, dict) else str(e))
    data = llm.chat_json(
        QUESTION_SYSTEM,
        _question_prompt(concept_name, texts, count, dimensions),
    )
    items = data.get("questions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    accepted = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        if is_admin_question(raw):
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
            raw,
            evidence_payload,
            solver=solver_fn if run_solver else None,
            debate=debate_fn,
            max_rounds=2,
            dimensions=dimensions,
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
    draft = bool(course.content_frozen_at)
    shift = 0 if draft else len(questions)
    if shift:
        db.query(Card).filter(
            Card.course_id == course.id, Card.order_index >= base
        ).update(
            {Card.order_index: Card.order_index + shift},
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
                review_status="draft" if draft else "approved",
                version=course.content_version or 1,
            )
        )
        if draft:
            continue
        db.add(
            Card(
                course_id=course.id,
                stage_id=stage.id,
                order_index=base + added,
                type="question",
                payload={"question_code": code, "concept": concept.code},
            )
        )
        added += 1
    return added
