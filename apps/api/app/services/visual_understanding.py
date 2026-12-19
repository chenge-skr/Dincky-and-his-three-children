"""Parallel formula and geometry readers, and evidence-level visual reasoning."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import re

import numpy as np

from . import visual_math, visual_geometry, visual_latex, visual_model_evidence


def _union(boxes):
    return [min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes)]


def _formula_regions(image, lines):
    results = []
    for row in lines:
        for source in visual_math.candidates(row["text"]):
            data = visual_math.parse_formula(source)
            if data:
                data["recognition"] = "ocr_symbolic"
                results.append({"kind": "formula", "bbox": row["bbox"], "text": visual_math.summary(data), "data": data, "confidence": row.get("confidence")})

    # Recover stacked fractions from their real horizontal separator and OCR
    # regions above/below it; OCR reading order alone loses this structure.
    try:
        import cv2 as cv
    except ImportError:
        return results
    rgb = np.asarray(image.convert("RGB"))
    h, w = rgb.shape[:2]
    background = np.median(rgb[::8, ::8].reshape(-1, 3), axis=0)
    ink = (np.max(np.abs(rgb.astype(np.float32) - background), axis=2) > 65).astype(np.uint8) * 255
    mask = cv.morphologyEx(ink, cv.MORPH_OPEN, cv.getStructuringElement(cv.MORPH_RECT, (max(12, w // 45), 1)))
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, bw, bh = cv.boundingRect(contour)
        if bw > w * 0.45 or bh > max(4, h * 0.012):
            continue
        bar = [x / w, y / h, (x + bw) / w, (y + bh) / h]
        center = (bar[0] + bar[2]) / 2
        above, below = [], []
        for row in lines:
            box = row["bbox"]
            if abs((box[0] + box[2]) / 2 - center) > bw / w * 0.4 or box[2] - box[0] > bw / w * 1.5:
                continue
            if not re.fullmatch(r"[A-Za-z0-9α-ωΑ-Ωπ√²³+−\-×÷*/^().\s]+", row["text"].strip()):
                continue
            if 0 <= bar[1] - box[3] < 0.075:
                above.append(row)
            if 0 <= box[1] - bar[3] < 0.075:
                below.append(row)
        if not above or not below:
            continue
        numerator = min(above, key=lambda row: bar[1] - row["bbox"][3])
        denominator = min(below, key=lambda row: row["bbox"][1] - bar[3])
        data = visual_math.parse_formula(f"({numerator['text']})/({denominator['text']})")
        if data:
            data["recognition"] = "fraction_geometry"
            data["regions"] = {"numerator": numerator["bbox"], "denominator": denominator["bbox"], "separator": bar}
            results.append({"kind": "formula", "bbox": _union([bar, numerator["bbox"], denominator["bbox"]]), "text": visual_math.summary(data), "data": data, "confidence": min(numerator.get("confidence") or 0.6, denominator.get("confidence") or 0.6)})
    return results[:24]


def _chart_values(data):
    if data["kind"] == "bar_chart":
        return data["values"]
    if data["kind"] == "line_chart" and len(data["series"]) == 1:
        return data["series"][0]["values"]
    if data["kind"] == "chart_table" and data.get("verification") in {"geometry_agreement", "ocr_agreement"} and len(data["series"]) == 1:
        return data["series"][0]["values"]
    return []


def _geometry_summary(data):
    if data["kind"] == "diagram":
        labels = {node["id"]: node["label"] for node in data["nodes"]}
        edges = "；".join(f"{labels[row['source']]} {'→' if row['directed'] else '↔' if row.get('bidirectional') else '—'} {labels[row['target']]}{('（' + row['label'] + '）') if row.get('label') else ''}" for row in data["edges"])
        uncertain = "未识别箭头的连线方向待确认。" if any(not row['directed'] and not row.get('bidirectional') for row in data["edges"]) else ""
        return f"示意图解析：识别节点 {'、'.join(labels.values())}。检测到连接关系：{edges}。{uncertain}"
    unit = data["axis"]["unit"]
    error = data["axis"]["error"]
    name = "柱状图" if data["kind"] == "bar_chart" else "折线图"
    series = [{"name":"","values":data["values"]}] if data["kind"] == "bar_chart" else data["series"]
    values = "；".join((series_row.get('name','')+'：' if series_row.get('name') else '')+"、".join(f"{row.get('label') or '未识别类别'}≈{row['value']:g}{unit}" for row in series_row['values']) for series_row in series)
    return f"{name}解析（按实际刻度和像素估算）：{values}。估算误差约 ±{error:.2g}{unit}。"


def analyze_frame(image, lines, *, workers=2, specialists=True, formula_limit=4, chart_limit=1, focus=None, focus_kind=None, specialist_stats=None):
    """Two independent readers consume shared OCR/image, then fuse typed regions."""
    if workers > 1:
        with ThreadPoolExecutor(max_workers=2) as pool:
            math_task = pool.submit(_formula_regions, image, lines)
            geometry_task = pool.submit(visual_geometry.analyze, image, lines)
            formulas = math_task.result()
            geometry, engine = geometry_task.result()
    else:
        formulas = _formula_regions(image, lines)
        geometry, engine = visual_geometry.analyze(image, lines)
    for bbox, data in geometry:
        formulas.append({"kind": data["kind"], "bbox": bbox, "data": data, "text": _geometry_summary(data), "confidence": 0.8 if data["kind"] == "diagram" else 0.75})
    if specialists:
        baseline_formulas = [row for row in formulas if row["kind"] == "formula"]
        baseline_geometry = [row for row in formulas if row["kind"] != "formula"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            math_task = pool.submit(visual_model_evidence.formula_evidence, image, lines, baseline_formulas, limit=formula_limit, focus=focus if focus_kind == 'formula' else None, stats=specialist_stats)
            chart_task = pool.submit(visual_model_evidence.chart_evidence, image, lines, baseline_geometry, limit=chart_limit, focus=focus if focus_kind == 'chart' else None, stats=specialist_stats)
            formulas.extend(math_task.result())
            formulas.extend(chart_task.result())
    return formulas, engine


def frame_rows(frame):
    return frame.get("lines", []) + frame.get("structured", [])


def connect_derivations(frames):
    """Link consecutive verified real equations in the same screen neighborhood."""
    previous = []
    previous_matrices = []
    links = 0
    for frame in frames:
        current = [(i, item) for i, item in enumerate(frame.get("structured", [])) if item["kind"] == "formula" and item["data"]["status"] == "solved"]
        for i, item in current:
            data = item["data"]
            for earlier_frame, earlier_index, earlier in reversed(previous):
                other = earlier["data"]
                if frame["t"] - earlier_frame["t"] > 60_000 or other["variable"] != data["variable"] or other["normalized"] == data["normalized"] or other.get('recognition') != data.get('recognition'):
                    continue
                a, b = item["bbox"], earlier["bbox"]
                if abs((a[0]+a[2]-b[0]-b[2])/2) > 0.25 or abs((a[1]+a[3]-b[1]-b[3])/2) > 0.25:
                    continue
                equivalent = set(other["solutions"]) == set(data["solutions"])
                data["derivation"] = {"previous_frame_id": earlier_frame["id"], "previous_region_index": earlier_index, "previous_source": other["source"], "previous_t": earlier_frame["t"], "same_real_solutions": equivalent}
                links += 1
                break
        if current:
            previous = [(frame, i, item) for i, item in current]
        matrices = [(i, item) for i, item in enumerate(frame.get('structured', [])) if item['kind']=='formula' and item['data'].get('status')=='augmented_matrix']
        for _, item in matrices:
            data = item['data']
            for earlier_frame, earlier_index, earlier in reversed(previous_matrices):
                other = earlier['data']
                if frame['t']-earlier_frame['t']>90_000 or other['shape']!=data['shape'] or other['entries']==data['entries']:
                    continue
                a,b=item['bbox'],earlier['bbox']
                if abs((a[0]+a[2]-b[0]-b[2])/2)>.32 or abs((a[1]+a[3]-b[1]-b[3])/2)>.4:
                    continue
                data['derivation']={'comparison_kind':'row_equivalence','previous_frame_id':earlier_frame['id'],'previous_region_index':earlier_index,'previous_source':other['source'],'previous_t':earlier_frame['t'],'same_rref':other['augmented_rref']==data['augmented_rref']}
                links+=1
                break
        if matrices:
            previous_matrices=[(frame,i,item) for i,item in matrices]
    return links


def signature(lines, structured=()):
    result = {visual_math.normalize(source) for row in lines for source in visual_math.candidates(row["text"]) if visual_math.parse_formula(source)}
    for row in structured:
        if row["kind"] != "formula":
            result.add(row["text"])
        else:
            result.add(row["data"]["normalized"])
    return result


def supported(question, data, *, selected=False):
    kind = data.get("kind", "formula")
    if kind == "formula":
        return bool(re.search(r"公式|分式|算式|等式|方程|矩阵|积分|行列式|导数|求和|极限|求解|推导|计算|结果|等于|值|正确|成立|formula|equation|matrix|integral|solve", question, re.I) or selected and re.search(r"是什么|怎么读|识别|这一步", question))
    if kind in {"bar_chart", "line_chart", "chart_table"}:
        return bool(re.search(r"图表|柱状|折线|数值|最大|最小|最高|最低|超过|差值|多少|增长|下降|趋势|value|chart", question, re.I) or selected and re.search(r"是什么|识别|图", question))
    return bool(re.search(r"关系|相连|连接|路径|节点|箭头|示意图|流程|diagram|connect", question, re.I) or selected and re.search(r"是什么|识别|图", question))


def answer(question, data):
    """Only infer operations supported by the observed structured data."""
    kind = data.get("kind", "formula")
    if kind == "formula":
        if data.get('recognition') in {'pix2text_mfr', 'matrix_cell_reconstruction'}:
            return visual_latex.summary(data)
        return visual_math.summary(data)
    if kind == "diagram":
        if re.search(r"路径|如何到|经过|连通|connect|path", question, re.I):
            nodes = {row["id"]: row["label"] for row in data["nodes"]}
            touched = sorted((question.casefold().find(label.casefold()), ident) for ident, label in nodes.items() if label.casefold() in question.casefold())
            if len(touched) == 2:
                start, end = [row[1] for row in touched]
                graph = {ident: [] for ident in nodes}
                for row in data["edges"]:
                    graph[row["source"]].append((row["target"], row))
                    if not row["directed"]:
                        graph[row["target"]].append((row["source"], row))
                queue = [(start, [start], [])]
                visited = {start}
                while queue:
                    node, path, edges = queue.pop(0)
                    if node == end:
                        confirmed = all(edge["directed"] or edge.get("bidirectional") for edge in edges)
                        relation = " → " if confirmed else " — "
                        return "检测到连接路径：" + relation.join(nodes[value] for value in path) + ("。" if confirmed else "。部分连线方向待确认。")
                    for target, edge in graph[node]:
                        if target not in visited:
                            visited.add(target)
                            queue.append((target, path + [target], edges + [edge]))
        return _geometry_summary(data)
    if kind in {'line_chart','chart_table'} and len(data.get('series',[]))>1 and (kind=='line_chart' or data.get('verification') in {'geometry_agreement','ocr_agreement','ocr_layout'}):
        series=data['series']
        named=[row for row in series if row.get('name') and row['name'].casefold() in question.casefold()]
        chosen=named or series
        if re.search(r'最高|最大|最低|最小',question):
            lowest=bool(re.search(r'最低|最小',question));error=data['axis']['error'];unit=data['axis']['unit'];answers=[]
            for i,row in enumerate(chosen):
                ordered=sorted(row['values'],key=lambda value:value['value'],reverse=not lowest)
                if len(ordered)>=2 and abs(ordered[0]['value']-ordered[1]['value'])>2*error:
                    value=ordered[0];answers.append(f"{row.get('name') or f'第{i+1}组'}：{value.get('label') or '未识别类别'}，{'数值为' if error==0 else '数值约为'} {value['value']:g}{unit}")
                elif ordered:
                    answers.append(f"{row.get('name') or f'第{i+1}组'}：相近数值无法可靠区分")
            if answers:
                return '；'.join(answers)+'。'+('按图中标注。' if error==0 else f'像素估算误差约 ±{error:.2g}{unit}。')
    values = _chart_values(data)
    if not values:
        if kind == 'chart_table':
            return visual_model_evidence.chart_summary(data)
        return _geometry_summary(data)
    error, unit = data["axis"]["error"], data["axis"]["unit"]
    printed = data.get('verification') in {'ocr_agreement','ocr_layout'}
    named = [row for row in values if row.get("label") and re.search(r"(?<![A-Za-z0-9])" + re.escape(row["label"]) + r"(?![A-Za-z0-9])", question, re.I)]
    if len(named) == 2 and re.search(r"相差|差值|多多少|少多少|差多少", question):
        if printed:
            return f"按图中标注，{named[0]['label']} 与 {named[1]['label']} 的数值相差 {abs(named[0]['value']-named[1]['value']):.3g}{unit}。"
        return f"按图表刻度估算，{named[0]['label']} 与 {named[1]['label']} 的数值相差约 {abs(named[0]['value'] - named[1]['value']):.3g}{unit}（误差约 ±{2 * error:.2g}{unit}）。"
    if len(named) == 1 and re.search(r"多少|数值|值|value", question, re.I):
        if printed:
            return f"按图中标注，{named[0]['label']} 的数值为 {named[0]['value']:g}{unit}。"
        return f"{named[0]['label']} 的数值约为 {named[0]['value']:g}{unit}（误差约 ±{error:.2g}{unit}）。"
    if re.search(r"最高|最大|最低|最小", question):
        lowest = bool(re.search(r"最低|最小", question))
        ordered = sorted(values, key=lambda row: row["value"], reverse=not lowest)
        if len(ordered) > 1 and abs(ordered[0]["value"] - ordered[1]["value"]) > 2 * error:
            first = ordered[0]
            if printed:
                return f"按图中标注，{first.get('label') or '未识别类别'}{'最低' if lowest else '最高'}，数值为 {first['value']:g}{unit}。"
            return f"按图表刻度估算，{first.get('label') or '未识别类别'}{'最低' if lowest else '最高'}，数值约为 {first['value']:g}{unit}（误差约 ±{error:.2g}{unit}）。"
    if re.search(r"趋势|增长|下降|变化", question):
        differences = [b["value"] - a["value"] for a, b in zip(values, values[1:])]
        if differences and (all(diff > 2 * error for diff in differences) or all(diff < -2 * error for diff in differences)):
            direction = "上升" if differences[0] > 0 else "下降"
            return f"按识别出的横轴次序，数值逐项{direction}，由约 {values[0]['value']:g}{unit} 变至 {values[-1]['value']:g}{unit}。"
    return visual_model_evidence.chart_summary(data) if kind == 'chart_table' else _geometry_summary(data)


def practice_questions(evidence, count):
    """Build independently computed answer choices from verifiable visual facts."""
    out = []
    seen = set()
    for row in evidence:
        data = (row.get("locator") or {}).get("structured")
        if not data:
            continue
        kind = data.get("kind", "formula")
        correct, alternatives = None, []
        if kind == "formula":
            status = data["status"]
            result = data.get("result") if status in {"computed", "specialist_computed"} else data["solutions"][0] if status == "solved" and len(data["solutions"]) == 1 else data.get('determinant') if status == 'matrix_parsed' else None
            if result and re.fullmatch(r"-?\d+(?:/\d+)?", result):
                value = Fraction(result)
                correct = str(value)
                alternatives = [str(value + offset) for offset in (1, -1, 2)]
                stem = f"根据视频中的公式 {data['source']}，{'求 ' + data['variable'] + ' 的实数解。' if status == 'solved' else '计算矩阵的行列式。' if status == 'matrix_parsed' else '计算其数值。'}"
                dimension = "计算推导"
            elif status in {"numeric_true", "numeric_false"}:
                stem = f"对视频画面中的等式 {data['source']} 进行计算，判断它是否成立。"
                correct, alternatives = ("成立", ["不成立"]) if status == "numeric_true" else ("不成立", ["成立"])
                dimension = "计算推导"
        elif kind in {"bar_chart", "line_chart", "chart_table"}:
            values = _chart_values(data)
            if len(values) >= 2 and all(value.get("label") for value in values) and len({value["label"] for value in values}) == len(values):
                ordered = sorted(values, key=lambda item: item["value"], reverse=True)
                if ordered[0]["value"] - ordered[1]["value"] > 2 * data["axis"]["error"]:
                    stem = f"观察引用视频中的{'柱状图' if kind == 'bar_chart' else '折线图' if kind == 'line_chart' else '图表'}，哪一项的数值最高？"
                    correct = ordered[0]["label"]
                    alternatives = [value["label"] for value in ordered[1:4]]
                    dimension = "关系建模"
        elif kind == "diagram":
            labels = {node["id"]: node["label"] for node in data["nodes"]}
            if len(labels) >= 3 and len(set(labels.values())) == len(labels):
                graph = {ident: set() for ident in labels}
                for edge in data["edges"]:
                    graph[edge["source"]].add(edge["target"])
                    graph[edge["target"]].add(edge["source"])
                for middle, neighbors in graph.items():
                    if len(neighbors) != 2:
                        continue
                    a, b = sorted(neighbors)
                    if b not in graph[a] and graph[a] & graph[b] == {middle}:
                        stem = f"根据画面中已识别的连线，不考虑方向，连接 {labels[a]} 与 {labels[b]} 的两段路径经过哪个中间节点？"
                        correct = labels[middle]
                        alternatives = [labels[a], labels[b]]
                        dimension = "关系建模"
                        break
        if correct is None or stem in seen:
            continue
        seen.add(stem)
        options = [{"id": "a", "text": correct, "correct": True}] + [{"id": chr(ord("b") + i), "text": value, "correct": False, "error_cause": "confuse_concept"} for i, value in enumerate(alternatives)]
        shift = len(out) % len(options)
        options = options[-shift:] + options[:-shift] if shift else options
        out.append({"stem": stem, "options": options, "dimension": dimension, "difficulty_prior": 1.5, "hints": {"1": "回到引用的画面并独立计算或读图。", "2": "核对公式两侧或使用图表纵轴刻度。", "3": row["text"]}, "citations": [{**row, "quote": row["text"]}], "repair_log": [{"result": "visual_structure_verified"}], "authored_by": "rules"})
        if len(out) >= count:
            break
    return out
