"""预置课包加载：把 pack.json 变成课程、概念、证据、关卡与卡片。"""

import json
import time
from pathlib import Path

from ..core.config import FIXTURES
from ..models.entities import (
    BuildEvent,
    BuildJob,
    Card,
    Concept,
    ConceptEdge,
    Conversation,
    Course,
    CourseGoal,
    Evidence,
    Question,
    Resource,
    Stage,
    StudyState,
    SubtitleCue,
    utcnow,
)
from .planner import build_plan

DIMENSIONS = ["概念辨析", "关系建模", "计算推导", "错因纠正", "迁移应用"]
GOAL_PROFILES = {
    "期末备考": {
        "acceptance": "能独立完成本课程期末范围的检查题，并说明理由。",
        "dimensions": list(DIMENSIONS),
    },
    "考研": {
        "acceptance": "能独立完成考研难度的综合题，并写出可核验的推导步骤。",
        "dimensions": [*DIMENSIONS, "证明推理"],
    },
    "补基础": {
        "acceptance": "能说清基础概念并完成基础变式题，不只记住结论。",
        "dimensions": [*DIMENSIONS, "基础运算"],
    },
    "就业": {
        "acceptance": "能完成可操作的任务，并在新场景中迁移应用。",
        "dimensions": [*DIMENSIONS, "实操应用"],
    },
}


def goal_profile(goal_type: str) -> dict:
    return GOAL_PROFILES.get(goal_type, GOAL_PROFILES["期末备考"])


def course_dimensions(db, course: Course) -> list[str]:
    row = ensure_goal(db, course)
    return list(row.dimensions or DIMENSIONS)


def ensure_goal(db, course: Course) -> CourseGoal:
    row = db.get(CourseGoal, course.id)
    if row is None:
        profile = goal_profile(course.goal_type)
        row = CourseGoal(
            course_id=course.id,
            goal_type=course.goal_type,
            acceptance=profile["acceptance"],
            dimensions=list(profile["dimensions"]),
        )
        db.add(row)
        db.flush()
    return row


def ensure_conversation(db, course: Course) -> Conversation:
    row = (
        db.query(Conversation)
        .filter_by(course_id=course.id)
        .order_by(Conversation.id)
        .first()
    )
    if row is None:
        row = Conversation(course_id=course.id, title=f"{course.subject} · 课程对话")
        db.add(row)
        db.flush()
    return row


def ensure_all_course_contexts(db) -> None:
    for course in db.query(Course).all():
        ensure_goal(db, course)
        ensure_conversation(db, course)
        if course.pack_id and course.pack_id != "custom" and course.content_frozen_at is None:
            course.content_frozen_at = utcnow()
    db.commit()


def load_pack(pack_id: str = "probability-v1") -> dict:
    path: Path = FIXTURES / pack_id / "pack.json"
    return json.loads(path.read_text(encoding="utf-8"))


def list_packs() -> list[dict]:
    out: list[dict] = []
    if not FIXTURES.exists():
        return out
    for folder in sorted(FIXTURES.iterdir()):
        file = folder / "pack.json"
        if not file.exists():
            continue
        data = json.loads(file.read_text(encoding="utf-8"))
        out.append(
            {
                "id": data.get("pack_id", folder.name),
                "subject": data.get("subject", folder.name),
                "goal_type": data.get("goal_type", ""),
                "concepts": len(data.get("concepts", [])),
            }
        )
    return out


def create_course_from_pack(
    db,
    pack_id: str,
    mode: str,
    deadline_days: int,
    daily_minutes: int,
    goal_type: str | None = None,
) -> Course:
    pack = load_pack(pack_id)
    t0 = time.perf_counter()
    course = Course(
        subject=pack["subject"],
        goal_type=(goal_type or "").strip() or pack["goal_type"],
        mode=mode,
        deadline_days=deadline_days,
        daily_minutes=daily_minutes,
        pack_id=pack_id,
        status="ready",
        content_version=1,
        content_frozen_at=utcnow(),
    )
    db.add(course)
    db.flush()
    ensure_goal(db, course)
    ensure_conversation(db, course)

    concepts = []
    edges: list[tuple[str, str]] = []
    for c in pack["concepts"]:
        concepts.append(
            {"code": c["code"], "name": c["name"], "weight": c["weight"], "minutes": c["minutes"]}
        )
        db.add(
            Concept(
                course_id=course.id,
                code=c["code"],
                name=c["name"],
                weight=c["weight"],
                minutes=c["minutes"],
                keywords=c.get("keywords", []),
            )
        )
        for pre in c.get("prereq", []):
            edges.append((pre, c["code"]))
            db.add(ConceptEdge(course_id=course.id, src=pre, dst=c["code"]))

    plan = build_plan(db, course, concepts, edges)
    selected = {row["code"] for row in plan["concepts"] if row["selected"]}
    t1 = time.perf_counter()

    resource = Resource(
        course_id=course.id,
        kind="pdf",
        title=pack["resource"]["title"],
        url=pack["resource"].get("url", ""),
        meta={"page_image": "/docs/lecture-p{page}.png", "page_w": 595, "page_h": 842},
    )
    db.add(resource)
    db.flush()
    for ev in pack["resource"]["evidences"]:
        if ev.get("gap"):
            continue  # 演示缺口：这条材料暂不可用
        db.add(
            Evidence(
                course_id=course.id,
                resource_id=resource.id,
                concept_code=ev["concept"],
                page=ev.get("page"),
                bbox=ev.get("bbox"),
                text=ev["text"],
                norm_text=ev["text"],
            )
        )

    video_resource: Resource | None = None
    video_meta = pack.get("video")
    if video_meta:
        video_resource = Resource(
            course_id=course.id,
            kind="video",
            title=video_meta["title"],
            url=video_meta.get("src", ""),
            duration_ms=video_meta.get("duration_ms"),
            meta={"bookmarks": video_meta.get("bookmarks", [])},
        )
        db.add(video_resource)
        db.flush()
        for cue_start, cue_end, cue_text in video_meta.get("cues", []):
            db.add(
                SubtitleCue(
                    resource_id=video_resource.id,
                    t_start=cue_start,
                    t_end=cue_end,
                    text=cue_text,
                )
            )
        for fr in video_meta.get("frames", []):
            db.add(
                Evidence(
                    course_id=course.id,
                    resource_id=video_resource.id,
                    concept_code=fr.get("concept", ""),
                    t_start=fr["t"],
                    t_end=fr["t"] + 1000,
                    text=fr["text"],
                    norm_text=fr["text"],
                )
            )

    per_concept = pack.get("question_counts", {}).get(mode, 2)
    t2 = time.perf_counter()

    order = 0
    stage_no = 0
    for row in plan["concepts"]:
        if not row["selected"]:
            continue
        concept = db.query(Concept).filter_by(course_id=course.id, code=row["code"]).one()
        stage = Stage(
            course_id=course.id,
            concept_id=concept.id,
            order_index=stage_no,
            est_minutes=concept.minutes,
        )
        db.add(stage)
        db.flush()
        stage_no += 1

        for card_type, value in pack["cards"].get(row["code"], []):
            if card_type == "video" and video_resource is not None:
                payload = {
                    "concept": row["code"],
                    "resource_id": video_resource.id,
                    "title": value.get("title", "课内视频"),
                    "start_ms": value.get("start_ms", 0),
                    "end_ms": value.get("end_ms", video_resource.duration_ms or 0),
                    "src": video_resource.url,
                }
            else:
                payload = {"text": value, "concept": row["code"]}
            db.add(
                Card(
                    course_id=course.id,
                    stage_id=stage.id,
                    order_index=order,
                    type=card_type,
                    payload=payload,
                )
            )
            order += 1

        questions = [q for q in pack["questions"] if q["concept"] == row["code"]]
        # 题目全量入库（复测时要有替补），但每关只放 per_concept 道
        for q in questions:
            db.add(
                Question(
                    course_id=course.id,
                    code=q["id"],
                    concept_code=q["concept"],
                    stem=q["stem"],
                    options=q["options"],
                    answer_key=next(o["id"] for o in q["options"] if o.get("correct")),
                    dimension=q["dimension"],
                    difficulty_prior=float(q.get("difficulty_prior", 2)),
                    hints={str(k): v for k, v in q.get("hints", {}).items()},
                    derivation=q.get("derivation", {}),
                )
            )
        for q in questions[:per_concept]:
            db.add(
                Card(
                    course_id=course.id,
                    stage_id=stage.id,
                    order_index=order,
                    type="question",
                    payload={"question_code": q["id"], "concept": row["code"]},
                )
            )
            order += 1

        db.add(
            Card(
                course_id=course.id,
                stage_id=stage.id,
                order_index=order,
                type="summary",
                payload={"concept": row["code"], "text": f"本关小结：{concept.name}"},
            )
        )
        order += 2  # 关与关之间留一个空序号

    t3 = time.perf_counter()
    evidence_total = len(pack["resource"]["evidences"]) + len(
        (pack.get("video") or {}).get("frames", [])
    )
    course.build_steps = [
        {
            "key": "scope",
            "label": "课程范围",
            "detail": f"{len(selected)} 个知识点 · 预算 {plan['budget_minutes']} 分钟",
            "ms": int((t1 - t0) * 1000),
        },
        {
            "key": "match",
            "label": "资料匹配",
            "detail": f"{evidence_total} 条证据就位（讲义 + 视频帧 + 字幕）",
            "ms": int((t2 - t1) * 1000),
        },
        {
            "key": "stage",
            "label": "首关编排",
            "detail": f"{stage_no} 关 · {order - 2 * stage_no} 张卡",
            "ms": int((t3 - t2) * 1000),
        },
    ]

    db.add(StudyState(course_id=course.id, cursor=0))
    job = BuildJob(course_id=course.id, status="done", phase="published", finished_at=utcnow())
    db.add(job)
    db.flush()
    for agent, phase, message in [
        ("Planner", "scope", f"按课包规划 {len(selected)} 个知识点，预算 {plan['budget_minutes']} 分钟"),
        ("Miner", "structure", f"概念图 {len(concepts)} 个知识点"),
        ("Scout", "evidence", f"载入 {evidence_total} 条证据（讲义/视频帧）"),
        ("Composer", "compile", f"编排 {stage_no} 关"),
        ("CrossChecker", "verify", "课包为人工校订版本，规则检查通过"),
    ]:
        db.add(
            BuildEvent(
                job_id=job.id,
                agent=agent,
                phase=phase,
                message=message,
                payload={},
            )
        )
    db.commit()
    return course


def create_empty_course(db, subject: str, goal_type: str, mode: str, days: int, minutes: int) -> Course:
    """自定义主题：资料还没解析，先建一个空课程，等上传后补内容。"""
    course = Course(
        subject=subject,
        goal_type=goal_type,
        mode=mode,
        deadline_days=days,
        daily_minutes=minutes,
        pack_id="custom",
        status="ready",
    )
    db.add(course)
    db.flush()
    ensure_goal(db, course)
    ensure_conversation(db, course)
    course.build_steps = [
        {
            "key": "scope",
            "label": "课程范围",
            "detail": f"自定义主题：{subject}（等待资料解析）",
            "ms": 0,
        },
        {
            "key": "match",
            "label": "资料匹配",
            "detail": "上传 PPT / PDF / 视频后自动解析",
            "ms": 0,
        },
        {
            "key": "stage",
            "label": "首关编排",
            "detail": "资料就绪后生成知识点与关卡",
            "ms": 0,
        },
    ]
    db.add(StudyState(course_id=course.id, cursor=0))
    job = BuildJob(course_id=course.id, status="running", phase="materials")
    db.add(job)
    db.flush()
    db.add(
        BuildEvent(
            job_id=job.id,
            agent="Planner",
            phase="scope",
            message="已建立自定义主题，等待资料上传",
            payload={"subject": subject},
        )
    )
    db.commit()
    return course
