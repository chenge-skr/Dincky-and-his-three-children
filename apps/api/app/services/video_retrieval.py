"""Question-conditioned evidence expansion for indexed lecture videos."""
from __future__ import annotations

import hashlib
import math
import re

import numpy as np
from sqlalchemy.orm import Session

from ..models.entities import Concept, Evidence, Resource
from . import llm, video_index, video_jobs, video_models
from .debate import quote_hit

VISUAL_QUESTION = re.compile(r"画面|图[中上里]|圈[中出]|框选|这个式|这一项|这两项|这一步|板书|箭头|屏幕|方框|公式|figure|diagram|this equation", re.I)
DEICTIC = re.compile(r"这[里个一步两]|此处|这[张幅页]|圈[中出]|框选|this|here", re.I)
UNCERTAIN = re.compile(r"^\s*(无法|不能|不确定|证据不足|没有找到|cannot|insufficient)", re.I)


def valid_bbox(box) -> list[float] | None:
    if box is None:
        return None
    if len(box) != 4 or not all(math.isfinite(value) and 0 <= value <= 1 for value in box):
        raise ValueError("框选坐标必须是四个 0～1 的归一化数值")
    if box[2] <= box[0] or box[3] <= box[1]:
        raise ValueError("框选区域必须具有正宽高")
    return list(box)


def box_intersects(a, b):
    if not a or not b:
        return False
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _citation(row: Evidence, resource: Resource) -> dict:
    locator = row.locator or {}
    kind = locator.get("kind", "")
    generation = locator.get("generation")
    filename = locator.get("frame_file")
    image_url = f"/api/courses/{resource.course_id}/videos/{resource.id}/frames/{generation}/{filename}" if kind == "video_frame" and generation and filename else None
    return {"kind": "frame" if kind == "video_frame" else "cue" if kind == "video_cue" else "document",
            "resource_id": resource.id, "source_title": resource.title, "t_start": row.t_start or 0,
            "t_end": row.t_end if row.t_end is not None else row.t_start or 0, "text": row.text, "evidence_id": row.id,
            "bbox": row.bbox if kind == "video_frame" else None, "image_url": image_url, "page": row.page}


def _recheck_frame(db: Session, resource: Resource, index: dict, t_ms: int, bbox: list[float] | None) -> list[Evidence]:
    directory = video_jobs.directory_for(resource)
    path = video_jobs.local_path(resource)
    if not directory or path is None:
        return []
    key = hashlib.sha256(f"{t_ms}:{bbox}".encode()).hexdigest()[:16]
    filename = f"query-{key}.jpg"
    existing = [row for row in db.query(Evidence).filter_by(resource_id=resource.id).all() if (row.locator or {}).get("query_key") == key]
    if existing:
        return existing
    image, actual = video_index.extract_frame(path, t_ms, directory / filename)
    if bbox:
        left, top = int(bbox[0] * image.width), int(bbox[1] * image.height)
        right, bottom = math.ceil(bbox[2] * image.width), math.ceil(bbox[3] * image.height)
        crop = image.crop((left, top, right, bottom))
        # Small text gets a dedicated higher-density OCR pass; preserve the
        # mapping back to original full-frame normalized coordinates.
        if crop.width < 640:
            scale = min(4, 640 / max(1, crop.width))
            crop = crop.resize((max(1, round(crop.width * scale)), max(1, round(crop.height * scale))))
        lines = video_index._recognize(crop)
        for line in lines:
            x0, y0, x1, y1 = line["bbox"]
            line["bbox"] = [(left + x0 * (right - left)) / image.width, (top + y0 * (bottom - top)) / image.height,
                            (left + x1 * (right - left)) / image.width, (top + y1 * (bottom - top)) / image.height]
    else:
        lines = video_index._recognize(image)
    concepts = db.query(Concept).filter_by(course_id=resource.course_id).all()
    rows = []
    for line in lines:
        row = Evidence(course_id=resource.course_id, resource_id=resource.id, concept_code=video_jobs.match_concept(line["text"], concepts),
                       text=line["text"], norm_text=line["text"], bbox=line["bbox"], t_start=actual, t_end=min(index["duration_ms"], actual + 1),
                       version_hash=(resource.meta or {}).get("content_hash", "")[:32],
                       locator={"kind": "video_frame", "generation": directory.name, "frame_file": filename, "query_key": key,
                                "bbox_format": "normalized_xyxy", "t_start": actual, "t_end": min(index["duration_ms"], actual + 1), "ocr_confidence": line.get("confidence")})
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


def _model_answer(question: str, citations: list[dict]):
    # The output references concrete evidence IDs and exact quotations. The
    # caller can expand context on refusal or failed validation.
    context = "\n".join(f"[{i + 1}] {row['kind']} @{row['t_start'] / 1000:.2f}s {row['text'][:800]}" for i, row in enumerate(citations))
    output = llm.chat_json(
        "你是课堂视频导师。只能使用给定材料。只输出 JSON："
        '{"answer":"...","declined":false,"references":[{"index":1,"quote":"对应材料中的原句"}]}。'
        "每个主要结论需引用编号；证据不足时 declined=true。引号内容必须能在对应材料中找到。",
        f"问题：{question}\n证据：\n{context}", timeout=30,
    )
    if not isinstance(output, dict) or output.get("declined") or not isinstance(output.get("answer"), str) or UNCERTAIN.search(output["answer"]):
        return None
    refs = output.get("references")
    if not isinstance(refs, list) or not refs:
        return None
    selected = []
    for reference in refs:
        try:
            number = int(reference["index"])
            quote = str(reference["quote"])
            if not 1 <= number <= len(citations) or not quote_hit(quote, [citations[number - 1]["text"]]):
                return None
            selected.append(number - 1)
        except (KeyError, TypeError, ValueError):
            return None
    mentioned = [int(value) - 1 for value in re.findall(r"\[(\d+)\]", output["answer"])]
    if not mentioned or any(value not in selected for value in mentioned):
        return None
    # Keep the numbered evidence array aligned with the answer.
    return output["answer"], citations


def ask_indexed(
    db: Session,
    resource: Resource,
    index: dict,
    t_ms: int,
    question: str,
    bbox=None,
    explain: bool = False,
) -> dict:
    bbox = valid_bbox(bbox)
    if t_ms >= index["duration_ms"]:
        return {"mode": "preset", "declined": True, "answer": "这个时间点超出视频范围。", "citations": [], "trace": []}
    query = video_index.terms(question)
    visual_required = bool(bbox or VISUAL_QUESTION.search(question))
    deictic = bool(bbox or DEICTIC.search(question))
    trace = []
    pool = {}
    resources = {resource.id: resource}
    segments = index["segments"]
    current = next((segment for segment in segments if segment["start"] <= t_ms < segment["end"]), None)
    current_id = current["id"] if current else None
    frames = index["frames"]
    cues = index["cues"]

    def add_ids(ids):
        keys = list({int(value) for value in ids if value is not None and int(value) not in pool})
        if keys:
            for row in db.query(Evidence).filter(Evidence.id.in_(keys), Evidence.resource_id == resource.id).all():
                pool[row.id] = row

    def rank():
        scored = []
        for row in pool.values():
            kind = (row.locator or {}).get("kind")
            if bbox and row.resource_id == resource.id and kind == "video_frame" and (not box_intersects(row.bbox, bbox) or abs((row.t_start or 0) - t_ms) > 1000):
                continue
            tokens = video_index.terms(row.text)
            relevance = len(query & tokens) / max(1, len(query))
            near = math.exp(-abs((row.t_start or 0) - t_ms) / 45000) if row.resource_id == resource.id else 0
            region = 1.0 if bbox and box_intersects(row.bbox, bbox) and row.resource_id == resource.id else 0
            locator = row.locator or {}
            confidence = locator.get("ocr_confidence", locator.get("confidence"))
            reliability = max(0.3, min(1.0, float(confidence))) if isinstance(confidence, (float, int)) else 1.0
            score = (relevance * 2 + near * (0.8 if deictic else 0.25) + region * 2) * (0.5 + 0.5 * reliability)
            scored.append((score, row.id, row))
        # Greedy marginal evidence gain includes new query terms and new
        # modalities; adjacent duplicate captions cannot fill every slot.
        remaining = []
        seen = {}
        for item in sorted(scored, key=lambda item: (-item[0], item[1])):
            row = item[2]
            signature = (row.resource_id, (row.locator or {}).get("kind"), re.sub(r"\s+", "", row.text.casefold()))
            points = seen.setdefault(signature, [])
            if points and any(abs((row.t_start or 0) - point) < 15000 for point in points):
                continue
            points.append(row.t_start or 0)
            remaining.append(item)
        chosen = []
        covered = set()
        modalities = set()
        while remaining and len(chosen) < 8:
            def gain(item):
                base, _, row = item
                tokens = video_index.terms(row.text)
                kind = (row.locator or {}).get("kind")
                novelty = len((query & tokens) - covered) / max(1, len(query))
                duplicate = max((video_index.overlap(tokens, video_index.terms(other.text)) for other in chosen), default=0.0)
                new_modality = 0.22 if kind not in modalities else 0.0
                return base + 0.7 * novelty + new_modality - 0.35 * duplicate
            item = max(remaining, key=gain)
            remaining.remove(item)
            row = item[2]
            chosen.append(row)
            covered.update(query & video_index.terms(row.text))
            modalities.add((row.locator or {}).get("kind"))
        # Reserve at least one source per required modality if it exists.
        if visual_required:
            for wanted in ("video_frame", "video_cue"):
                if wanted in modalities:
                    continue
                candidates = [item for item in scored if (item[2].locator or {}).get("kind") == wanted]
                if candidates:
                    chosen.append(max(candidates, key=lambda item: (item[0], -item[1]))[2])
        return chosen[:10]

    def sufficient(rows):
        if not rows:
            return False
        token_union = set().union(*(video_index.terms(row.text) for row in rows))
        coverage = len(query & token_union) / max(1, len(query))
        kinds = {(row.locator or {}).get("kind") for row in rows}
        region_hit = any(box_intersects(row.bbox, bbox) and (row.locator or {}).get("kind") == "video_frame" for row in rows) if bbox else False
        if visual_required and "video_frame" not in kinds:
            return False
        if bbox and not region_hit:
            return False
        if deictic and visual_required and "video_cue" not in kinds:
            # A deictic explanation generally needs both what appears and what
            # was explained. A simple transcription of a selected region is safe.
            return bool(region_hit and re.search(r"写了|文字|读|识别|是什么", question))
        return coverage >= 0.25 or (deictic and (region_hit or len(query) <= 4))

    def record(stage):
        rows = rank()
        trace.append({"stage": stage, "candidates": len(pool), "selected": len(rows), "sufficient": sufficient(rows)})
        return rows

    # Ordered evidence prefixes. Each successive stage adds actual previously
    # unavailable observations, and expensive re-decoding is conditional.
    add_ids([cue.get("evidence_id") for cue in cues if cue["end"] >= t_ms - 45000 and cue["start"] <= t_ms + 2000])
    rows = record("local_audio")
    if not sufficient(rows) or visual_required:
        nearby = [frame for frame in frames if current and frame["id"] in current["frame_ids"]]
        if not nearby:
            nearby = sorted(frames, key=lambda frame: abs(frame["t"] - t_ms))[:2]
        nearby = sorted(nearby, key=lambda frame: abs(frame["t"] - t_ms))[:3]
        add_ids([line.get("evidence_id") for frame in nearby for line in frame["lines"]])
        rows = record("local_visual")
    if not sufficient(rows) or visual_required and bbox:
        # Actual high-resolution read of the paused point. This is a new
        # observation, rather than a larger prompt containing old thumbnails.
        try:
            for row in _recheck_frame(db, resource, index, t_ms, bbox):
                pool[row.id] = row
        except Exception as exc:
            trace.append({"stage": "focused_decode", "error": str(exc)[:100]})
        rows = record("focused_decode")
    if not sufficient(rows):
        # Use global lexical anchors, then expand along bounded graph edges.
        visual_query = None
        if index["metrics"].get("visual_mode") == "clip":
            try:
                visual_query = video_models.encode_query(question)
            except Exception:
                pass
        def relevance(segment):
            lexical = len(query & set(segment["terms"])) / max(1, len(query))
            vector = segment.get("visual_anchor") or []
            clip_score = float(np.dot(visual_query, vector)) if visual_query is not None and len(vector) == len(visual_query) else 0.0
            return lexical + 0.15 * max(0.0, clip_score) * float(segment["gates"].get("visual", 0))
        anchors = index.get("knowledge_anchors") or []
        anchor_matches = sorted(anchors, key=lambda anchor: len(query & set(anchor["terms"])), reverse=True)[:3]
        routed = {ident for anchor in anchor_matches if query & set(anchor["terms"]) for ident in anchor["segment_ids"]}
        candidates = [segment for segment in segments if not routed or segment["id"] in routed]
        ranked = sorted((segment for segment in candidates if relevance(segment) > 0), key=relevance, reverse=True)[:4]
        ids = {segment["id"] for segment in ranked}
        if current_id is not None:
            ids.add(current_id)
        for segment in ranked:
            ids.update(segment["links"][:3])
        related = [segment for segment in segments if segment["id"] in ids]
        frame_ids = {ident for segment in related for ident in segment["frame_ids"]}
        add_ids([line.get("evidence_id") for frame in frames if frame["id"] in frame_ids for line in frame["lines"]])
        add_ids([cue.get("evidence_id") for cue in cues if any(cue["start"] < segment["end"] and cue["end"] > segment["start"] for segment in related)])
        rows = record("sparse_anchor_graph")
    if not sufficient(rows) and not bbox:
        from .qa import retrieve

        for row in retrieve(db, resource.course_id, question, limit=4):
            if row.resource_id != resource.id:
                source = db.get(Resource, row.resource_id)
                if source:
                    resources[source.id] = source
                    pool[row.id] = row
        rows = record("course_evidence")
    citations = [_citation(row, resources[row.resource_id]) for row in rows]
    if not sufficient(rows):
        db.commit()
        return {"mode": "preset", "declined": True, "answer": "现有视频与课程资料还不足以证实这个问题。可缩小框选区域、补充字幕，或换一个更具体的问法。", "citations": citations, "trace": trace}
    if explain and llm.enabled():
        result = _model_answer(question, citations)
        if result:
            db.commit()
            return {"mode": "model", "declined": False, "answer": result[0], "citations": result[1], "trace": trace}
        # If a cheap prefix passed retrieval but the answer model rejected the
        # evidence, expand exactly once to the global course evidence.
        if not bbox and not any(item["stage"] == "course_evidence" for item in trace):
            from .qa import retrieve

            for row in retrieve(db, resource.course_id, question, limit=8):
                if row.resource_id not in resources:
                    source = db.get(Resource, row.resource_id)
                    if source:
                        resources[source.id] = source
                if row.resource_id in resources:
                    pool[row.id] = row
            rows = record("model_requested_expansion")
            citations = [_citation(row, resources[row.resource_id]) for row in rows]
            result = _model_answer(question, citations)
            if result:
                db.commit()
                return {"mode": "model", "declined": False, "answer": result[0], "citations": result[1], "trace": trace}
        db.commit()
        return {"mode": "model", "declined": True, "answer": "已查到候选材料，但模型未能提供通过引用核验的回答。", "citations": citations, "trace": trace}
    # Offline path exposes the actual source text. It makes no inferred claim
    # beyond what the evidence itself contains.
    answer = "已定位到以下原始证据（离线摘录）：\n" + "\n".join(f"[{index + 1}] {row['text']}" for index, row in enumerate(citations))
    db.commit()
    return {"mode": "preset", "declined": False, "answer": answer, "citations": citations, "trace": trace}
