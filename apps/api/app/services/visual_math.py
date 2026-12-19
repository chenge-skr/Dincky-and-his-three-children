"""Turn observed formula regions into bounded symbolic expressions and checks."""
from __future__ import annotations

import ast
import re
import unicodedata

import sympy as sp


_TRANSLATION = str.maketrans({"×": "*", "÷": "/", "−": "-", "–": "-", "·": "*", "＾": "^", "＝": "=", "π": "pi", "√": "sqrt"})
_FUNCTIONS = {"sqrt": sp.sqrt, "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "log": sp.log, "exp": sp.exp, "abs": sp.Abs}
_MATH_RUN = re.compile(r"[A-Za-z0-9α-ωΑ-Ωπ√²³⁴⁵⁶⁷⁸⁹⁰¹_=＝+＋−–\-×÷*/^＾·.(),|∩∪\s]+")


def normalize(text: str) -> str:
    text = re.sub(r"([⁰¹²³⁴⁵⁶⁷⁸⁹]+)", lambda m: "^" + unicodedata.normalize("NFKC", m[0]), text)
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATION)
    text = re.sub(r"P\(([A-Za-z][A-Za-z0-9]*)([|∩∪])([A-Za-z][A-Za-z0-9]*)\)", lambda m: "P_" + m[1] + {"|": "_given_", "∩": "_and_", "∪": "_or_"}[m[2]] + m[3], text)
    text = re.sub(r"P\(([A-Za-z][A-Za-z0-9]*)\)", r"P_\1", text)
    text = re.sub(r"\bsqrt\s*(\d+(?:\.\d+)?)", r"sqrt(\1)", text)
    text = re.sub(r"(?<=\d)\s*(?=[A-Za-zα-ωΑ-Ω(])", "*", text)
    return re.sub(r"\s+", "", text).replace("^", "**")


def candidates(text: str) -> list[str]:
    """Extract mathematical spans from mixed OCR Chinese/text lines."""
    found = []
    for run in _MATH_RUN.findall(text):
        run = run.strip(" ,.")
        if not run or len(run) > 120:
            continue
        # Prose numbers, timestamps and slide numbering are not formulas.
        if re.search(r"[=＝+＋×÷*/^＾²³⁴⁵⁶⁷⁸⁹√]|\w\s*[−-]\s*\w", run) and not re.fullmatch(r"\d{1,4}-\d{1,2}(?:-\d{1,2})?", run):
            found.append(run)
    return list(dict.fromkeys(found))


def _expression(text: str):
    """Construct SymPy nodes directly; OCR never runs as code or sympify input."""
    if len(text) > 128 or not re.fullmatch(r"[\w.()+*/\-]+", text):
        raise ValueError("unsupported expression")
    tree = ast.parse(text, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 65:
        raise ValueError("expression too complex")
    if sum(isinstance(node, ast.Pow) for node in ast.walk(tree)) > 5:
        raise ValueError("too many powers")

    def convert(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = ast.get_source_segment(text, node)
            if not value or len(value) > 15 or not re.fullmatch(r"\d+(?:\.\d+)?", value):
                raise ValueError("invalid number")
            return sp.Rational(value)
        if isinstance(node, ast.Name) and not node.id.startswith("_") and len(node.id) <= 40:
            if node.id == "pi":
                return sp.pi
            if node.id == "e":
                return sp.E
            if len(node.id) == 1 or node.id.startswith("P_") or re.fullmatch(r"[A-Za-z]_\d+", node.id):
                return sp.Symbol(node.id, real=True)
            raise ValueError("unknown symbol")
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = convert(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            left, right = convert(node.left), convert(node.right)
            if isinstance(node.op, ast.Pow):
                if not right.is_Rational or abs(right) > 12 or right.q > 12:
                    raise ValueError("unsupported exponent")
                if any(isinstance(child, ast.Pow) for child in ast.walk(node.left)):
                    raise ValueError("nested exponent")
                return sp.Pow(left, right, evaluate=False)
            if isinstance(node.op, ast.Div):
                if right.is_zero:
                    raise ValueError("division by zero")
                return sp.Mul(left, sp.Pow(right, -1, evaluate=False), evaluate=False)
            if isinstance(node.op, ast.Mult):
                return sp.Mul(left, right, evaluate=False)
            return sp.Add(left, right if isinstance(node.op, ast.Add) else -right, evaluate=False)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS and len(node.args) == 1 and not node.keywords:
            return _FUNCTIONS[node.func.id](convert(node.args[0]), evaluate=False)
        raise ValueError("unsupported formula")

    value = convert(tree.body)
    if len(value.free_symbols) > 8 or sp.count_ops(value) > 30:
        raise ValueError("formula too complex")
    return value


def parse_formula(source: str) -> dict | None:
    """Verify arithmetic, identities on their common domain and simple real equations."""
    try:
        normalized = normalize(source)
        sides = normalized.split("=")
        if not 1 <= len(sides) <= 4 or any(not side for side in sides):
            return None
        expressions = [_expression(side) for side in sides]
        if any(value.has(sp.zoo, sp.nan, sp.oo, -sp.oo) for value in expressions):
            return None
        symbols = sorted(set().union(*(value.free_symbols for value in expressions)), key=str)
        data = {"source": source, "normalized": normalized, "latex": " = ".join(sp.latex(value) for value in expressions), "symbols": [str(value) for value in symbols], "status": "expression"}
        if len(expressions) == 1:
            if not symbols:
                value = sp.simplify(expressions[0])
                if value.is_finite and value.is_real:
                    data.update(status="computed", result=str(value), result_latex=sp.latex(value))
            return data
        differences = [sp.simplify(a - b) for a, b in zip(expressions, expressions[1:])]
        if not symbols and all(value.is_zero is not None and value.is_finite for value in differences):
            data["status"] = "numeric_true" if all(value.is_zero for value in differences) else "numeric_false"
        elif all(value.is_zero is True for value in differences):
            data.update(status="identity", condition="在原式各表达式均有定义的共同定义域内")
        elif symbols and all(str(symbol).startswith("P_") for symbol in symbols):
            replacements = {}
            denominators = set()
            for symbol in symbols:
                name = str(symbol)[2:]
                if "_given_" in name:
                    a, b = name.split("_given_", 1)
                    marginal = sp.Symbol("P_" + b, real=True)
                    replacements[symbol] = sp.Symbol("P_" + "_and_".join(sorted([a, b])), real=True) / marginal
                    denominators.add(b)
                elif "_and_" in name:
                    replacements[symbol] = sp.Symbol("P_" + "_and_".join(sorted(name.split("_and_"))), real=True)
            if replacements and all(sp.simplify(value.xreplace(replacements)).is_zero is True for value in differences):
                data.update(status="probability_identity", condition="按条件概率定义、相关条件事件概率大于零且原式各分母非零" + ("（" + "、".join(f"P({name})>0" for name in sorted(denominators)) + "）" if denominators else ""))
        elif len(expressions) == 2 and len(symbols) == 1:
            # Solve only polynomial equations of modest degree; other equations
            # retain their syntax without claiming a verified real solution.
            symbol = symbols[0]
            if all(value.is_polynomial(symbol) for value in expressions):
                poly = sp.Poly(expressions[0] - expressions[1], symbol)
                if 1 <= poly.degree() <= 4:
                    solutions = sp.solveset(poly.as_expr(), symbol, domain=sp.S.Reals)
                    if isinstance(solutions, sp.FiniteSet) or solutions is sp.S.EmptySet:
                        data.update(status="solved", variable=str(symbol), solutions=[str(value) for value in solutions])
        if data["status"] == "expression":
            checks = []
            for i, difference in enumerate(differences):
                if not expressions[i].free_symbols and not expressions[i + 1].free_symbols and difference.is_zero is not None and difference.is_finite:
                    checks.append({"left": sides[i], "right": sides[i + 1], "equal": bool(difference.is_zero)})
            if checks:
                data.update(status="partially_verified", numeric_checks=checks)
        return data
    except (ArithmeticError, ValueError, TypeError, SyntaxError, NotImplementedError, sp.PolynomialError, RecursionError):
        return None


def summary(data: dict) -> str:
    text = f"{'分式' if data.get('recognition') == 'fraction_geometry' else '公式'}识别：{data['source']}。"
    status = data["status"]
    if status == "numeric_true":
        return text + "符号计算验证：各项数值相等。"
    if status == "numeric_false":
        return text + "符号计算发现等式两侧数值不等，需核对原画面。"
    if status == "identity":
        return text + f"符号验证：{data['condition']}等式成立。"
    if status == "probability_identity":
        return text + f"概率关系验证：{data['condition']}时等式成立。"
    if status == "partially_verified":
        checks = "；".join(f"{item['left']} 与 {item['right']}{'相等' if item['equal'] else '不等'}" for item in data["numeric_checks"])
        return text + f"其中数值部分经计算验证：{checks}。含符号的部分仍需结合课程条件。"
    if status == "solved":
        return text + f"实数域求解：{data['variable']} 的解为 {', '.join(data['solutions']) or '空集'}。"
    if status == "computed":
        return text + f"符号计算结果：{data['result']}。"
    return text + "已解析数学结构，尚未验证公式成立条件。"
