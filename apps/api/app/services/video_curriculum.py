"""Compile indexed lecture evidence into the existing course/card/Agent pipeline."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import func

from ..models.entities import BuildEvent, BuildJob, Card, Concept, Course, Evidence, Question, Resource, Stage, StudyState, utcnow
from . import cards, generation, llm, material, video_index


def _sections(index: dict) -> list[dict]:
    frames = {frame["id"]: frame for frame in index["frames"]}
    anchor_by_segment = {ident: anchor["id"] for anchor in index.get("knowledge_anchors", []) for ident in anchor["segment_ids"]}
    line_frequency = Counter()
    for frame in frames.values():
        line_frequency.update({material.normalize_title(line["text"]) for line in frame["lines"] if 3 <= len(line["text"]) <= 80})
    repeated = {text for text, count in line_frequency.items() if count >= max(3, len(frames) * 0.6)}
    groups = []
    for segment in index["segments"]:
        start, end = segment["start"], segment["end"]
        lines = [line for ident in segment["frame_ids"] for line in frames[ident]["lines"]]
        structured = [item for ident in segment["frame_ids"] for item in frames[ident].get("structured", [])]
        cues = [cue for cue in index["cues"] if start <= (cue["start"] + cue["end"]) / 2 < end]
        rows = [row for row in lines + cues + structured if row.get("evidence_id") and not generation.is_admin_content_text(row["text"]) and not generation.is_low_information_text(row["text"])]
        if not rows:
            continue
        # Repeated slide headers remain retrievable in the video index, but do
        # not become the first question/evidence when the slide has unique content.
        specific = [row for row in rows if row in cues or material.normalize_title(row["text"]) not in repeated]
        rows = specific or rows
        titles = sorted((line for line in lines if line in rows and 3 <= len(line["text"]) <= 40), key=lambda line: (line_frequency[material.normalize_title(line["text"])] >= max(3, len(frames) / 2), line.get("bbox", [0, 1])[1]))
        # Axis ticks and node labels are not lesson headings. Use the detected
        # visual type and actual labels when there is no meaningful top title.
        visual = next((row for row in structured if row in rows and row["kind"] != "formula"), None)
        heading = next((row for row in titles if row.get("bbox", [0, 1])[1] < 0.18), None)
        if visual and not heading:
            data = visual["data"]
            if visual["kind"] == "diagram":
                title = "示意图连接关系：" + "、".join(node["label"] for node in data["nodes"][:5])
            elif visual["kind"] == "bar_chart":
                title = "柱状图数值比较：" + "、".join(value["label"] for value in data["values"][:5] if value.get("label"))
            elif visual["kind"] == 'line_chart':
                title = "折线图趋势分析：" + "、".join(value["label"] for value in data["series"][0]["values"][:5] if value.get("label"))
            else:
                title = "图表数据解析：" + "、".join(value["label"] for value in data["series"][0]["values"][:5] if value.get("label"))
            title = material.normalize_title(title)
        else:
            title = material.normalize_title(titles[0]["text"] if titles else rows[0]["text"].split("。")[0][:30])
        if not title or generation.is_admin_concept_name(title) or generation.is_low_information_text(title):
            title = material.normalize_title(next((row["text"][:30] for row in rows if not generation.is_admin_concept_name(row["text"])), ""))
        if not title:
            continue
        anchor = anchor_by_segment.get(segment["id"])
        section = {"name": title, "start": start, "end": end, "ranges": [[start, end]], "anchor_ids": [] if anchor is None else [anchor], "ids": list(dict.fromkeys(row["evidence_id"] for row in rows)), "text": "\n".join(dict.fromkeys(row["text"] for row in rows))[:1600]}
        related = bool(groups and anchor in groups[-1]["anchor_ids"] and video_index.overlap(video_index.terms(title), video_index.terms(groups[-1]["name"])) >= 0.55)
        if groups and (groups[-1]["name"] == title or related or len(groups) >= 12):
            previous = groups[-1]
            previous["end"] = end
            previous["ranges"].extend(section["ranges"])
            previous["anchor_ids"] = sorted(set(previous["anchor_ids"] + section["anchor_ids"]))
            previous["ids"] = list(dict.fromkeys(previous["ids"] + section["ids"]))
            previous["text"] = (previous["text"] + "\n" + section["text"])[:1600]
        else:
            groups.append(section)
    return groups


def _existing_match(section, concepts):
    title = material.normalize_title(section["name"])
    for concept in concepts:
        if material.normalize_title(concept.name) == title:
            return concept.code
    return None


def _payload(row):
    return {"evidence_id": row.id, "text": row.text, "page": row.page, "bbox": row.bbox, "locator": row.locator or {}}


def _attach_video(db, course, stage, concept, resource, section, evidence):
    existing = db.query(Card).filter_by(course_id=course.id, stage_id=stage.id, type="video").all()
    if any((card.payload or {}).get("resource_id") == resource.id for card in existing):
        return
    summary = db.query(Card).filter_by(course_id=course.id, stage_id=stage.id, type="summary").first()
    if summary is None:
        return
    insert_at = summary.order_index
    db.query(Card).filter(Card.course_id == course.id, Card.order_index >= insert_at).update({Card.order_index: Card.order_index + 1}, synchronize_session=False)
    db.expire_all()
    # A short review clip begins at the actual indexed episode; full media and
    # all other timestamps remain accessible through the resource/evidence page.
    ranges = section.get("ranges") or [[section["start"], section["end"]]]
    clip_start, clip_end = ranges[0]
    for start, end in ranges[1:]:
        if start != clip_end:
            break
        clip_end = end
    db.add(Card(course_id=course.id, stage_id=stage.id, order_index=insert_at, type="video", payload={
        "concept": concept.code, "resource_id": resource.id, "title": f"视频讲解：{concept.name}",
        "src": f"/api/courses/{course.id}/videos/{resource.id}/media", "start_ms": clip_start,
        "end_ms": min(clip_end, clip_start + 180_000), "authored_by": "rules",
        "citations": [{**_payload(row), "quote": row.text[:150]} for row in evidence[:3]],
    }))


def compile_index(db, resource: Resource, index: dict, build_job_id: int | None = None) -> dict:
    """Publish only evidence-supported concepts. Existing course progress is never replayed."""
    course = db.get(Course, resource.course_id)
    if not course or course.pack_id != "custom":
        return {"status": "evidence_only", "stages": 0, "questions": 0}
    meta = dict(resource.meta or {})
    previous = meta.get("video_curriculum") or {}
    if previous.get("status") == "ready":
        # Re-indexing can add new OCR/ASR evidence, but the already published
        # course retains its original concepts, references and student history.
        for section in previous.get("sections", []):
            for start, end in section.get("ranges", [[section["start"], section["end"]]]):
                db.query(Evidence).filter(Evidence.resource_id == resource.id, Evidence.t_start >= start, Evidence.t_start < end, Evidence.concept_code == "").update({Evidence.concept_code: section["code"]}, synchronize_session=False)
        db.commit()
        return previous
    sections = previous.get("sections") or _sections(index)
    if not sections:
        return {"status": "insufficient_evidence", "stages": 0, "questions": 0, "message": "没有足够的字幕或画面文字可生成可信课程"}
    existing = db.query(Concept).filter_by(course_id=course.id).all()
    if not previous.get("sections"):
        names = {}
        for i, section in enumerate(sections):
            name = material.normalize_title(section["name"])
            section["code"] = _existing_match(section, existing) or names.setdefault(name, f"v{resource.id}_{i + 1}")
        # Merge repeated concepts into one lesson, retaining every source ID and interval.
        grouped = {}
        for section in sections:
            code = section["code"]
            if code in grouped:
                row = grouped[code]
                row["ids"] = list(dict.fromkeys(row["ids"] + section["ids"]))
                row["end"] = section["end"]
                row["ranges"].extend(section["ranges"])
                row["anchor_ids"] = sorted(set(row["anchor_ids"] + section["anchor_ids"]))
                row["text"] = (row["text"] + "\n" + section["text"])[:1600]
            else:
                grouped[code] = section
        sections = list(grouped.values())
    job = db.get(BuildJob, build_job_id) if build_job_id else None
    standalone = job is None
    if standalone:
        job = BuildJob(course_id=course.id, status="running", phase="video_curriculum")
        db.add(job)
        db.flush()
    job_id = job.id
    resource_id = resource.id
    course_id = course.id

    def event(phase, message, payload=None):
        job.phase = phase
        db.add(BuildEvent(job_id=job_id, agent="VideoCurriculum", phase=phase, message=message, payload=payload or {}))
        db.commit()

    completed = set(previous.get("completed", []))
    meta["video_curriculum"] = {"status": "building", "sections": sections, "completed": sorted(completed)}
    resource.meta = meta
    event("video_curriculum", f"视频已识别 {len(sections)} 个有证据的教学片段")
    # Build new structures before authoring so rule questions can use other topic names.
    current = {row.code: row for row in db.query(Concept).filter_by(course_id=course_id).all()}
    missing = [section for section in sections if section["code"] not in current]
    if missing:
        stage_start = (db.query(func.max(Stage.order_index)).filter_by(course_id=course_id).scalar() or 0) + (1 if current else 0)
        card_high = db.query(func.max(Card.order_index)).filter_by(course_id=course_id).scalar()
        state = db.get(StudyState, course_id)
        card_start = max(0 if card_high is None else card_high + 1, state.cursor if state else 0)
        blocks = [{"page": i + 1, "text": row["text"]} for i, row in enumerate(missing)]
        specs = [{"code": row["code"], "name": row["name"], "slides": [i + 1]} for i, row in enumerate(missing)]
        material.create_structure(db, course, blocks, specs, existing_name_to_code={row.name: row.code for row in current.values()}, stage_order_start=stage_start, card_order_start=card_start)
        db.flush()
    # Persist actual segment-to-concept evidence association before any Agent runs.
    for section in sections:
        db.query(Evidence).filter(Evidence.resource_id == resource_id, Evidence.id.in_(section["ids"])).update({Evidence.concept_code: section["code"]}, synchronize_session=False)
    planned_codes = [row["code"] for row in sections if row["code"].startswith(f"v{resource_id}_") and row["code"] not in completed]
    planned_stages = [row.id for row in db.query(Stage).join(Concept, Stage.concept_id == Concept.id).filter(Stage.course_id == course_id, Concept.code.in_(planned_codes)).all()]
    event("video_stage_plan", "已建立视频关卡草稿，等待逐关发布", {"stage_ids": planned_stages})
    source_artifact = None
    if llm.enabled() and course.learning_mode == "assist":
        from .agents.runtime import AgentRuntime
        from .agents.workers import SourceAnalyst
        source_artifact = AgentRuntime(db, job, course_id, max_workers=2).run(
            f"video-{resource_id}-source-analysis", SourceAnalyst(), {"source": {"title": resource.title, "url": resource.url, "sections": [{"name": row["name"], "body": row["text"]} for row in sections]}}, scope=f"resource:{resource_id}")
    for section in sections:
        code = section["code"]
        concept = db.query(Concept).filter_by(course_id=course_id, code=code).first()
        stage = db.query(Stage).filter_by(course_id=course_id, concept_id=concept.id).first() if concept else None
        if not stage or code in completed:
            continue
        # A concept originally published from a different source keeps its
        # current cards (including any already answered questions).
        if code.startswith(f"v{resource_id}_"):
            evidence = db.query(Evidence).filter_by(course_id=course_id, concept_code=code).order_by(Evidence.t_start, Evidence.id).all()
            if evidence:
                evidence.sort(key=lambda row: not bool((row.locator or {}).get("structured")))
                lecture = db.query(Card).filter_by(stage_id=stage.id, course_id=course_id, type="lecture").first()
                if lecture and not (lecture.payload or {}).get("citations"):
                    lecture.payload = {**lecture.payload, "citations": [{**_payload(row), "quote": row.text[:150]} for row in evidence[:4]]}
                _attach_video(db, course, stage, concept, resource, section, evidence)
                db.commit()
                event("video_curriculum", f"正在生成《{concept.name}》的教学内容", {"stage_id": stage.id})
                payload = [_payload(row) for row in evidence]
                # Reserve a place for computed/estimated visual evidence in
                # the bounded Agent context, while keeping raw source nearby.
                payload.sort(key=lambda row: not bool(row["locator"].get("structured")))
                count = 1 if course.mode == "fast" else 2
                has_questions = db.query(Question).filter_by(course_id=course_id, concept_code=code).first() is not None
                if source_artifact and not has_questions:
                    from .agents.concept_team import run_concept_team
                    run_concept_team(db, job, course, stage, concept, payload, count,
                                     root_dependencies=[source_artifact.task.task_key], root_artifacts=[source_artifact.artifact.artifact_key])
                    db.flush()
                if not db.query(Question).filter_by(course_id=course_id, concept_code=code).first():
                    from .visual_understanding import practice_questions
                    questions = practice_questions(payload, count)
                    if questions:
                        raw = [row for row in payload if not row["locator"].get("derived")]
                        others = [row.name for row in db.query(Concept).filter(Concept.course_id == course_id, Concept.code != code).all()]
                        questions.extend(generation.generate_rule_questions(concept.name, raw, count - len(questions), other_concepts=others, keywords=list(concept.keywords or [])))
                        generation.add_questions_to_stage(db, course, stage, concept, questions)
                        db.flush()
                generation.author_stage(db, course, stage, concept, [row for row in payload if not row["locator"].get("derived")], count, allow_content=False)
                cards.refresh_stage_estimate(db, stage, concept)
        completed.add(code)
        resource = db.get(Resource, resource_id)
        resource.meta = {**(resource.meta or {}), "video_curriculum": {"status": "building", "sections": sections, "completed": sorted(completed)}}
        event("material_stage_ready", f"《{concept.name}》已纳入学习路径", {"stage_id": stage.id})
    stages = db.query(Stage).filter_by(course_id=course_id).count()
    questions = db.query(Question).filter(Question.course_id == course_id, Question.concept_code.in_([row["code"] for row in sections])).count()
    result = {"status": "ready", "stages": len(completed), "questions": questions, "sections": sections, "completed": sorted(completed)}
    resource = db.get(Resource, resource_id)
    resource.meta = {**(resource.meta or {}), "video_curriculum": result}
    if standalone:
        job.status, job.phase, job.finished_at = "done", "published", utcnow()
        course.status = "ready"
        course.build_steps = [{"key": "scope", "label": "课程范围", "detail": f"视频提取 {len(sections)} 个教学主题", "ms": 0}, {"key": "match", "label": "资料匹配", "detail": "视频时间戳证据已入库", "ms": 0}, {"key": "stage", "label": "关卡编排", "detail": f"课程共有 {stages} 个关卡", "ms": 0}]
    db.commit()
    return result
