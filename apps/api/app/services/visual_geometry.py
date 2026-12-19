"""Pixel-based chart digitization and diagram connectivity, using OCR labels."""
from __future__ import annotations

import math
import re

import numpy as np


def _center(row):
    x1, y1, x2, y2 = row["bbox"]
    return (x1 + x2) / 2, (y1 + y2) / 2


def _px_rows(lines, width, height):
    return [{**row, "bbox": [v * (width if i % 2 == 0 else height) for i, v in enumerate(row["bbox"])]} for row in lines if row.get("bbox") and row.get("text")]


def _number(text):
    value = text.strip().replace("−", "-").replace(",", "")
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?%?", value):
        return float(value.rstrip("%")), "%" if value.endswith("%") else ""
    return None


def _calibrate(ticks):
    """Fit a linear scale using observed tick-label positions and reject inconsistent scales."""
    if len(ticks) < 2 or len({row[2] for row in ticks}) != 1:
        return None
    x, y, unit = zip(*ticks)
    if np.ptp(x) < 20 or np.ptp(y) <= 0 or (len(ticks) == 2 and 0 not in y):
        return None
    slope, intercept = np.polyfit(x, y, 1)
    residual = float(np.max(np.abs(np.asarray(x) * slope + intercept - y)))
    if residual > 0.07 * np.ptp(y) or len(set(y)) != len(y):
        return None
    return {"slope": float(slope), "intercept": float(intercept), "unit": unit[0], "error": float(max(residual, abs(slope) * 3)), "ticks": [{"pixel": float(a), "value": b} for a, b in zip(x, y)]}


def _axis_lines(cv, ink):
    h, w = ink.shape
    horizontal = cv.morphologyEx(ink, cv.MORPH_OPEN, cv.getStructuringElement(cv.MORPH_RECT, (max(16, w // 6), 1)))
    vertical = cv.morphologyEx(ink, cv.MORPH_OPEN, cv.getStructuringElement(cv.MORPH_RECT, (1, max(16, h // 5))))
    def boxes(mask):
        contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        return sorted((cv.boundingRect(c) for c in contours), key=lambda b: b[2] * b[3], reverse=True)[:20]
    return boxes(horizontal), boxes(vertical)


def chart_regions(cv, rgb, ink, lines):
    h, w = ink.shape
    horizontals, verticals = _axis_lines(cv, ink)
    proposals = []
    for hx, hy, hw, hh in horizontals:
        for vx, vy, vw, vh in verticals:
            x0, y0, top, right = int(vx + vw / 2), int(hy + hh / 2), vy, hx + hw
            if hw < w * 0.18 or vh < h * 0.2 or abs(hx - x0) > w * 0.05 or abs(vy + vh - y0) > h * 0.065 or right - x0 < 50:
                continue
            ticks = []
            tick_rows = []
            for row in lines:
                cx, cy = _center(row)
                number = _number(row["text"])
                if number and row["bbox"][2] <= x0 + 4 and x0 - row["bbox"][2] < w * 0.13 and top - 12 <= cy <= y0 + 12:
                    ticks.append((cy, *number))
                    tick_rows.append(row)
            scale = _calibrate(ticks)
            if scale and scale["slope"] < 0:
                proposals.append((len(ticks), (right - x0) * (y0 - top), x0, y0, top, min(right, w), scale, tick_rows))
    if not proposals:
        return []
    results = []
    used = []
    hsv = cv.cvtColor(rgb, cv.COLOR_RGB2HSV)
    color_mask = (hsv[:, :, 1] > 55).astype(np.uint8) * 255
    for _, _, x0, y0, top, right, scale, tick_rows in sorted(proposals, key=lambda p: p[:2], reverse=True):
        if any(abs(x0 - a) < 20 and abs(y0 - b) < 20 for a, b in used):
            continue
        used.append((x0, y0))
        if y0 - top < 35:
            continue
        labels = [row for row in lines if x0 <= _center(row)[0] <= right and y0 + 2 <= _center(row)[1] <= y0 + min(h * 0.13, 75)]
        labels.sort(key=lambda row: _center(row)[0])
        pad = max(2, round(w / 400))
        x1, y1 = x0 + pad, max(0, top - 2)
        x2, y2 = right, y0 - pad
        if x2 <= x1 or y2 <= y1:
            continue
        region = (slice(y1, y2), slice(x1, x2))
        def value(y):
            return round(scale["slope"] * y + scale["intercept"], 3)
        def category(x):
            if not labels:
                return None
            nearest = min(labels, key=lambda row: abs(_center(row)[0] - x))
            return nearest["text"] if abs(_center(nearest)[0] - x) <= max(18, (right - x0) / max(3, len(labels)) * 0.45) else None

        bars = []
        # Color components first; monochrome rectangles are also supported.
        for mask in (color_mask[region], ink[region]):
            _, _, stats, _ = cv.connectedComponentsWithStats(mask, connectivity=8)
            for bx, by, bw, bh, area in stats[1:]:
                if bw < 6 or bh < 8 or bw > (right - x0) * 0.36 or bh > y0 - top or area / (bw * bh) < 0.72 or abs(y1 + by + bh - y0) > max(10, (y0 - top) * 0.04):
                    continue
                cx = x1 + bx + bw / 2
                bars.append({"label": category(cx), "value": value(y1 + by), "bbox": [(x1 + bx) / w, (y1 + by) / h, (x1 + bx + bw) / w, (y1 + by + bh) / h]})
            if len(bars) >= 2:
                break
            bars.clear()
        bars.sort(key=lambda row: row["bbox"][0])
        chart_box = [max(0, min([x0] + [row["bbox"][0] for row in tick_rows]) / w), max(0, top / h), min(1, right / w), min(1, max([y0] + [row["bbox"][3] for row in labels]) / h)]
        if len(bars) >= 2:
            data = {"kind": "bar_chart", "axis": scale, "values": bars, "approximate": True}
            results.append((chart_box, data))
            continue

        # For a colored line, each hue-connected trace must span most of the
        # plot. Sample its actual pixels at printed x labels, not an assumed grid.
        if len(labels) < 3:
            continue
        series = []
        plot_hsv = hsv[region]
        for hue in range(0, 180, 15):
            # Overlapping circular hue windows tolerate H.264/JPEG color
            # shifts at the edges of thin line series.
            hue_distance = np.abs(plot_hsv[:, :, 0].astype(np.int16) - hue)
            hue_distance = np.minimum(hue_distance, 180 - hue_distance)
            mask = ((hue_distance <= 15) & (plot_hsv[:, :, 1] > 55)).astype(np.uint8) * 255
            mask = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((3, 3), dtype=np.uint8))
            _, components, stats, _ = cv.connectedComponentsWithStats(mask, connectivity=8)
            for ident, (bx, by, bw, bh, area) in enumerate(stats[1:], 1):
                if bw < (right - x0) * 0.45 or bh < 4 or area / max(1, bw * bh) > 0.5:
                    continue
                points = []
                for label in labels:
                    x = round(_center(label)[0] - x1)
                    if not 0 <= x < components.shape[1]:
                        continue
                    left, stop = max(0, x - 4), min(components.shape[1], x + 5)
                    ys = np.where(components[:, left:stop] == ident)[0]
                    if len(ys) and np.ptp(ys) < max(15, (y0 - top) * 0.12):
                        points.append({"label": label["text"], "value": value(y1 + float(np.median(ys)))})
                if len(points) >= 3:
                    values = {point["label"]: point["value"] for point in points}
                    duplicate = any(len(values.keys() & {point["label"] for point in row["values"]}) >= min(len(values), len(row["values"]))
                                    and all(abs(values[point["label"]] - point["value"]) <= 2 * scale["error"] for point in row["values"] if point["label"] in values) for row in series)
                    if not duplicate:
                        series.append({"hue_degrees": hue * 2, "values": points})
        if series:
            results.append((chart_box, {"kind": "line_chart", "axis": scale, "series": series[:8], "approximate": True}))
    return results[:4]


def diagram_regions(cv, ink, lines):
    h, w = ink.shape
    contours, _ = cv.findContours(ink, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    nodes = []
    for contour in sorted(contours, key=cv.contourArea, reverse=True)[:150]:
        x, y, nw, nh = cv.boundingRect(contour)
        if nw < w * 0.055 or nh < h * 0.04 or nw * nh > w * h * 0.32 or nw / nh > 9:
            continue
        poly = cv.approxPolyDP(contour, 0.025 * cv.arcLength(contour, True), True)
        if len(poly) != 4 or cv.contourArea(contour) < 0.72 * nw * nh:
            continue
        inside = [row for row in lines if x + 3 < _center(row)[0] < x + nw - 3 and y + 3 < _center(row)[1] < y + nh - 3]
        if not inside or any(abs(x - a[0]) + abs(y - a[1]) + abs(nw - (a[2]-a[0])) + abs(nh - (a[3]-a[1])) < 35 for a, _ in nodes):
            continue
        nodes.append(((x, y, x + nw, y + nh), " ".join(row["text"] for row in sorted(inside, key=lambda row: _center(row)[1]))))
        if len(nodes) >= 24:
            break
    if len(nodes) < 2:
        return None

    def distance(point, box):
        x, y = point
        x0, y0, x1, y1 = box
        return math.hypot(max(x0 - x, x - x1, 0), max(y0 - y, y - y1, 0)) if not (x0 < x < x1 and y0 < y < y1) else min(x - x0, x1 - x, y - y0, y1 - y)

    # Remove box interiors and borders so text strokes and rectangle sides
    # cannot masquerade as links. Hough line endpoints must approach two nodes.
    mask = ink.copy()
    for (x0, y0, x1, y1), _ in nodes:
        mask[max(0, y0 - 2):min(h, y1 + 2), max(0, x0 - 2):min(w, x1 + 2)] = 0
    segments = cv.HoughLinesP(mask, 1, np.pi / 180, threshold=18, minLineLength=max(14, round(min(w, h) * 0.04)), maxLineGap=9)
    if segments is None:
        return None
    edges = {}
    tolerance = max(12, min(w, h) * 0.035)
    short = cv.HoughLinesP(mask, 1, np.pi / 180, threshold=6, minLineLength=6, maxLineGap=3)
    short_segments = short.reshape(-1, 4) if short is not None else []

    def arrow_at(tip, inward):
        tip = np.asarray(tip, dtype=float)
        vector = np.asarray(inward, dtype=float) - tip
        direction = vector / max(1, np.linalg.norm(vector))
        signs = set()
        for sx, sy, ex, ey in short_segments:
            p, q = np.array([sx, sy], dtype=float), np.array([ex, ey], dtype=float)
            if np.linalg.norm(q - tip) < np.linalg.norm(p - tip):
                p, q = q, p
            wing = q - p
            length = np.linalg.norm(wing)
            if not 6 <= length <= min(w, h) * 0.085 or np.linalg.norm(p - tip) > 13:
                continue
            cosine = float(np.dot(wing / length, direction))
            cross = float(direction[0] * wing[1] - direction[1] * wing[0]) / length
            if 0.35 <= cosine <= 0.94 and abs(cross) >= 0.32:
                signs.add(1 if cross > 0 else -1)
        return len(signs) == 2

    for x0, y0, x1, y1 in segments.reshape(-1, 4):
        a = min(range(len(nodes)), key=lambda i: distance((x0, y0), nodes[i][0]))
        b = min(range(len(nodes)), key=lambda i: distance((x1, y1), nodes[i][0]))
        if a == b or distance((x0, y0), nodes[a][0]) > tolerance or distance((x1, y1), nodes[b][0]) > tolerance:
            continue
        key = tuple(sorted((a, b)))
        arrow_a = arrow_at((x0, y0), (x1, y1))
        arrow_b = arrow_at((x1, y1), (x0, y0))
        directed = arrow_a != arrow_b
        source, target = (b, a) if arrow_a and not arrow_b else (a, b) if directed else key
        edge = {"source": source, "target": target, "directed": directed, "bidirectional": arrow_a and arrow_b, "line": [x0 / w, y0 / h, x1 / w, y1 / h]}
        previous = edges.get(key)
        if previous and (previous["directed"] or previous["bidirectional"]) and not (directed or edge["bidirectional"]):
            continue
        vector = np.asarray([x1 - x0, y1 - y0], dtype=float)
        length = np.linalg.norm(vector)
        labels = []
        for row in lines:
            point = np.asarray(_center(row))
            if any(box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3] for box, _ in nodes):
                continue
            delta = point - [x0, y0]
            projection = float(np.dot(delta, vector)) / max(1, length ** 2)
            offset = float(np.linalg.norm(delta - projection * vector))
            if 0.15 < projection < 0.85 and 3 < offset < min(36, h * 0.08) and len(row["text"]) <= 20:
                labels.append((offset, row["text"]))
        if labels:
            edge["label"] = min(labels)[1]
            number = _number(edge["label"])
            if number:
                weight = number[0] / 100 if number[1] else number[0]
                if 0 <= weight <= 1:
                    edge["weight"] = weight
        edges[key] = edge
    if not edges:
        return None
    keep = {i for pair in edges for i in pair}
    data = {"kind": "diagram", "nodes": [{"id": i, "label": label, "bbox": [box[0]/w, box[1]/h, box[2]/w, box[3]/h]} for i, (box, label) in enumerate(nodes) if i in keep], "edges": list(edges.values())}
    boxes = [node["bbox"] for node in data["nodes"]]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)], data


def _open_axis_line_chart(cv, rgb, lines):
    """Recover multi-series charts that omit dark axis lines (e.g. OWID)."""
    h,w=rgb.shape[:2]
    ticks=[]; x_rows=[]
    for row in lines:
        number=_number(row['text'])
        if not number:
            continue
        cx,cy=_center(row)
        if cy>h*.65 and 1800<=number[0]<=2200 and number[0]==int(number[0]):
            x_rows.append(row)
        elif cx<w*.12 and h*.12<cy<h*.93:
            ticks.append((cy,*number))
    scale=_calibrate(ticks)
    if not scale or len(x_rows)<3 or scale['slope']>=0:
        return None
    bottom_group=max(([row for row in x_rows if abs(_center(row)[1]-_center(seed)[1])<h*.04] for seed in x_rows),key=len)
    bottom_group.sort(key=lambda row:_center(row)[0])
    xs=[_center(row)[0] for row in bottom_group]
    if len(xs)<3 or np.ptp(xs)<w*.45:
        return None
    bottom=min(h,int(np.median([_center(row)[1] for row in bottom_group])-3))
    top=max(0,int(min(t[0] for t in ticks)-h*.19))
    left=max(0,int(xs[0])-5);right=min(w,int(xs[-1])+5)
    if bottom-top<h*.25 or right-left<30:
        return None
    hsv=cv.cvtColor(rgb,cv.COLOR_RGB2HSV)[top:bottom,left:right]
    series=[]
    end_labels=[row for row in lines if row['bbox'][0]>=xs[-1]-max(4,w*.025) and top<=_center(row)[1]<bottom and not _number(row['text'])]
    for hue in range(0,180,12):
        diff=np.abs(hsv[:,:,0].astype(np.int16)-hue);diff=np.minimum(diff,180-diff)
        mask=((diff<=13)&(hsv[:,:,1]>35)&(hsv[:,:,2]<248)).astype(np.uint8)*255
        mask=cv.morphologyEx(mask,cv.MORPH_CLOSE,np.ones((3,3),np.uint8))
        _, labels, stats, _=cv.connectedComponentsWithStats(mask,connectivity=8)
        for ident,(bx,by,bw,bh,area) in enumerate(stats[1:],1):
            if bw<.75*(right-left) or (bh>max(5,h*.03) and area>max(12,bw*bh)*.65):
                continue
            points=[];end_y=None
            for row,x in zip(bottom_group,xs):
                ix=round(x-left);ys=np.where(labels[:,max(0,ix-3):min(labels.shape[1],ix+4)]==ident)[0]
                if len(ys) and np.ptp(ys)<h*.06:
                    end_y=top+float(np.median(ys));points.append({'label':row['text'],'value':round(scale['slope']*end_y+scale['intercept'],3)})
            if len(points)<len(xs)*.75 or end_y is None:
                continue
            near=min(end_labels,key=lambda row:abs(_center(row)[1]-end_y),default=None)
            name=near['text'].lstrip('•·● ').strip() if near and abs(_center(near)[1]-end_y)<h*.05 else None
            if not name or any(prior['name']==name for prior in series):
                continue
            series.append({'name':name,'values':points,'hue_degrees':hue*2})
    # Thin disconnected anti-aliased traces may not survive component
    # extraction. Recover them from the plotted endpoint beside its label,
    # following nearby pixels of the same color backwards through x ticks.
    for label in end_labels:
        name=label['text'].lstrip('•·● ').strip()
        if not name or any(row['name']==name for row in series):
            continue
        end_y=round(_center(label)[1]-top);end_x=round(xs[-1]-left)
        if not 0<=end_y<hsv.shape[0] or not 0<=end_x<hsv.shape[1]:
            continue
        patch=hsv[max(0,end_y-8):min(hsv.shape[0],end_y+9),max(0,end_x-5):min(hsv.shape[1],end_x+6)]
        colored=patch[(patch[:,:,1]>40)&(patch[:,:,2]<245)]
        if not len(colored):
            continue
        target=int(np.median(colored[:,0]));diff=np.abs(hsv[:,:,0].astype(np.int16)-target);diff=np.minimum(diff,180-diff)
        trace=(diff<=13)&(hsv[:,:,1]>30)&(hsv[:,:,2]<248)
        previous=float(end_y);points=[]
        for tick,x in reversed(list(zip(bottom_group,xs))):
            ix=round(x-left);ys=np.where(trace[:,max(0,ix-4):min(trace.shape[1],ix+5)])[0]
            if not len(ys):
                continue
            ys=ys[np.abs(ys-previous)<=max(12,h*.10)]
            if not len(ys):
                continue
            nearest=float(ys[np.argmin(np.abs(ys-previous))]);near=ys[np.abs(ys-nearest)<=5]
            previous=float(np.median(near));points.append({'label':tick['text'],'value':round(scale['slope']*(top+previous)+scale['intercept'],3)})
        if len(points)>=.75*len(xs):
            series.append({'name':name,'values':list(reversed(points)),'hue_degrees':target*2,'trace':'endpoint_color'})
    if not series:
        return None
    return [0,top/h,1,min(1,max(row['bbox'][3] for row in bottom_group)/h)], {'kind':'line_chart','axis':scale,'series':series,'approximate':True,'method':'open_axis_multiseries'}


def analyze(image, lines):
    try:
        import cv2 as cv
    except ImportError:
        return [], "unavailable"
    rgb = np.asarray(image.convert("RGB"))
    h, w = rgb.shape[:2]
    if min(h, w) < 60:
        return [], "opencv"
    # Use the dominant background color instead of assuming white slides.
    background = np.median(rgb[::8, ::8].reshape(-1, 3), axis=0)
    contrast = np.max(np.abs(rgb.astype(np.float32) - background), axis=2)
    ink = (contrast > 65).astype(np.uint8) * 255
    rows = _px_rows(lines, w, h)
    found = chart_regions(cv, rgb, ink, rows)
    if not any(row[1]['kind']=='line_chart' for row in found):
        open_lines=_open_axis_line_chart(cv,rgb,rows)
        if open_lines:
            found.append(open_lines)
    diagram = diagram_regions(cv, ink, rows)
    if diagram:
        found.append(diagram)
    return found, "opencv"
