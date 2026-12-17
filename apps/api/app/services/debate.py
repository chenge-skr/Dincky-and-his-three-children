"""创新点 1：规则裁判的多智能体辩论。

两方（主张 / 质疑）带证据辩论 → 规则层四条先判 → 模型只在规则判不了时补位
→ swap 双向核对结论是否稳定。
"""

import re
from types import SimpleNamespace
from difflib import SequenceMatcher

from ..models.entities import Evidence, Question
from . import llm

_PUNCT = "，。；：、！？,.;:!?\"' \n\t「」“”‘’（）()"
_EQUATION = re.compile(
    r"(\d+(?:\.\d+)?)\s*([+\-*/×÷])\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)"
)
_OP = {"×": "*", "÷": "/", "−": "-"}


def normalize(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch not in _PUNCT)


def arithmetic_defects(text: str) -> list[dict]:
    """R3 数值可复算：文本里的算式必须算得对。"""
    defects = []
    for a, op, b, c in _EQUATION.findall(text):
        expr = f"{a}{_OP.get(op, op)}{b}"
        try:
            value = eval(expr, {"__builtins__": {}}, {})  # 仅数字与四则运算
        except Exception:
            continue
        if abs(value - float(c)) > 1e-4:
            defects.append(
                {"type": "numeric_mismatch", "detail": f"{a}{op}{b}={c} 不对，实际是 {round(value, 4)}"}
            )
    return defects


def quote_hit(quote: str, evidence_texts: list[str]) -> bool:
    q = normalize(quote)
    if not q:
        return False
    return any(q in normalize(t) for t in evidence_texts)


def text_similarity(a_text: str, b_text: str) -> float:
    return SequenceMatcher(None, normalize(a_text), normalize(b_text)).ratio()


def _answer_text(question: Question) -> str:
    for opt in question.options:
        if opt["id"] == question.answer_key:
            return str(opt["text"])
    return ""


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。；！？!?])|\n", text or "") if s.strip()]


def _bigrams(text: str) -> set[str]:
    t = normalize(text)
    return {t[i : i + 2] for i in range(max(0, len(t) - 1))}


def _support(sentence: str, target: str) -> float:
    """这句话对某个选项文本的支持度（可核验的近似：原句包含或二元词重叠）。"""
    ns, nt = normalize(sentence), normalize(target)
    if not nt:
        return 0.0
    if nt in ns:
        return 1.0
    target_grams = _bigrams(target)
    if not target_grams:
        return 0.0
    return len(target_grams & _bigrams(sentence)) / len(target_grams)


def _best_support(
    evidences: list[Evidence], target: str, exclude: str = ""
) -> tuple[float, Evidence | None, str]:
    best: tuple[float, Evidence | None, str] = (0.0, None, "")
    for ev in evidences:
        for sentence in _sentences(ev.text):
            if exclude and normalize(exclude) in normalize(sentence):
                continue  # 这句同时含正确答案，不作为反证
            score = _support(sentence, target)
            if score > best[0]:
                best = (score, ev, sentence)
    return best


def _option_text(question: Question, option_id: str) -> str:
    for opt in question.options:
        if opt["id"] == option_id:
            return str(opt["text"])
    return ""


def _rounds_for(
    question: Question, evidences: list[Evidence], solver_answer: str | None = None
) -> list[dict]:
    answer = _answer_text(question)
    pro_score, pro_ev, pro_quote = _best_support(evidences, answer)
    pro_basis = "answer"
    if not pro_ev:
        # 计算题答案可能不在原文里：退一步引用与题干最相关的原文，作为可核验依据
        pro_score, pro_ev, pro_quote = _best_support(evidences, question.stem)
        pro_basis = "stem"
    if pro_ev and pro_quote:
        pro = {
            "side": "pro",
            "text": (
                f"答案「{answer}」有原文支持：「{pro_quote}」"
                if pro_basis == "answer"
                else f"主张所依据的原文是：「{pro_quote}」"
            ),
            "cites": [pro_ev.id],
            "quotes": [pro_quote],
            "support": round(pro_score, 2),
            "basis": pro_basis,
        }
    else:
        pro = {
            "side": "pro",
            "text": f"答案「{answer}」在现有证据中找不到直接支持。",
            "cites": [],
            "quotes": [],
            "support": 0.0,
            "basis": "none",
        }

    # 质疑方：优先找盲审给出的另一个选项；没有盲审结论时找最强的错误选项
    target_text, con_ev, con_quote, con_score = "", None, "", 0.0
    if solver_answer and solver_answer != question.answer_key:
        candidate = _option_text(question, solver_answer)
        if normalize(candidate) and normalize(candidate) not in normalize(answer):
            score, ev, quote = _best_support(evidences, candidate, exclude=answer)
            if ev and quote and score > 0:
                target_text, con_ev, con_quote, con_score = candidate, ev, quote, score
    if not target_text:
        for option in question.options:
            if option["id"] == question.answer_key:
                continue
            text = str(option["text"])
            if normalize(text) and normalize(text) in normalize(answer):
                continue  # 干扰项只是正确答案的片段，不算反证
            score, ev, quote = _best_support(evidences, text, exclude=answer)
            if ev and quote and score >= 0.5 and score > con_score:
                target_text, con_ev, con_quote, con_score = (
                    str(option["text"]),
                    ev,
                    quote,
                    score,
                )
    if target_text and con_ev and con_quote:
        con = {
            "side": "con",
            "text": f"证据也提到其他选项「{target_text}」：「{con_quote}」，主张需要解释这一点。",
            "cites": [con_ev.id],
            "quotes": [con_quote],
            "support": round(con_score, 2),
        }
    else:
        con = {
            "side": "con",
            "text": "核对证据后，没有找到支持其他选项的语句；质疑方无法出证。",
            "cites": [],
            "quotes": [],
            "support": 0.0,
        }
    if llm.enabled():
        evidence_text = "\n".join(f"[{e.id}] {e.text}" for e in evidences[:5])
        con_text = llm.chat(
            "你是质疑方。只依据给定证据指出答案的可疑之处，并在引号里引用证据原文；引用不到就直说。",
            f"题目：{question.stem}\n候选答案：{answer}\n证据：\n{evidence_text}",
            timeout=15,
        )
        if con_text:
            quotes = re.findall(r"「([^」]+)」", con_text)
            con = {
                "side": "con",
                "text": con_text,
                "cites": [e.id for e in evidences[:2]],
                "quotes": quotes,
                "support": None,
            }
    return [
        {"round": 1, "arguments": [pro, con]},
    ]


def _judge(question: Question, evidences: list[Evidence], rounds: list[dict]) -> dict:
    ids = {e.id for e in evidences}
    texts = [e.text for e in evidences]
    defects: list[dict] = []
    for r in rounds:
        args = r["arguments"]
        if len(args) == 2 and text_similarity(args[0]["text"], args[1]["text"]) > 0.9:
            defects.append(
                {"side": "both", "type": "duplicate_arguments", "detail": "双方论点重复率过高，辩论无效"}
            )
        for arg in r["arguments"]:
            for cid in arg["cites"]:
                if cid not in ids:
                    defects.append({"side": arg["side"], "type": "cite_missing", "detail": f"证据 {cid} 不属于本关"})
            for q in arg["quotes"]:
                if not quote_hit(q, texts):
                    defects.append({"side": arg["side"], "type": "quote_unverified", "quote": q})
            for d in arithmetic_defects(arg["text"]):
                defects.append({"side": arg["side"], **d})

    pro_args = [a for r in rounds for a in r["arguments"] if a["side"] == "pro"]
    con_args = [a for r in rounds for a in r["arguments"] if a["side"] == "con"]
    pro_ok = not any(d["side"] == "pro" for d in defects)
    con_ok = not any(d["side"] == "con" for d in defects)
    # 只有“原句引用”才算可核验支持；只写编号不算（防止空口引用）
    pro_supported = any(a["quotes"] for a in pro_args)
    con_supported = any(a["quotes"] for a in con_args)
    if any(d["type"] == "duplicate_arguments" for d in defects):
        decision, reason = "reject", "双方论点重复，辩论无效"
    elif not pro_ok:
        decision, reason = "repair", "主张方引用或算术有误，需修复后重判"
    elif not pro_supported:
        decision, reason = "reject", "主张方没有给出可核验的证据"
    elif not con_ok:
        decision, reason = "pass", "质疑方的引用未命中原文，质疑不成立"
    elif not con_supported:
        decision, reason = "pass", "质疑方未能出证，主张成立"
    else:
        decision, reason = "inconclusive", "双方都给出了可核验证据，规则无法判断，需人工复核"
    return {
        "decision": decision,
        "reason": reason,
        "defects": defects,
        "rule_score": round(1 - len(defects) / max(1, 2 * len(rounds)), 2),
        "pro_verified": pro_ok and pro_supported,
        "con_verified": con_ok and con_supported,
    }


def run(db, question: Question, solver_answer: str | None = None) -> dict:
    evidences = (
        db.query(Evidence)
        .filter_by(course_id=question.course_id, concept_code=question.concept_code)
        .all()
    )
    return evaluate_payload(
        {
            "stem": question.stem,
            "options": question.options or [],
            "answer_key": question.answer_key,
        },
        [{"evidence_id": row.id, "text": row.text} for row in evidences],
        solver_answer=solver_answer,
    )


def evaluate_payload(
    question_payload: dict,
    evidence_payload: list[dict],
    solver_answer: str | None = None,
) -> dict:
    """供独立 DebateAgent 使用的纯数据入口，不需要共享 ORM Session。"""
    question = SimpleNamespace(
        stem=str(question_payload.get("stem") or ""),
        options=question_payload.get("options") or [],
        answer_key=str(question_payload.get("answer_key") or next(
            (
                option.get("id")
                for option in (question_payload.get("options") or [])
                if option.get("correct")
            ),
            "",
        )),
    )
    evidences = [
        SimpleNamespace(id=item.get("evidence_id"), text=str(item.get("text") or ""))
        for item in evidence_payload
        if str(item.get("text") or "").strip()
    ]
    if not evidences:
        return {
            "question": question.stem,
            "answer": _answer_text(question),
            "rounds": [],
            "verdict": {
                "decision": "reject",
                "defects": [{"type": "no_evidence", "detail": "该知识点没有可核验证据，直接 reject"}],
                "rule_score": 0.0,
                "swap_consistent": True,
                "reason": "该知识点没有可核验证据",
            },
        }
    rounds = _rounds_for(question, evidences, solver_answer=solver_answer)
    verdict = _judge(question, evidences, rounds)
    # swap 双向：把两方位置互换再判一次，结论应保持一致（防位置偏差）
    swapped = [
        {"round": r["round"], "arguments": list(reversed(r["arguments"]))}
        for r in rounds
    ]
    verdict_swapped = _judge(question, evidences, swapped)
    verdict["swap_consistent"] = verdict["decision"] == verdict_swapped["decision"]
    if not verdict["swap_consistent"]:
        verdict["decision"] = "reject"
        verdict["reason"] = "swap 双向结论不一致，按保守策略拒绝"
    return {
        "question": question.stem,
        "answer": _answer_text(question),
        "rounds": rounds,
        "verdict": verdict,
    }
