"""Bounded symbolic interpretation of LaTeX emitted by a formula recognizer."""
from __future__ import annotations

import re

import sympy as sp


def _clean(source: str) -> str:
    value = source.strip().strip('$').strip()
    value = value.removeprefix(r"\(").removesuffix(r"\)").removeprefix(r"\[").removesuffix(r"\]")
    value = value.replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac").replace(r"\displaystyle", "")
    value = re.sub(r"\\(?:mathrm|mathit|mathbf|mathsf|text)\s*\{\s*([A-Za-z0-9])\s*\}", r"\1", value)
    def operator(match):
        name = re.sub(r'\s+', '', match[1])
        return '\\'+name if name in {'sin','cos','tan','log','ln','exp','det'} else match[0]
    value = re.sub(r"\\operatorname\s*\{([A-Za-z\s]+)\}", operator, value)
    value = re.sub(r'(?:\\[,;!]\s*)?[.,;]\s*$', '', value)
    # A tightly packed lecture sentence can leak a trailing prose preposition
    # into the formula crop. Only remove these explicit text commands after a
    # complete differential; the raw recognizer output remains in evidence.
    value = re.sub(r'(d\s*[A-Za-z])\s*(?:(?:\\atop|\\[,;!])\s*)+\\(?:mathrm|text)\s*\{\s*(?:i\s*n|a\s*n\s*d|t\s*h\s*e)\s*\}\s*$', r'\1', value)
    # MFR often emits a visually equivalent array with spacer cells. Only
    # remove empty cells when every row still matches the declared column count.
    def matrix(match):
        columns = re.sub(r'\s+', '', match[1])
        if not re.fullmatch(r'[clr|]{1,12}', columns):
            return match[0]
        width = len(columns.replace('|', ''))
        rows = []
        for row in re.split(r'\\\\', match[2]):
            if not row.strip():
                continue
            cells = [cell.strip() for cell in row.split('&')]
            if len(cells) != width:
                cells = [cell for cell in cells if cell not in {'', '{}'} and not re.fullmatch(r'\{\s*\}', cell)]
            if len(cells) != width or any(cell in {'', '{}'} for cell in cells):
                return match[0]
            rows.append('&'.join(cells))
        return r'\begin{bmatrix}' + r'\\'.join(rows) + r'\end{bmatrix}' if rows else match[0]
    value = re.sub(r'(?:\\left\s*[\[(])?\s*\\begin\s*\{array\}\s*\{([^{}]+)\}(.*?)\\end\s*\{array\}\s*(?:\\right\s*[\])])?', matrix, value, flags=re.S)
    return value.strip()


def _split_equalities(source):
    parts, start, depth = [], 0, 0
    for i, character in enumerate(source):
        if character == '{' and (not i or source[i-1] != '\\'):
            depth += 1
        elif character == '}' and (not i or source[i-1] != '\\'):
            depth -= 1
        elif character == '=' and depth == 0:
            parts.append(source[start:i])
            start = i+1
    return parts + [source[start:]]


def _safe_parse(source: str):
    from sympy.parsing.latex import parse_latex

    if len(source) > 420 or source.count('{') > 40 or source.count(r'\\') > 10 or source.count('&') > 36 or re.search(r"\b\d{9,}\b|\^\s*\{?\s*[-+]?\d{3,}", source):
        raise ValueError("formula exceeds symbolic budget")
    if re.search(r'\\begin\s*\{(?:array|[pbvVB]?matrix)\}', source) and re.search(r'\d\s+\d', source):
        raise ValueError('ambiguous adjacent numeric matrix entries')
    # The Lark grammar directly constructs mathematical objects; no executable
    # input and no general-purpose evaluation of generated Python strings.
    placeholder = 'PtwoTPiConstant'
    if placeholder in source:
        raise ValueError('reserved symbolic constant')
    # The installed Lark grammar does not accept the standard \pi command;
    # substitute a dedicated symbol before parsing, then restore exact pi.
    prepared = re.sub(r'\\pi(?![A-Za-z])', lambda _: r'\mathit{'+placeholder+'}', source)
    expr = parse_latex(prepared, backend="lark")
    if not isinstance(expr, (sp.Expr, sp.MatrixBase, sp.Relational if hasattr(sp, 'Relational') else sp.Equality)):
        raise ValueError("ambiguous or unsupported LaTeX")
    expr = expr.xreplace({symbol:sp.pi for symbol in expr.free_symbols if str(symbol)==placeholder})
    if isinstance(expr, sp.MatrixBase) and (expr.rows > 6 or expr.cols > 6):
        raise ValueError("matrix exceeds symbolic budget")
    if sp.count_ops(expr) > 75 or len(expr.free_symbols) > 12 or expr.has(sp.zoo, sp.nan):
        raise ValueError("unsupported or overly complex expression")
    return expr


def _simple_integral(expr: sp.Integral) -> bool:
    if len(expr.limits) != 1 or len(expr.limits[0]) not in (1, 3):
        return False
    variable = expr.limits[0][0]
    function = expr.function
    if function.is_polynomial(variable):
        return sp.Poly(function, variable).degree() <= 10
    if function.func in (sp.sin, sp.cos, sp.exp):
        return bool(function.args[0].is_polynomial(variable) and sp.Poly(function.args[0], variable).degree() <= 1)
    if function.is_rational_function(variable):
        numerator, denominator = sp.fraction(function)
        return bool(numerator.is_polynomial(variable) and denominator.is_polynomial(variable) and sp.Poly(numerator, variable).degree() <= 4 and sp.Poly(denominator, variable).degree() <= 3)
    return False


def _result(expr):
    """Only evaluate bounded operation families, preserving an explicit status."""
    if isinstance(expr, sp.Integral):
        if len(expr.limits)==1 and len(expr.limits[0])==3:
            variable,a,b=expr.limits[0]
            if a==b:
                return sp.Integer(0)
            if sp.simplify(a+b).is_zero is True and b.is_positive is True:
                function=expr.function
                # The area under the semicircle is exact on its real domain.
                if function.is_Pow and function.exp == sp.Rational(1,2) and sp.simplify(function.base+variable**2-b**2).is_zero is True:
                    return sp.pi*b**2/2
                # Odd integrands on a symmetric interval have zero integral
                # when the expression is continuous there. Reject poles.
                if all(f.func in {sp.sin,sp.cos,sp.exp} for f in function.atoms(sp.Function)) and all(power.exp.is_Integer for power in function.atoms(sp.Pow)) and sp.simplify(function.subs(variable,-variable)+function).is_zero is True:
                    denominator=sp.denom(sp.together(function))
                    if denominator.is_polynomial(variable) and sp.Poly(denominator,variable).degree()<=4:
                        poles=sp.solveset(denominator,variable,domain=sp.Interval(a,b))
                        if poles is sp.S.EmptySet:
                            return sp.Integer(0)
        if not _simple_integral(expr):
            return None
        result = expr.doit()
        if result.has(sp.Integral, sp.zoo, sp.nan):
            return None
        if len(expr.limits[0]) == 1:
            variable = expr.limits[0][0]
            if sp.simplify(sp.diff(result, variable) - expr.function).is_zero is not True:
                return None
        return result
    if isinstance(expr, sp.Sum):
        if len(expr.limits) == 1 and len(expr.limits[0]) == 3:
            _, a, b = expr.limits[0]
            if a.is_Integer and b.is_Integer and 0 <= b - a <= 100:
                return expr.doit()
        return None
    if isinstance(expr, sp.Derivative):
        return expr.doit() if sum(count for _, count in expr.variable_count) <= 6 else None
    if isinstance(expr, sp.Limit):
        return None  # leave arbitrary limits to the symbolic reasoning Agent
    if isinstance(expr,sp.Expr):
        operations=expr.atoms(sp.Integral,sp.Sum,sp.Derivative,sp.Limit)
        if operations:
            if len(operations)>4:
                return None
            evaluated={operation:_result(operation) for operation in operations}
            if any(result is None for result in evaluated.values()):
                return None
            return expr.xreplace(evaluated)
    return expr


def _operation(source: str) -> str:
    if re.search(r"\\(?:int|iint|iiint|oint)(?![A-Za-z])", source):
        return "integral"
    source = re.sub(r'\s+', '', source)
    if re.search(r"\\(?:det|begin\{(?:[pbvVB]?matrix|array)\})", source):
        return "matrix"
    if r"\sum" in source:
        return "sum"
    if r"\frac{d" in source or r"\partial" in source:
        return "derivative"
    if r"\lim" in source:
        return "limit"
    return "expression"


def parse(source: str) -> dict:
    """Recognize matrices/integrals independently from the OCR recognition confidence."""
    raw = source.strip()
    source = _clean(raw)
    data = {"source": raw, "normalized": re.sub(r"\s+", "", source), "latex": raw, "symbols": [], "status": "recognized_unparsed", "operation": _operation(source)}
    if source != raw:
        data['parsed_latex'] = source
    equal_limits = re.fullmatch(r'\\int\s*_\s*\{\s*([A-Za-z])\s*\}\s*\^\s*\{\s*\1\s*\}\s*[A-Za-z]\s*\(\s*[A-Za-z]\s*\)\s*(?:\\[,!;]\s*)?d\s*[A-Za-z]\s*=\s*0',source)
    if equal_limits:
        data.update(status='specialist_identity',result='0',condition='若被积函数在所论区间可积，零长度区间的定积分等于零')
        return data
    try:
        # Split equalities only outside braces and matrix/alignment environments.
        if len(source) > 420 or r"\begin{aligned" in source or r"\begin{cases" in source or r"\begin{align" in source:
            return data
        pieces = _split_equalities(source)
        if not 1 <= len(pieces) <= 3 or any(not piece.strip() for piece in pieces):
            return data
        expressions = [_safe_parse(piece) for piece in pieces]
        data["symbols"] = sorted({str(symbol) for expr in expressions for symbol in expr.free_symbols})
        first = expressions[0]
        if isinstance(first, sp.MatrixBase):
            data.update(status="matrix_parsed", shape=[first.rows, first.cols], entries=[[str(value) for value in row] for row in first.tolist()])
            if first.rows == first.cols and first.rows <= 4 and all(value.is_number for value in first):
                det = first.det()
                data["determinant"] = str(det)
                if det.is_zero is False:
                    data["inverse"] = [[str(value) for value in row] for row in first.inv().tolist()]
        results = [_result(expr) for expr in expressions]
        if any(value is None or value.has(sp.Integral, sp.Sum, sp.Derivative, sp.Limit, sp.zoo, sp.nan) for value in results):
            if data["status"] == "recognized_unparsed":
                data["status"] = "parsed_unevaluated"
            return data
        data["normalized"] = "=".join(sp.srepr(value) for value in expressions)
        if len(results) == 1:
            if data["status"] == "matrix_parsed":
                return data
            if data["operation"] in {"integral", "sum", "derivative", "matrix"} or not results[0].free_symbols:
                data.update(status="specialist_computed", result=str(results[0]), result_latex=sp.latex(results[0]))
                if isinstance(first, sp.Integral) and len(first.limits[0]) == 1:
                    data["condition"] = "原函数另加任意积分常数，在被积函数有定义的区间内成立"
                elif isinstance(first,sp.Integral) and len(first.limits[0])==3 and first.limits[0][1]==first.limits[0][2]:
                    data['condition']='若被积函数在所论区间可积，零长度区间的定积分等于零'
            else:
                data["status"] = "parsed_unevaluated"
            return data
        if isinstance(first, sp.Integral) and len(first.limits[0]) == 1 and len(results) == 2:
            variable = first.limits[0][0]
            verified = sp.simplify(sp.diff(results[1], variable) - first.function).is_zero
            if verified is not None:
                data.update(status="specialist_identity" if verified else "specialist_mismatch", condition="在被积函数和原函数有定义的共同区间，对右侧求导检验")
                return data
        checks = []
        for a, b in zip(results, results[1:]):
            if isinstance(a, sp.MatrixBase) or isinstance(b, sp.MatrixBase):
                checks.append(bool(isinstance(a, sp.MatrixBase) and isinstance(b, sp.MatrixBase) and a.shape == b.shape and all(sp.simplify(value).is_zero is True for value in a - b)))
            else:
                checks.append(sp.simplify(a - b).is_zero)
        if all(value is True for value in checks):
            data.update(status="specialist_identity", condition="在各表达式共同定义域内，符号计算结果一致")
        elif all(value is not None for value in checks) and not any(value.free_symbols for value in results):
            data.update(status="specialist_mismatch", condition="数值或矩阵元素计算结果不一致")
        elif len(results) == 2 and not any(isinstance(value, sp.MatrixBase) for value in results):
            symbols = set().union(*(value.free_symbols for value in results))
            if len(symbols) == 1:
                symbol = next(iter(symbols))
                if all(value.is_polynomial(symbol) for value in results):
                    polynomial = sp.Poly(results[0] - results[1], symbol)
                    if 1 <= polynomial.degree() <= 4:
                        roots = sp.solveset(polynomial.as_expr(), symbol, domain=sp.S.Reals)
                        if isinstance(roots, sp.FiniteSet) or roots is sp.S.EmptySet:
                            data.update(status='solved', variable=str(symbol), solutions=[str(value) for value in roots])
                            return data
            data['status'] = 'parsed_unevaluated'
        else:
            data["status"] = "parsed_unevaluated"
        return data
    except Exception:
        # Missing parser dependency or unsupported grammar preserves the actual
        # recognizer output for display without inventing a symbolic result.
        return data


def summary(data: dict) -> str:
    text = f"{'矩阵单元格重建' if data.get('recognition') == 'matrix_cell_reconstruction' else '专用公式模型识别'}（LaTeX）：{data['source']}。"
    status = data["status"]
    if status in {"matrix_parsed", "augmented_matrix"}:
        text += f"矩阵结构：{data['shape'][0]} 行 {data['shape'][1]} 列，元素 {data['entries']}。"
        if status == 'augmented_matrix':
            text += f"按识别的增广列计算，行最简形为 {data['augmented_rref']}。"
        if "determinant" in data:
            text += f"行列式计算为 {data['determinant']}。"
        if "inverse" in data:
            text += f"逆矩阵为 {data['inverse']}。"
        if data.get('global_model_agreement') is False:
            text += '整式模型与逐单元格识别结果存在差异，请以画面核对。'
        if data.get('uncertain_cells'):
            text += '部分元素存在识别歧义，计算以当前候选矩阵为条件。'
    elif status == "specialist_computed":
        text += f"符号计算结果：{data['result']}。"
    elif status == "solved":
        text += f"实数域求解：{data['variable']} 的解为 {', '.join(data['solutions']) or '空集'}。"
    elif status == "specialist_identity":
        text += "符号计算验证：等式成立。"
    elif status == "specialist_mismatch":
        text += "符号计算发现差异，请核对原式。"
    else:
        text += "已保留数学结构，尚无可验证的求值结果。"
    if data.get("condition"):
        text += data["condition"] + "。"
    return text
