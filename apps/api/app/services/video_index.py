"""Budgeted lecture video indexing: adaptive sampling, fusion and sparse anchors."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

from . import knowledge_gain, ocr, video_models

VERSION = 1
KNOWLEDGE = re.compile(r"定义|公式|定理|推导|因此|所以|注意|例题|证明|条件|关键|definition|theorem|formula|example|therefore", re.I)
TIMESTAMP = re.compile(r"pts_time:([\d.eE+-]+)")
STOP = {"什么", "怎么", "为什么", "这里", "这个", "一下", "老师", "视频", "请问", "如何", "the", "what", "why", "how", "is", "a", "to", "of", "this", "in"}


def terms(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-zA-Z][a-zA-Z0-9_]*|\d+(?:\.\d+)?", text.lower()))
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        tokens.update(run[index:index + 2] for index in range(len(run) - 1))
    return tokens - STOP - {"为什", "么要", "为何", "的是", "么是"}


def overlap(left: set[str], right: set[str]) -> float:
    return len(left & right) / max(1, len(left | right))


def _run(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    result = subprocess.run(args, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace")[-800:])
    return result


def probe(path: Path) -> dict:
    result = _run(["ffprobe", "-v", "error", "-show_entries", "stream=index,codec_type,codec_name,width,height,avg_frame_rate:format=duration", "-of", "json", str(path)], 20)
    data = json.loads(result.stdout)
    stream = next((item for item in data.get("streams", []) if item.get("codec_type") == "video"), None)
    duration = float(data.get("format", {}).get("duration") or 0)
    if not stream or not math.isfinite(duration) or duration <= 0:
        raise ValueError("无法解码视频轨道或确定时长")
    return {"duration_ms": round(duration * 1000), "streams": data["streams"], "width": stream["width"], "height": stream["height"]}


def parse_srt(text: str) -> list[dict]:
    def ms(value: str) -> int:
        hour, minute, second = value.replace(",", ".").split(":")
        return round((int(hour) * 3600 + int(minute) * 60 + float(second)) * 1000)

    result = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = block.splitlines()
        index = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if index is None:
            continue
        try:
            start, end = (ms(part.strip().split()[0]) for part in lines[index].split("-->"))
        except (ValueError, IndexError):
            continue
        body = re.sub(r"<[^>]+>", "", " ".join(lines[index + 1:])).strip()
        if body and end > start:
            result.append({"start": start, "end": end, "text": body})
    return sorted(result, key=lambda item: item["start"])


def audio_track(path: Path, info: dict) -> tuple[list[dict], str, list[str]]:
    warnings = []
    streams = info["streams"]
    if any(item["codec_type"] == "subtitle" for item in streams):
        try:
            result = _run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:s:0", "-f", "srt", "pipe:1"], 120)
            cues = parse_srt(result.stdout.decode("utf-8", "replace"))
            if cues:
                return cues, "embedded_subtitles", warnings
        except Exception as exc:
            warnings.append(f"内嵌字幕不能转换：{exc}")
    if not any(item["codec_type"] == "audio" for item in streams):
        return [], "no_audio", warnings
    try:
        cues = video_models.transcribe(path, info["duration_ms"])
        if cues is not None:
            return cues, "faster_whisper", warnings
    except Exception as exc:
        warnings.append(f"ASR 失败：{type(exc).__name__}: {exc}")
    warnings.append("音频存在，但未获得字幕；请配置本地 VIDEO_ASR_MODEL")
    return [], "unavailable", warnings


def _small_feature(frame: np.ndarray) -> np.ndarray:
    # Preserve layout as well as luminance. Spatially aligned patch differences
    # make small formula changes visible even on otherwise identical slides.
    resized = np.asarray(Image.fromarray(frame).resize((24, 14)), dtype=np.float32) / 255
    return resized.mean(axis=2).reshape(-1)


def _frame_change(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    diff = np.abs(a - b).mean(axis=2) / 255.0
    height, width = diff.shape
    patches = diff[:height // 6 * 6, :width // 8 * 8].reshape(height // 6, 6, width // 8, 8).mean(axis=(1, 3))
    return float(diff.mean()), float(np.quantile(patches, 0.98))


def describe_frames(frames, step: int, duration_ms: int):
    if not len(frames):
        raise ValueError("没有可解码的候选帧")
    candidates = []
    features = []
    previous = frames[0].astype(np.float32)
    stable = previous
    for index, raw in enumerate(frames):
        frame = raw.astype(np.float32)
        change, local = _frame_change(frame, previous)
        cumulative, cumulative_local = _frame_change(frame, stable)
        global_change = max(change, cumulative * 0.7)
        local_change = max(local, cumulative_local * 0.7)
        candidates.append({"t": min(duration_ms - 1, index * step), "visual": min(1.0, global_change * 5), "local": min(1.0, local_change * 4),
                           "instant": min(1.0, change * 5), "instant_local": min(1.0, local * 4)})
        features.append(_small_feature(raw))
        if global_change > 0.04 or local_change > 0.13:
            stable = frame
        previous = frame
    return candidates, features


def scan_video(path: Path, duration_ms: int, max_candidates: int = 3600) -> tuple[list[dict], list[np.ndarray], int]:
    # Fixed-interval, low-resolution decode is a cheap global survey; expensive
    # OCR, high-resolution decoding and learned features are budgeted later.
    width, height = 256, 144
    step = max(1000, math.ceil(duration_ms / max_candidates))
    result = _run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-i", str(path), "-an", "-sn", "-vf", f"fps=1000/{step},scale={width}:{height}:flags=area", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"], max(120, math.ceil(duration_ms / 1000)))
    size = width * height * 3
    frames = np.frombuffer(result.stdout, dtype=np.uint8).reshape(-1, height, width, 3)[:max_candidates + 1]
    candidates, features = describe_frames(frames, step, duration_ms)
    enrich_pilots(frames, candidates)
    return candidates, features, step


def enrich_pilots(frames, candidates):
    # A bounded OCR pilot measures actual text changes (including formulas),
    # independently of pixel motion. Keep the expensive full OCR for selection.
    if ocr.selected_engine():
        pilot = set(np.linspace(0, len(candidates) - 1, min(8, len(candidates))).round().astype(int))
        pilot.update(sorted(range(len(candidates)), key=lambda i: -candidates[i]["local"])[:8])
        from . import visual_understanding
        previous_tokens = set()
        previous_structure = set()
        for i in sorted(pilot):
            image = Image.fromarray(frames[i])
            lines = _recognize(image)
            text = " ".join(row["text"] for row in lines)
            tokens = terms(text)
            candidates[i]["ocr_novelty"] = len(tokens - previous_tokens) / max(1, len(tokens))
            candidates[i]["ocr_knowledge"] = min(1.0, len(KNOWLEDGE.findall(text)) / 2)
            if tokens:
                previous_tokens = tokens
            # Only the bounded pilot runs structure analysis; a new formula or
            # calibrated chart can raise the score despite small pixel motion.
            if os.environ.get("VIDEO_STRUCTURE_PILOT", "1") != "0":
                try:
                    structured, _ = visual_understanding.analyze_frame(image, lines, workers=1, specialists=False)
                    signature = visual_understanding.signature(lines, structured)
                    if signature:
                        candidates[i]["structured_gain"] = len(signature - previous_structure) / len(signature)
                        previous_structure = signature
                except Exception:
                    # A failed optional pilot must not invalidate the scan.
                    pass
    if video_models.configured_path("VIDEO_CLIP_MODEL"):
        # STAP-style feature differences on a bounded semantic pilot. Every
        # other candidate still has cheap pixel/patch features and audio signals.
        pilot = set(np.linspace(0, len(candidates) - 1, min(4, len(candidates))).round().astype(int))
        pilot.update(sorted(range(len(candidates)), key=lambda i: -candidates[i]["instant_local"])[:4])
        positions = sorted(pilot)
        try:
            encoded = video_models.encode_visual([Image.fromarray(frames[i]) for i in positions])
            if encoded is not None:
                previous_embedding = None
                for i, vector in zip(positions, encoded):
                    if previous_embedding is not None:
                        candidates[i]["semantic"] = min(1.0, max(0.0, 1 - float(np.dot(vector, previous_embedding))) * 3)
                    else:
                        candidates[i]["semantic"] = 0.0
                    previous_embedding = vector
        except Exception:
            # Full-resolution encoder retries independently and records errors.
            pass


def score_candidates(candidates: list[dict], cues: list[dict], step: int) -> None:
    cue_index = 0
    previous: set[str] = set()
    for candidate in candidates:
        t = candidate["t"]
        while cue_index < len(cues) and cues[cue_index]["end"] < t - 2000:
            cue_index += 1
        nearby = []
        for index in range(cue_index, len(cues)):
            cue = cues[index]
            if cue["start"] > t + max(step, 2000):
                break
            nearby.append(cue["text"])
        speech = " ".join(nearby)
        tokens = terms(speech)
        novelty = len(tokens - previous) / max(1, len(tokens)) if tokens else 0.0
        knowledge = max(min(1.0, len(KNOWLEDGE.findall(speech)) / 2), candidate.get("ocr_knowledge", 0.0))
        visual = max(float(candidate["visual"]), candidate.get("semantic", 0.0))
        local = max(float(candidate["local"]), candidate.get("ocr_novelty", 0.0))
        # Disagreement prompts more inspection rather than inventing missing
        # observations. A quiet/static segment still receives coverage anchors.
        uncertainty = abs(local - novelty) if tokens else local * 0.5
        candidate.update(audio=novelty, knowledge=knowledge, uncertainty=uncertainty, audio_present=bool(tokens),
                         score=round(0.25 * visual + 0.30 * local + 0.20 * novelty + 0.15 * knowledge + 0.10 * uncertainty, 5))
        if tokens:
            previous = tokens


def choose_frames(candidates: list[dict], features: list[np.ndarray], budget: int, duration_ms: int, *, learned: bool = False) -> list[int]:
    budget = max(1, min(len(candidates), budget))
    # A coverage floor prevents short highlights from exhausting the budget.
    coverage = min(budget, max(1, min(math.ceil(duration_ms / 60_000), budget // 2 or 1)))
    # Stable slide-state boundaries have high instantaneous novelty. Preserve
    # each when affordable instead of spending the budget repeatedly on one
    # long-lasting slide or its transition.
    score_key = "learned_score" if learned else "score"
    boundaries = [0]
    for index, candidate in enumerate(candidates[1:], 1):
        if candidate.get("instant_local", candidate["local"]) >= 0.6 and candidate["t"] - candidates[boundaries[-1]]["t"] >= 1000:
            boundaries.append(index)
    if learned and len(boundaries) > budget:
        boundaries = [i for i in boundaries if i == 0 or candidates[i][score_key] >= 0.6]
    selected = set(boundaries) if len(boundaries) <= budget else set()
    for part in np.array_split(np.arange(len(candidates)), coverage):
        if len(part) and not selected.intersection(int(index) for index in part) and len(selected) < budget:
            selected.add(int(max(part, key=lambda index: candidates[int(index)][score_key])))
    if len(selected) < budget:
        selected.add(0)
    timestamps = np.asarray([item["t"] for item in candidates], dtype=np.float32)
    scores = np.asarray([item[score_key] for item in candidates], dtype=np.float32)
    matrix = np.asarray(features, dtype=np.float32)
    nearest = np.full(len(candidates), np.inf, dtype=np.float32)
    redundancy = np.zeros(len(candidates), dtype=np.float32)

    def update(index):
        distance = np.abs(timestamps - timestamps[index])
        np.minimum(nearest, distance, out=nearest)
        similarity = 1 - np.minimum(1, np.abs(matrix - matrix[index]).mean(axis=1) * 6)
        np.maximum(redundancy, similarity * np.exp(-distance / 15000), out=redundancy)

    for index in selected:
        update(index)
    while len(selected) < budget:
        marginal = scores + 0.25 * np.minimum(1.0, nearest / 60000) - 0.25 * redundancy
        marginal[list(selected)] = -np.inf
        index = int(np.argmax(marginal))
        selected.add(index)
        update(index)
    return sorted(selected)


def apply_learned_scores(candidates, features) -> bool:
    predictions = knowledge_gain.predict(candidates, features)
    if predictions is None:
        return False
    for row, prediction in zip(candidates, predictions):
        row["gain_probability"] = float(prediction)
        # Keep a small contribution from explicit OCR/CLIP and speech signals
        # when model training and deployment have different modality availability.
        base = 0.85 * prediction + 0.15 * row["score"]
        # The trained checkpoint retains its input schema. Structure is a
        # separately observable, bounded supplemental signal.
        row["learned_score"] = float(base + 0.15 * row.get("structured_gain", 0) * (1 - base))
    return True


def extract_frame(path: Path, target_ms: int, output: Path | None = None) -> tuple[Image.Image, int]:
    # Actual PTS is captured from showinfo, including seek/decode rounding.
    result = _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "info", "-ss", f"{target_ms / 1000:.3f}", "-copyts", "-start_at_zero", "-i", str(path), "-an", "-sn", "-vf", "scale='min(1280,iw)':-2,showinfo", "-frames:v", "1", "-c:v", "mjpeg", "-q:v", "3", "-f", "image2pipe", "pipe:1"], 30)
    matches = TIMESTAMP.findall(result.stderr.decode("utf-8", "replace"))
    if not matches or not result.stdout:
        raise ValueError("无法确定所选画面的真实时间戳")
    actual_ms = max(0, round(float(matches[0]) * 1000))
    image = Image.open(BytesIO(result.stdout)).convert("RGB")
    if output:
        output.write_bytes(result.stdout)
    return image, actual_ms


def extract_selected(path: Path, targets: list[int], directory: Path, duration_ms: int) -> list[tuple[str, int]]:
    """Decode sequentially once, emitting the first real frame at each target."""
    conditions = []
    for t in targets:
        seconds = f"{t / 1000:.3f}"
        conditions.append(f"gte(t,{seconds})*(isnan(prev_selected_t)+lt(prev_selected_t,{seconds}))")
    expression = "gt(" + "+".join(conditions) + ",0)"
    result = _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "info", "-threads", "2", "-i", str(path), "-an", "-sn", "-vf",
                   f"setpts=PTS-STARTPTS,select='{expression}',scale='min(1280,iw)':-2,showinfo", "-fps_mode", "vfr", "-q:v", "3", "-start_number", "0", str(directory / "frame-%04d.jpg")], max(120, math.ceil(duration_ms / 1000)))
    timestamps = [round(float(value) * 1000) for value in TIMESTAMP.findall(result.stderr.decode("utf-8", "replace"))]
    files = sorted(directory.glob("frame-*.jpg"))
    if len(files) != len(timestamps):
        raise RuntimeError("帧数与实际 PTS 数量不一致")
    return [(file.name, t) for file, t in zip(files, timestamps)]


def _recognize(image: Image.Image) -> list[dict]:
    rows = []
    for line in ocr.ocr_image(image).get("lines") or []:
        box = line.get("bbox")
        if not box or len(box) != 4:
            continue
        normalized = [max(0.0, min(1.0, float(value) / (image.width if index % 2 == 0 else image.height))) for index, value in enumerate(box)]
        if normalized[2] <= normalized[0] or normalized[3] <= normalized[1]:
            continue
        rows.append({"text": line["text"], "bbox": normalized, "confidence": line.get("confidence")})
    return rows


def _softmax(values: list[float], enabled: list[bool]) -> list[float]:
    weights = [math.exp(value) if active else 0.0 for value, active in zip(values, enabled)]
    return [weight / max(sum(weights), 1e-12) for weight in weights]


def _mean_vectors(vectors: list) -> list[float]:
    valid = [np.asarray(vector, dtype=np.float32) for vector in vectors if len(vector)]
    if not valid:
        return []
    return video_models.unit(np.mean(valid, axis=0)).tolist()


def _similarity(left: list, right: list) -> float:
    if not left or len(left) != len(right):
        return 0.0
    return max(0.0, float(np.dot(left, right)))


def build_anchors(frames: list[dict], cues: list[dict], duration: int, candidates: list[dict]) -> list[dict]:
    # Knowledge episodes: major visual discontinuity or bounded speech chunk.
    boundaries = [0]
    for row in candidates:
        t = row["t"]
        gap = t - boundaries[-1]
        if gap >= 60_000 or (gap >= 1000 and (row["visual"] >= 0.55 or row.get("instant_local", 0) >= 0.6)):
            boundaries.append(t)
    if boundaries[-1] < duration:
        boundaries.append(duration)
    segments = []
    previous_state = None
    previous_time = 0
    for index, (start, end) in enumerate(zip(boundaries, boundaries[1:])):
        matching = [row for row in frames if start <= row["t"] < end]
        phrases = [row["text"] for row in cues if row["end"] > start and row["start"] < end]
        from .visual_understanding import frame_rows
        visual_text = [line["text"] for row in matching for line in frame_rows(row)]
        text = " ".join(phrases + visual_text)
        movement = max((row["local"] for row in matching), default=0.0)
        visual = _mean_vectors([row.get("visual_embedding") or [] for row in matching])
        dynamic = _mean_vectors([row.get("dynamic_embedding") or [] for row in matching])
        weights = _softmax([0.8 + 0.6 * bool(visual_text), 0.2 + 2.1 * movement, 1.1], [bool(visual_text or visual), bool(dynamic), bool(phrases)])
        # Timestamp-sensitive recurrent state over visual features. This is a
        # training-free leaky state model, not a trained Mamba implementation.
        state = []
        if visual:
            current = np.asarray(visual)
            elapsed = max(0.0, (start - previous_time) / 1000)
            carry = math.exp(-elapsed / 90) * (1 - 0.7 * movement)
            if previous_state is not None and previous_state.shape == current.shape:
                current = carry * previous_state + (1 - carry) * current
            previous_state = video_models.unit(current)
            previous_time = start
            state = previous_state.tolist()
        segments.append({"id": index, "start": start, "end": end, "frame_ids": [row["id"] for row in matching],
                         "terms": sorted(terms(text)), "text": text[:1800], "visual_anchor": visual, "dynamic_anchor": dynamic,
                         "state": state, "gates": dict(zip(("visual", "dynamic", "audio"), weights)), "links": []})
    postings = defaultdict(list)
    for segment in segments:
        for token in segment["terms"]:
            postings[token].append(segment["id"])
    # Bounded sparse retrieval via inverted index; temporal links are always
    # present and semantic links are capped, avoiding dense N×N attention.
    for segment in segments:
        sid = segment["id"]
        related = Counter()
        for token in segment["terms"]:
            rows = postings[token]
            if len(rows) <= 64:
                for other in rows:
                    if other != sid:
                        related[other] += 1 / len(rows)
        links = [i for i in (sid - 1, sid + 1) if 0 <= i < len(segments)]
        def affinity(other):
            counterpart = segments[other]
            visual = _similarity(segment["state"], counterpart["state"])
            dynamic = _similarity(segment["dynamic_anchor"], counterpart["dynamic_anchor"])
            weights = segment["gates"]
            return (0.5 + weights["audio"]) * related[other] + weights["visual"] * visual + weights["dynamic"] * dynamic
        for other in sorted((key for key, _ in related.most_common(24)), key=affinity, reverse=True):
            if other not in links:
                links.append(other)
            if len(links) >= 6:
                break
        segment["links"] = links
    return segments


def knowledge_anchors(segments: list[dict]) -> list[dict]:
    """Group locally connected concept episodes into bounded reusable anchors."""
    assigned = set()
    anchors = []
    for segment in segments:
        sid = segment["id"]
        if sid in assigned:
            continue
        group = [sid]
        assigned.add(sid)
        frontier = list(segment["links"])
        base = set(segment["terms"])
        while frontier and len(group) < 8:
            other = frontier.pop(0)
            if other in assigned:
                continue
            neighbor = segments[other]
            if overlap(base, set(neighbor["terms"])) < 0.12:
                continue
            group.append(other)
            assigned.add(other)
            frontier.extend(neighbor["links"])
        rows = [segments[index] for index in group]
        keywords = Counter(token for row in rows for token in row["terms"])
        anchors.append({"id": len(anchors), "segment_ids": group, "terms": [token for token, _ in keywords.most_common(100)],
                        "visual_anchor": _mean_vectors([row["visual_anchor"] for row in rows]),
                        "dynamic_anchor": _mean_vectors([row["dynamic_anchor"] for row in rows])})
    return anchors


def sustained_activity(candidates, index):
    return candidates[index].get("instant_local", 0) >= 0.15 and any(
        candidates[neighbor].get("instant_local", 0) >= 0.12
        for neighbor in (index - 1, index + 1) if 0 <= neighbor < len(candidates)
    )


def plan_sampling(candidates, features, budget, duration, step, *, learned=False):
    # Reserve dense refinement for sustained visual activity. A one-frame
    # slide transition requires its stable state, not duplicate adjacent frames.
    dynamic_candidates = [index for index in range(len(candidates)) if sustained_activity(candidates, index)]
    reserve = min(budget // 5, 10, len(dynamic_candidates)) if budget >= 10 else 0
    selected = choose_frames(candidates, features, budget - reserve, duration, learned=learned)
    targets = {candidates[index]["t"]: candidates[index] for index in selected}
    score_key = "learned_score" if learned else "score"
    for index in sorted(selected, key=lambda i: -candidates[i][score_key]):
        if len(targets) >= budget:
            break
        if not sustained_activity(candidates, index):
            continue
        t = candidates[index]["t"]
        for offset in (-step // 2, step // 2):
            point = min(duration - 1, max(0, t + offset))
            if point not in targets and len(targets) < budget:
                targets[point] = candidates[index]
    for index in choose_frames(candidates, features, budget, duration, learned=learned):
        if len(targets) >= budget:
            break
        targets.setdefault(candidates[index]["t"], candidates[index])
    return targets


def build_index(path: Path, directory: Path, progress=lambda phase, details: None) -> dict:
    started = time.perf_counter()
    info = probe(path)
    duration = info["duration_ms"]
    directory.mkdir(parents=True, exist_ok=True)
    progress("scan_audio", {"duration_ms": duration})
    with ThreadPoolExecutor(max_workers=2) as pool:
        scan = pool.submit(scan_video, path, duration)
        audio = pool.submit(audio_track, path, info)
        candidates, features, step = scan.result()
        cues, audio_mode, warnings = audio.result()
    cues = [dict(row, start=max(0, row["start"]), end=min(duration, row["end"])) for row in cues if row["start"] < duration and row["end"] > 0]
    score_candidates(candidates, cues, step)
    budget = min(240, int(os.environ.get("VIDEO_FRAME_BUDGET", "100")), max(8, math.ceil(duration / 20_000) + 12))
    budget = max(1, min(budget, len(candidates)))
    learned = False
    try:
        learned = apply_learned_scores(candidates, features)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        warnings.append(f"知识增益预测降级为规则评分：{exc}")
    targets = plan_sampling(candidates, features, budget, duration, step, learned=learned)
    progress("adaptive_frames", {"candidates": len(candidates), "selected": len(targets), "audio_mode": audio_mode})
    frames = []
    images = []
    points = sorted(targets)
    actual_seen = set()
    for ident, (name, actual) in enumerate(extract_selected(path, points, directory, duration)):
        target = max((point for point in points if point <= actual + 1), default=points[0])
        signal = targets[target]
        if actual in actual_seen or actual >= duration:
            continue
        actual_seen.add(actual)
        with Image.open(directory / name) as opened:
            image = opened.convert("RGB")
        lines = _recognize(image)
        signal_index = min(range(len(candidates)), key=lambda i: abs(candidates[i]["t"] - target))
        motion = max((candidates[i].get("instant_local", 0) for i in range(max(0, signal_index - 1), min(len(candidates), signal_index + 2)) if sustained_activity(candidates, i)), default=0.0)
        frames.append({"id": ident, "requested_t": target, "t": actual, "file": name,
                       "lines": lines, "score": signal.get("learned_score", signal["score"]) if learned else signal["score"], "rule_score": signal["score"], "gain_probability": signal.get("gain_probability"), "local": signal["local"],
                       "motion": motion, "width": image.width, "height": image.height, "visual_embedding": [], "dynamic_embedding": []})
        images.append(image)
    if not frames:
        raise RuntimeError("高分辨率采样无法生成任何可用画面")
    visual_mode = "layout_ocr"
    dynamic_mode = "change_features"
    progress("multimodal_encoding", {"frames": len(frames), "cues": len(cues)})
    from . import visual_understanding
    progress("structured_vision", {"frames": len(frames)})
    geometry_engine = "unavailable"
    specialist_stats = {}
    formula_frames = min(len(frames), max(0, int(os.environ.get('VIDEO_FORMULA_FRAME_BUDGET', '48'))))
    chosen_formula = set(np.linspace(0, len(frames)-1, formula_frames).round().astype(int)) if formula_frames else set()
    chart_budget = max(0, int(os.environ.get('VIDEO_CHART_REGION_BUDGET', '6')))
    for i, (row, image) in enumerate(zip(frames, images)):
        try:
            row["structured"], geometry_engine = visual_understanding.analyze_frame(image, row["lines"], formula_limit=4 if i in chosen_formula else 0,
                chart_limit=1 if specialist_stats.get('chart_attempts', 0) < chart_budget else 0, specialist_stats=specialist_stats)
        except Exception as exc:
            row["structured"] = []
            warnings.append(f"画面结构解析失败（{row['t']}ms）：{type(exc).__name__}")
    if geometry_engine == "unavailable":
        warnings.append("未安装 OpenCV，图表和示意图几何解析不可用")
    structured_counts = Counter(item["kind"] for row in frames for item in row.get("structured", []))
    derivation_links = visual_understanding.connect_derivations(frames)
    try:
        # Exact thumbnail duplicates share a CLIP computation. All frames still
        # have their own real timestamps, full-resolution OCR, and evidence IDs.
        import hashlib
        uniques = []
        image_indices = []
        seen = {}
        for image in images:
            digest = hashlib.sha256(image.resize((128, 72), Image.Resampling.BOX).tobytes()).hexdigest()
            if digest not in seen:
                seen[digest] = len(uniques)
                uniques.append(image)
            image_indices.append(seen[digest])
        embeddings = video_models.encode_visual(uniques)
        if embeddings is not None:
            for row, image_index in zip(frames, image_indices):
                row["visual_embedding"] = embeddings[image_index].tolist()
            visual_mode = "clip"
        else:
            for row, image in zip(frames, images):
                row["visual_embedding"] = video_models.unit(_small_feature(np.asarray(image))).tolist()
    except Exception as exc:
        warnings.append(f"CLIP 降级：{type(exc).__name__}: {exc}")
        for row, image in zip(frames, images):
            row["visual_embedding"] = video_models.unit(_small_feature(np.asarray(image))).tolist()
    if video_models.configured_path("VIDEO_VIDEOMAE_MODEL"):
        # Only the few most dynamic, well-separated events receive a learned
        # 16-frame clip. A single contiguous decode per event bounds cost.
        dynamic_budget = max(0, min(12, int(os.environ.get("VIDEO_DYNAMIC_BUDGET", "3"))))
        chosen = []
        for row in sorted(frames, key=lambda value: -value["motion"]):
            if len(chosen) >= dynamic_budget or row["motion"] < 0.15:
                break
            if all(abs(row["t"] - item["t"]) >= 4000 for item in chosen):
                chosen.append(row)
        for row in chosen:
            try:
                start = max(0, row["t"] - 1000)
                result = _run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start / 1000), "-i", str(path), "-t", "2", "-an", "-vf", "fps=8,scale=224:224", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"], 30)
                decoded = np.frombuffer(result.stdout, dtype=np.uint8).reshape(-1, 224, 224, 3)
                vector = video_models.encode_dynamic([Image.fromarray(item) for item in decoded])
                if vector is not None:
                    row["dynamic_embedding"] = vector.tolist()
                    dynamic_mode = "videomae"
            except Exception as exc:
                warnings.append(f"VideoMAE 降级：{type(exc).__name__}: {exc}")
    # Use lightweight motion descriptors for segments without expensive clips;
    # keep them separate from VideoMAE embedding space.
    if dynamic_mode != "videomae":
        for row in frames:
            nearest = min(range(len(candidates)), key=lambda index: abs(candidates[index]["t"] - row["t"]))
            if nearest:
                delta = features[nearest] - features[nearest - 1]
                if np.linalg.norm(delta) > 1e-6:
                    row["dynamic_embedding"] = video_models.unit(delta).tolist()
    frames.sort(key=lambda row: row["t"])
    progress("alignment", {"frames": len(frames)})
    segments = build_anchors(frames, cues, duration, candidates)
    anchors = knowledge_anchors(segments)
    keywords = Counter(token for segment in segments for token in segment["terms"])
    return {"version": VERSION, "duration_ms": duration, "frames": frames, "cues": cues, "segments": segments, "knowledge_anchors": anchors,
            "course_anchor": {"terms": [token for token, _ in keywords.most_common(80)], "visual": _mean_vectors([row["visual_anchor"] for row in segments])},
            "metrics": {"coarse_frames": len(candidates), "selected_frames": len(frames), "sampling_step_ms": step,
                        "budget": budget, "gain_mode": "learned_mlp" if learned else "rules", "semantic_pilot_frames": sum("semantic" in row for row in candidates), "dynamic_clips": sum(bool(row["dynamic_embedding"]) for row in frames) if dynamic_mode == "videomae" else 0,
                        "segments": len(segments), "knowledge_anchors": len(anchors), "ocr_regions": sum(len(row["lines"]) for row in frames), "cues": len(cues),
                        "visual_structure_version": 2, "formula_regions": structured_counts["formula"], "chart_regions": structured_counts["bar_chart"] + structured_counts["line_chart"] + structured_counts['chart_table'], "diagram_regions": structured_counts["diagram"], "geometry_engine": geometry_engine,
                        "specialist_formula_regions": specialist_stats.get('formula_regions', 0), "specialist_chart_regions": specialist_stats.get('chart_regions', 0), "specialist_metrics": specialist_stats,
                        "structured_pilot_frames": sum(row.get("structured_gain", 0) > 0 for row in candidates),
                        "derivation_links": derivation_links,
                        "visual_mode": visual_mode, "dynamic_mode": dynamic_mode, "audio_mode": audio_mode, "ocr_engine": ocr.selected_engine() or "unavailable", "elapsed_ms": round((time.perf_counter() - started) * 1000)},
            "warnings": warnings[:30], "degraded": not any(row["lines"] for row in frames) or audio_mode == "unavailable"}
