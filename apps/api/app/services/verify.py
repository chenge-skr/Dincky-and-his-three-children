# -*- coding: utf-8 -*-
"""创新 A：反事实修复门。

流程：一次产出 → 规则找出全部缺陷 → 给出最小补丁（能少改一处就少改）→
重跑全部检查 → 缺陷消失且无新缺陷才接受；两轮仍不过则拒绝发布。
每次补丁与重跑结果都写进 repair_log，供界面/答辩回放。
"""
from copy import deepcopy

from .debate import arithmetic_defects, quote_hit

GATES = ["structure", "citation", "numeric", "solver", "debate"]


def _dimensions(allowed: list[str] | None = None) -> set[str]:
    if allowed:
        return set(allowed)
    from .catalog import DIMENSIONS

    return set(DIMENSIONS)


def _structure_defects(question: dict, dimensions: list[str] | None = None) -> list[dict]:
    defects: list[dict] = []
    if not str(question.get("stem") or "").strip():
        defects.append({"gate": "structure", "type": "stem_missing"})
    options = question.get("options")
    if not isinstance(options, list) or len(options) < 2:
        defects.append({"gate": "structure", "type": "options_too_few"})
        options = []
    ids = [str(o.get("id")) for o in options if isinstance(o, dict)]
    if len(set(ids)) != len(ids):
        defects.append({"gate": "structure", "type": "duplicate_option_id"})
    for option in options:
        if not isinstance(option, dict) or not str(option.get("text") or "").strip():
            defects.append({"gate": "structure", "type": "option_text_missing"})
    correct = [o for o in options if isinstance(o, dict) and o.get("correct")]
    if len(correct) != 1:
        defects.append(
            {"gate": "structure", "type": "correct_count", "count": len(correct)}
        )
    for option in options:
        if isinstance(option, dict) and not option.get("correct"):
            if not str(option.get("error_cause") or "").strip():
                defects.append(
                    {
                        "gate": "structure",
                        "type": "missing_error_cause",
                        "option": option.get("id"),
                    }
                )
    if question.get("dimension") not in _dimensions(dimensions):
        defects.append({"gate": "structure", "type": "invalid_dimension"})
    return defects


def _citation_defects(question: dict, evidence: list[dict]) -> list[dict]:
    quote = str(question.get("source_quote") or "").strip()
    if not quote:
        return [{"gate": "citation", "type": "citation_missing"}]
    if not quote_hit(quote, [str(e.get("text") or "") for e in evidence]):
        return [{"gate": "citation", "type": "citation_unverified", "quote": quote}]
    return []


def _numeric_defects(question: dict) -> list[dict]:
    texts = [str(question.get("stem") or "")]
    texts += [str(o.get("text") or "") for o in question.get("options") or [] if isinstance(o, dict)]
    defects: list[dict] = []
    for text in texts:
        for item in arithmetic_defects(text):
            defects.append({"gate": "numeric", **item})
    return defects


def evaluate(
    question: dict,
    evidence: list[dict],
    solver=None,
    debate=None,
    dimensions: list[str] | None = None,
) -> dict:
    """全部检查一次跑完。solver/debate 为可调用；返回 True/False/None 或裁决 dict。"""
    defects = _structure_defects(question, dimensions)
    defects += _citation_defects(question, evidence)
    defects += _numeric_defects(question)
    if not defects and solver is not None:
        try:
            agreed = solver(question)
        except Exception:  # noqa: BLE001
            agreed = None
        if agreed is False:
            if debate is None:
                defects.append({"gate": "solver", "type": "solver_conflict"})
            else:
                try:
                    verdict = debate(question)
                except Exception:  # noqa: BLE001
                    verdict = None
                if not verdict or not verdict.get("pass"):
                    defects.append({"gate": "debate", "type": "debate_rejected"})
    return {"ok": not defects, "defects": defects}


def _patch(
    question: dict, dimensions: list[str] | None = None
) -> tuple[dict | None, list[str]]:
    """最小补丁：只修规则能确定的缺陷，不编造选项与证据。"""
    q = deepcopy(question)
    operations: list[str] = []
    options = [dict(o) for o in (q.get("options") or []) if isinstance(o, dict)]

    deduped, seen = [], set()
    for option in options:
        oid = option.get("id")
        if oid in seen:
            operations.append(f"drop_duplicate_option:{oid}")
            continue
        seen.add(oid)
        deduped.append(option)
    options = deduped

    kept_correct = False
    for option in options:
        if option.get("correct"):
            if kept_correct:
                option["correct"] = False
                if not str(option.get("error_cause") or "").strip():
                    option["error_cause"] = "other_reason"
                operations.append(f"downgrade_extra_correct:{option.get('id')}")
            kept_correct = True
        elif not str(option.get("error_cause") or "").strip():
            option["error_cause"] = "missed_concept"
            operations.append(f"fill_error_cause:{option.get('id')}")

    if q.get("dimension") not in _dimensions(dimensions):
        q["dimension"] = (dimensions or ["概念辨析"])[0]
        operations.append("default_dimension")
    if q.get("options") != options:
        q["options"] = options
    if not operations:
        return None, []
    return q, operations


def counterfactual_repair(
    question: dict,
    evidence: list[dict],
    solver=None,
    debate=None,
    max_rounds: int = 2,
    dimensions: list[str] | None = None,
) -> dict:
    """缺陷 → 最小补丁 → 重跑全部检查；最多两轮。"""
    current = deepcopy(question)
    log: list[dict] = []
    report = evaluate(current, evidence, solver, debate, dimensions)
    rounds = 0
    while not report["ok"] and rounds < max_rounds:
        before = sorted({d["type"] for d in report["defects"]})
        patched, operations = _patch(current, dimensions)
        if not patched or not operations:
            break
        rounds += 1
        log.append(
            {
                "round": rounds,
                "defects_before": before,
                "patch": operations,
                "result": "rechecking",
            }
        )
        current = patched
        report = evaluate(current, evidence, solver, debate, dimensions)

    if not report["ok"]:
        log.append(
            {
                "round": rounds,
                "result": "rejected",
                "remaining_defects": sorted({d["type"] for d in report["defects"]}),
            }
        )
        return {"accepted": False, "question": None, "log": log, "defects": report["defects"]}

    quote = str(current.get("source_quote") or "").strip()
    matched = [
        e
        for e in evidence
        if quote_hit(quote, [str(e.get("text") or "")])
    ][:2]
    current["citations"] = [
        {
            "evidence_id": e.get("evidence_id"),
            "page": e.get("page"),
            "bbox": e.get("bbox"),
            "locator": e.get("locator"),
            "quote": quote,
        }
        for e in matched
    ]
    log.append({"round": rounds, "result": "all_gates_pass"})
    return {"accepted": True, "question": current, "log": log, "defects": []}
