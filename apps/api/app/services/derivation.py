"""创新点 2：可验证推导批改 + 反事实修复。

步骤级判定由符号/数值计算完成，模型不参与判对错：
  1. 把每一步等式在“已知量 + 前面推出的量”下求值；
  2. 与参考推导的同一步比较，最早对不上的那一步就是出错的步骤；
  3. 反事实：把那一步换成参考步骤，重跑后续，验证“只差这一步”。
"""

import re

from sympy import Symbol, sympify

TOL = 1e-6


class DerivationError(Exception):
    status = "unparseable"


class UnknownSymbol(DerivationError):
    status = "unknown_symbol"


class NotEquation(DerivationError):
    status = "not_equation"


def norm_symbol(expr: str) -> str:
    """P(B|A) → P_B_given_A，P(A∩B) → P_A_and_B，其余保持原样。"""
    expr = expr.strip().replace("×", "*").replace("÷", "/").replace("−", "-")

    def repl(match: re.Match) -> str:
        inner = match.group(1)
        inner = inner.replace("|", "_given_").replace("∩", "_and_").replace("∪", "_or_")
        return "P_" + inner

    return re.sub(r"P\(([^()]*)\)", repl, expr)


def _split_step(line: str) -> tuple[str, str]:
    parts = line.split("=")
    if len(parts) != 2:
        raise NotEquation(line)
    lhs, rhs = parts[0].strip(), parts[1].strip()
    if not lhs or not rhs:
        raise NotEquation(line)
    return lhs, rhs


def _eval(expr: str, env: dict) -> float:
    try:
        parsed = sympify(norm_symbol(expr))
    except Exception as exc:  # noqa: BLE001
        raise DerivationError(str(exc)) from exc
    free = {str(s) for s in parsed.free_symbols}
    missing = free - set(env)
    if missing:
        raise UnknownSymbol(",".join(sorted(missing)))
    try:
        value = parsed.subs({Symbol(k): v for k, v in env.items()}).evalf()
        return float(value)
    except Exception as exc:  # noqa: BLE001
        raise DerivationError(str(exc)) from exc


def _is_symbol(expr: str) -> bool:
    name = norm_symbol(expr)
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name))


def _build_gold(derivation: dict) -> tuple[dict, list[tuple[str, float] | None]]:
    """执行参考推导，得到每一步左边量的正确值。"""
    env = {norm_symbol(k): float(v) for k, v in (derivation.get("givens") or {}).items()}
    gold_steps: list[tuple[str, float] | None] = []
    for line in derivation.get("steps", []):
        try:
            lhs, rhs = _split_step(line)
            if not _is_symbol(lhs):
                gold_steps.append(None)
                continue
            value = _eval(rhs, env)
            env[norm_symbol(lhs)] = value
            gold_steps.append((norm_symbol(lhs), value))
        except DerivationError:
            gold_steps.append(None)
    return env, gold_steps


def check(question, steps: list[str]) -> dict:
    derivation = question.derivation or {}
    if not derivation.get("steps"):
        return {
            "question_id": question.id,
            "supported": False,
            "detail": "这道题还没有参考推导",
        }

    env, gold_steps = _build_gold(derivation)

    results = []
    for index, raw in enumerate(steps):
        line = raw.strip()
        result = {"index": index, "text": line, "ok": False, "status": "empty", "detail": ""}
        if not line:
            result["status"] = "empty"
            results.append(result)
            continue
        try:
            lhs, rhs = _split_step(line)
        except NotEquation:
            result["status"] = "not_equation"
            result["detail"] = "每行应是一个等式，例如 P(A∩B)=P(A)*P(B|A)"
            results.append(result)
            continue
        if not _is_symbol(lhs):
            result["status"] = "lhs_not_symbol"
            result["detail"] = "等号左边请写一个量，例如 P(A∩B)"
            results.append(result)
            continue
        try:
            value = _eval(rhs, env)
        except UnknownSymbol as exc:
            result["status"] = "unknown_symbol"
            result["detail"] = f"用到了未给出的量：{exc}"
            results.append(result)
            continue
        except DerivationError as exc:
            result["status"] = "unparseable"
            result["detail"] = f"这一步读不出来：{exc}"
            results.append(result)
            continue

        gold = gold_steps[index] if index < len(gold_steps) else None
        if gold and abs(value - gold[1]) > TOL:
            result["status"] = "wrong_value"
            result["detail"] = f"{line} 算出来是 {round(value, 4)}，应为 {round(gold[1], 4)}"
        else:
            result["ok"] = True
            result["status"] = "ok"
        results.append(result)

    bad = [r for r in results if not r["ok"] and r["status"] not in ("empty",)]
    first_bad = bad[0] if bad else None

    counterfactual = {"available": False, "fixed_step": None, "remaining_bad": [], "still_ok": False}
    if first_bad is not None and first_bad["index"] < len(derivation.get("steps", [])):
        fixed = derivation["steps"][first_bad["index"]]
        # 用参考步骤替换出错这一步，然后重跑后续步骤
        env2, gold2 = _build_gold(derivation)
        remaining_bad = []
        for index in range(first_bad["index"] + 1, len(steps)):
            line = steps[index].strip()
            if not line:
                continue
            try:
                _, rhs = _split_step(line)
                value = _eval(rhs, env2)
                gold = gold2[index] if index < len(gold2) else None
                if gold and abs(value - gold[1]) > TOL:
                    remaining_bad.append(index)
            except DerivationError:
                remaining_bad.append(index)
        counterfactual = {
            "available": True,
            "fixed_step": fixed,
            "remaining_bad": remaining_bad,
            "still_ok": not remaining_bad,
        }

    return {
        "question_id": question.id,
        "supported": True,
        "steps": results,
        "first_bad_index": first_bad["index"] if first_bad else None,
        "verdict": "repair" if first_bad else "pass",
        "counterfactual": counterfactual,
    }
