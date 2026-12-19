from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from sqlalchemy import func, or_
from ..core.db import get_db
from ..core.config import FIXTURES
from ..models.entities import (
    Attempt,
    BuildEvent,
    BuildJob,
    Card,
    Concept,
    ConceptEdge,
    Course,
    Evidence,
    Question,
    Resource,
    SourceDiff,
    StudyState,
)
from ..schemas import (
    BuildOut,
    BuildStep,
    AgentGraphOut,
    AgentTaskOut,
    ConceptOut,
    ConceptPlan,
    ConceptsOut,
    CourseCreate,
    CourseOut,
    CurrentOut,
    DeleteCourseOut,
    EvidenceOut,
    GoalOut,
    EvidencesOut,
    LearningModeIn,
    MasteryOut,
    NextStageOut,
    PlanOut,
    ProvenanceOut,
    ReportOut,
    ReviewsOut,
    StageItem,
    StageSummaryOut,
    StagesOut,
    TodayOut,
    TraceEvent,
    TracesOut,
    DiffOut,
    DiffsOut,
    SearchBuildOut,
)
from ..services.cards import card_to_dict
from ..services.catalog import (
    create_course_from_pack,
    create_empty_course,
    course_dimensions,
    ensure_goal,
    list_packs,
)
from ..services.generation import (
    is_admin_concept_name,
    is_admin_content_text,
    is_blocked_question,
    is_generic_goal_text,
    is_low_information_text,
)
from ..services.planner import build_plan
from ..services.progress import payload as today_payload, plan_for_today, today_row
from ..services import search as search_service
from ..services.agents.build_pipeline import build_from_search as multiagent_build
from ..services import course_admin, jobs, knowledge_tracing, scheduler, video_jobs
from ..services import reviews as reviews_service
from ..services import report as report_service
from ..services.scoring import (
    concept_accuracy,
    concept_evidence_count,
    mastery_for,
)
from ..models.entities import Stage
from ..models.entities import AgentArtifact, AgentTask

router = APIRouter()


def _get_course(db: Session, course_id: int) -> Course:
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    return course


LEARNING_CONTENT_TYPES = {
    "goal",
    "lecture",
    "summary",
    "example",
    "prereq",
    "remedy",
}


def _card_text(card: Card) -> str:
    payload = card.payload or {}
    for key in ("text", "title", "stem"):
        value = payload.get(key)
        if value:
            return str(value)
    return ""


def _is_admin_content_card(card: Card) -> bool:
    """课程管理信息或无具体学科信息的内容不呈现给学生。"""
    text = _card_text(card)
    if card.type == "goal" and is_generic_goal_text(text):
        return True
    if card.type not in LEARNING_CONTENT_TYPES:
        return False
    return is_admin_content_text(text) or is_low_information_text(text)


def _previous_visible_card(
    db: Session, course_id: int, before_order: int
) -> Card | None:
    """返回当前卡片之前最后一张真正展示给学生的卡片。"""
    cards = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index < before_order)
        .order_by(Card.order_index.desc())
        .all()
    )
    for card in cards:
        if card.type in LEARNING_CONTENT_TYPES and _is_admin_content_card(card):
            continue
        if card.type == "question" and _is_blocked_question_card(db, course_id, card):
            continue
        return card
    return None


def _is_blocked_question_card(db: Session, course_id: int, card: Card) -> bool:
    if card.type != "question":
        return False
    code = str((card.payload or {}).get("question_code") or "")
    if not code:
        return False
    question = db.query(Question).filter_by(course_id=course_id, code=code).first()
    if question is None:
        return False
    return is_blocked_question({"stem": question.stem, "options": question.options or []})


@router.post("", response_model=CourseOut)
def create_course(body: CourseCreate, db: Session = Depends(get_db)):
    pack_id = body.pack_id.strip()
    if not body.await_materials and pack_id and (FIXTURES / pack_id / "pack.json").exists():
        return create_course_from_pack(
            db,
            pack_id,
            body.mode,
            body.deadline_days,
            body.daily_minutes,
            body.goal_type,
            learning_mode=body.learning_mode,
        )
    # 输入了科目但没有指定课包：若命中预置课包就用它，否则建自定义主题。
    # 首页选了用户资料时 force_custom=true，不能被同名预置课包截获。
    if not body.force_custom and not body.await_materials:
        for item in list_packs():
            if item["subject"] == body.subject.strip():
                return create_course_from_pack(
                    db,
                    item["id"],
                    body.mode,
                    body.deadline_days,
                    body.daily_minutes,
                    body.goal_type,
                    learning_mode=body.learning_mode,
                )
    course = create_empty_course(
        db,
        body.subject.strip() or "我的主题",
        body.goal_type,
        body.mode,
        body.deadline_days,
        body.daily_minutes,
        learning_mode=body.learning_mode,
    )
    if body.await_materials:
        return course
    if body.async_build:
        try:
            jobs.enqueue_search_build(db, course)
        except Exception as exc:  # noqa: BLE001
            course.status = "failed"
            db.commit()
            search_service.mark_failed(db, course.id, str(exc))
        return course
    try:
        multiagent_build(db, course)
    except Exception as exc:  # noqa: BLE001
        search_service.mark_failed(db, course.id, str(exc))
    return course


@router.post("/{course_id}/search-build", response_model=SearchBuildOut)
def search_build(course_id: int, background: bool = False, db: Session = Depends(get_db)):
    """无资料时手动触发：检索大纲 → 建概念/关卡；background=true 走后台队列。"""
    course = _get_course(db, course_id)
    if background:
        if db.query(Concept).filter_by(course_id=course_id).first():
            return SearchBuildOut(status="skip", concepts=0, sources=0, diffs=0)
        if not jobs.enqueue_search_build(db, course):
            return SearchBuildOut(status="running", concepts=0, sources=0, diffs=0)
        return SearchBuildOut(status="queued", concepts=0, sources=0, diffs=0)
    result = multiagent_build(db, course)
    return SearchBuildOut(
        status=result["status"],
        concepts=result.get("concepts", 0),
        sources=result.get("sources", 0),
        diffs=result.get("diffs", 0),
    )


@router.get("/{course_id}/diffs", response_model=DiffsOut)
def get_diffs(course_id: int, db: Session = Depends(get_db)):
    """来源差异卡：同一概念只在部分来源出现。"""
    _get_course(db, course_id)
    rows = (
        db.query(SourceDiff)
        .filter_by(course_id=course_id)
        .order_by(SourceDiff.id)
        .all()
    )
    return DiffsOut(
        course_id=course_id,
        diffs=[
            DiffOut(
                concept_name=row.concept_name,
                field=row.field,
                values=row.values or [],
                sources=row.sources or [],
            )
            for row in rows
        ],
    )


@router.get("", response_model=list[CourseOut])
def list_courses(db: Session = Depends(get_db)):
    """主题列表（左侧功能栏用）。"""
    return (
        db.query(Course).order_by(Course.id.desc()).limit(50).all()
    )


@router.patch("/{course_id}/learning-mode", response_model=CourseOut)
def set_learning_mode(
    course_id: int, body: LearningModeIn, db: Session = Depends(get_db)
):
    """资料优先 / AI 增强切换；只影响之后生成的关卡内容，不改动已有凭证。"""
    course = _get_course(db, course_id)
    course.learning_mode = body.learning_mode
    db.commit()
    db.refresh(course)
    return course


@router.get("/{course_id}/provenance", response_model=ProvenanceOut)
def get_provenance(course_id: int, db: Session = Depends(get_db)):
    """当前学习流里可见卡片的来源分布，供答辩展示“LLM 占比”。"""
    course = _get_course(db, course_id)
    content: dict[str, int] = {}
    questions: dict[str, int] = {}
    for card in db.query(Card).filter_by(course_id=course_id).all():
        if card.type in LEARNING_CONTENT_TYPES:
            if _is_admin_content_card(card):
                continue
            key = str((card.payload or {}).get("authored_by") or "unknown")
            content[key] = content.get(key, 0) + 1
        elif card.type == "question":
            if _is_blocked_question_card(db, course_id, card):
                continue
            payload = card.payload or {}
            key = str(payload.get("authored_by") or "")
            if not key:
                code = str(payload.get("question_code") or "")
                question = (
                    db.query(Question)
                    .filter_by(course_id=course_id, code=code)
                    .first()
                )
                key = "llm" if question and question.repair_log else "preset"
            questions[key] = questions.get(key, 0) + 1
    return ProvenanceOut(
        course_id=course_id,
        learning_mode=getattr(course, "learning_mode", "source"),
        content=content,
        questions=questions,
        evidence_count=db.query(Evidence).filter_by(course_id=course_id).count(),
        resource_count=db.query(Resource).filter_by(course_id=course_id).count(),
    )


@router.get("/{course_id}", response_model=CourseOut)
def get_course(course_id: int, db: Session = Depends(get_db)):
    return _get_course(db, course_id)


@router.get("/{course_id}/goal", response_model=GoalOut)
def get_goal(course_id: int, db: Session = Depends(get_db)):
    course = _get_course(db, course_id)
    row = ensure_goal(db, course)
    db.commit()
    return GoalOut(
        course_id=course_id,
        goal_type=row.goal_type,
        acceptance=row.acceptance,
        note=row.note,
        dimensions=row.dimensions or [],
    )


@router.delete("/{course_id}", response_model=DeleteCourseOut)
def delete_course(course_id: int, db: Session = Depends(get_db)):
    """删除主题及其题目、进度、上传文件、构建任务和缓存，不可恢复。"""
    _get_course(db, course_id)
    if jobs.is_active(course_id) or video_jobs.is_active(course_id):
        raise HTTPException(
            409,
            "这个主题正在后台构建，暂时不能删除；请等构建结束后再试",
        )
    files_deleted = course_admin.delete_course(db, course_id)
    return DeleteCourseOut(course_id=course_id, files_deleted=files_deleted)


@router.get("/{course_id}/build", response_model=BuildOut)
def get_build(course_id: int, db: Session = Depends(get_db)):
    """建课进度：三个步骤、真实耗时与后台任务状态。"""
    course = _get_course(db, course_id)
    steps = [BuildStep(**s) for s in (course.build_steps or [])]
    first_stage = (
        db.query(Stage)
        .filter_by(course_id=course_id)
        .order_by(Stage.order_index)
        .first()
    )
    first_stage_ready = bool(
        first_stage
        and db.query(Card)
        .filter_by(course_id=course_id, stage_id=first_stage.id)
        .first()
    )
    job = jobs.latest_job(db, course_id)
    if job and job.status in {"waiting", "running"} and jobs.material_manifest(db, job.id):
        staged = db.query(BuildEvent).filter_by(job_id=job.id, phase="material_stage_ready").all()
        first_stage_ready = bool(first_stage_ready and any((event.payload or {}).get("stage_id") == first_stage.id for event in staged))
    job_error = None
    if job and job.status == "failed":
        event = (
            db.query(BuildEvent)
            .filter_by(job_id=job.id, phase="error")
            .order_by(BuildEvent.id.desc())
            .first()
        )
        job_error = event.message if event else "构建失败"
    concepts = db.query(Concept).filter_by(course_id=course_id).all()
    staged_concepts = {
        stage.concept_id
        for stage in db.query(Stage).filter_by(course_id=course_id).all()
    }
    missing_stages = any(concept.id not in staged_concepts for concept in concepts)
    return BuildOut(
        course_id=course_id,
        status=course.status,
        steps=steps,
        first_stage_id=first_stage.id if first_stage else None,
        first_stage_ready=first_stage_ready,
        ready=course.status == "ready" and bool(steps),
        job_status=job.status if job else None,
        job_phase=job.phase if job else None,
        job_error=job_error,
        retryable=bool(job and job.status == "failed" and (jobs.material_manifest(db, job.id) or not first_stage or missing_stages)),
    )


@router.post("/{course_id}/build/retry", response_model=BuildOut)
def retry_build(course_id: int, db: Session = Depends(get_db)):
    """重试失败的检索建课任务（只对尚无知识点的课程）。"""
    course = _get_course(db, course_id)
    if jobs.is_active(course_id):
        raise HTTPException(409, "构建任务正在进行")
    job = jobs.latest_job(db, course_id)
    if not job or job.status != "failed":
        raise HTTPException(409, "当前没有可重试的失败构建")
    if jobs.material_manifest(db, job.id):
        if not jobs.retry_material_build(db, course, job):
            raise HTTPException(409, "构建任务正在进行")
        return get_build(course_id, db)
    concepts = db.query(Concept).filter_by(course_id=course_id).all()
    if concepts:
        staged_concepts = {
            stage.concept_id
            for stage in db.query(Stage).filter_by(course_id=course_id).all()
        }
        if all(concept.id in staged_concepts for concept in concepts):
            raise HTTPException(409, "已有完整关卡，不能重跑检索建课")
    if not jobs.enqueue_search_build(db, course):
        raise HTTPException(409, "构建任务正在进行")
    return get_build(course_id, db)


@router.get("/{course_id}/agents", response_model=AgentGraphOut)
def get_agent_graph(course_id: int, db: Session = Depends(get_db)):
    """返回真实 Agent DAG、运行状态和黑板产物摘要。"""
    _get_course(db, course_id)
    job = jobs.latest_job(db, course_id)
    if not job:
        return AgentGraphOut(course_id=course_id, job_id=None, tasks=[])
    rows = (
        db.query(AgentTask)
        .filter_by(job_id=job.id)
        .order_by(AgentTask.priority.desc(), AgentTask.id)
        .all()
    )
    tasks = []
    for row in rows:
        artifact = (
            db.query(AgentArtifact)
            .filter_by(task_id=row.id)
            .order_by(AgentArtifact.version.desc())
            .first()
        )
        elapsed_ms = None
        if row.started_at and row.finished_at:
            elapsed_ms = max(0, int((row.finished_at - row.started_at).total_seconds() * 1000))
        tasks.append(
            AgentTaskOut(
                id=row.id,
                task_key=row.task_key,
                agent_type=row.agent_type,
                scope=row.scope,
                status=row.status,
                priority=row.priority,
                dependencies=row.dependencies or [],
                attempt=row.attempt,
                error=row.error or "",
                artifact_type=artifact.artifact_type if artifact else None,
                confidence=artifact.confidence if artifact else None,
                elapsed_ms=elapsed_ms,
            )
        )
    return AgentGraphOut(course_id=course_id, job_id=job.id, tasks=tasks)


@router.get("/{course_id}/plan", response_model=PlanOut)
def get_plan(course_id: int, db: Session = Depends(get_db)):
    course = _get_course(db, course_id)
    concepts = db.query(Concept).filter_by(course_id=course_id).all()
    rows = [
        {"code": c.code, "name": c.name, "weight": c.weight, "minutes": c.minutes}
        for c in concepts
    ]
    edges = [(e.src, e.dst) for e in db.query(ConceptEdge).filter_by(course_id=course_id).all()]
    plan = dict(build_plan(db, course, rows, edges))
    plan["concepts"] = [ConceptPlan(**c) for c in plan["concepts"]]
    return PlanOut(**plan)


@router.get("/{course_id}/current", response_model=CurrentOut)
def get_current(course_id: int, db: Session = Depends(get_db)):
    _get_course(db, course_id)
    state = db.get(StudyState, course_id)
    cursor = state.cursor if state else 0
    total = db.query(Card).filter_by(course_id=course_id).count()
    card = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index >= cursor)
        .order_by(Card.order_index)
        .first()
    )
    skipped_admin = False
    while card is not None and (
        _is_admin_content_card(card)
        or _is_blocked_question_card(db, course_id, card)
    ):
        cursor = card.order_index + 1
        skipped_admin = True
        card = (
            db.query(Card)
            .filter(Card.course_id == course_id, Card.order_index >= cursor)
            .order_by(Card.order_index)
            .first()
        )
    if skipped_admin:
        if state is None:
            state = StudyState(course_id=course_id, cursor=cursor)
            db.add(state)
        else:
            state.cursor = cursor
        db.commit()
    if jobs.material_pending(db, course_id, card.stage_id if card else None):
        return CurrentOut(stage_id=card.stage_id if card else None, concept=None, card=None, finished=False, progress={"cursor": cursor, "total": total, "waiting_for_materials": True})
    if not card:
        return CurrentOut(
            stage_id=None,
            concept=None,
            card=None,
            finished=True,
            progress={"cursor": cursor, "total": total},
        )
    concept_name = None
    code = (card.payload or {}).get("concept")
    if code:
        concept = db.query(Concept).filter_by(course_id=course_id, code=code).first()
        concept_name = concept.name if concept else code
    return CurrentOut(
        stage_id=card.stage_id,
        concept=concept_name,
        card=card_to_dict(db, card),
        finished=False,
        progress={
            "cursor": card.order_index,
            "total": total,
            "can_back": _previous_visible_card(db, course_id, card.order_index)
            is not None,
        },
    )


@router.post("/{course_id}/back", response_model=CurrentOut)
def go_back(course_id: int, db: Session = Depends(get_db)):
    """回到上一张可见卡片；不改变答题、判分和证据账本。"""
    current = get_current(course_id, db)
    if current.card is None:
        return current
    previous = _previous_visible_card(db, course_id, current.card.order_index)
    if previous is None:
        return current
    state = db.get(StudyState, course_id)
    if state is None:
        state = StudyState(course_id=course_id, cursor=previous.order_index)
        db.add(state)
    else:
        state.cursor = previous.order_index
    state.pending_help_level = 0
    db.commit()
    return get_current(course_id, db)


@router.get("/{course_id}/mastery", response_model=MasteryOut)
def get_mastery(course_id: int, db: Session = Depends(get_db)):
    _get_course(db, course_id)
    course = _get_course(db, course_id)
    dimensions = course_dimensions(db, course)
    db.commit()
    return MasteryOut(
        course_id=course_id,
        dimensions=mastery_for(db, course_id, dimensions),
        knowledge=knowledge_tracing.course_states(db, course_id),
    )


@router.get("/{course_id}/today", response_model=TodayOut)
def get_today(course_id: int, db: Session = Depends(get_db)):
    """今日学习量：已用分钟、剩余、是否用完。"""
    course = _get_course(db, course_id)
    day = today_row(db, course_id)
    db.commit()
    values = today_payload(course, day)
    values["plan"] = plan_for_today(db, course)
    return TodayOut(**values)


@router.get("/{course_id}/report", response_model=ReportOut)
def get_report(course_id: int, db: Session = Depends(get_db)):
    course = _get_course(db, course_id)
    return ReportOut(**report_service.build_report(db, course))


@router.get("/{course_id}/reviews", response_model=ReviewsOut)
def get_reviews(course_id: int, db: Session = Depends(get_db)):
    _get_course(db, course_id)
    return ReviewsOut(
        course_id=course_id,
        due=reviews_service.due_payload(db, course_id),
        upcoming=reviews_service.upcoming_count(db, course_id),
    )


def _evidence_out(db: Session, evidence: Evidence) -> EvidenceOut:
    resource = db.get(Resource, evidence.resource_id)
    image_url = None
    page_w = None
    page_h = None
    if resource and evidence.page:
        meta = resource.meta or {}
        if meta.get("page_image"):
            image_url = meta["page_image"].format(page=evidence.page)
        elif meta.get("page_dir"):
            image_url = (
                f"/api/courses/{evidence.course_id}/resources/{resource.id}/pages/{evidence.page}"
            )
        page_w = meta.get("page_w")
        page_h = meta.get("page_h")
    if resource and resource.kind == "video" and (evidence.locator or {}).get("kind") == "video_frame":
        locator = evidence.locator or {}
        if locator.get("generation") and locator.get("frame_file"):
            image_url = f"/api/courses/{evidence.course_id}/videos/{resource.id}/frames/{locator['generation']}/{locator['frame_file']}"
    return EvidenceOut(
        id=evidence.id,
        concept_code=evidence.concept_code,
        page=evidence.page,
        bbox=evidence.bbox,
        text=evidence.text,
        image_url=image_url,
        page_w=page_w,
        page_h=page_h,
        locator=evidence.locator or {},
        resource_title=resource.title if resource else None,
        resource_url=(f"/api/courses/{evidence.course_id}/videos/{resource.id}/media" if resource.kind == "video" and resource.license == "user-upload" else resource.url) if resource else None,
        resource_id=resource.id if resource else None,
        t_start=evidence.t_start,
        t_end=evidence.t_end,
    )


@router.get("/{course_id}/evidences", response_model=EvidencesOut)
def list_evidences(course_id: int, db: Session = Depends(get_db)):
    _get_course(db, course_id)
    rows = (
        db.query(Evidence)
        .filter(
            Evidence.course_id == course_id,
            or_(Evidence.page.isnot(None), Evidence.t_start.is_(None), Evidence.locator["kind"].as_string().in_(["video_frame", "video_cue"])),
        )
        .order_by(Evidence.page, Evidence.id)
        .all()
    )
    return EvidencesOut(
        course_id=course_id, evidences=[_evidence_out(db, e) for e in rows]
    )


@router.get("/{course_id}/evidences/{evidence_id}", response_model=EvidenceOut)
def get_evidence(course_id: int, evidence_id: int, db: Session = Depends(get_db)):
    _get_course(db, course_id)
    evidence = db.get(Evidence, evidence_id)
    if not evidence or evidence.course_id != course_id:
        raise HTTPException(404, "证据不存在")
    return _evidence_out(db, evidence)


@router.get("/{course_id}/concepts", response_model=ConceptsOut)
def get_concepts(course_id: int, db: Session = Depends(get_db)):
    _get_course(db, course_id)
    rows = db.query(Concept).filter_by(course_id=course_id).order_by(Concept.id).all()
    counts = dict(
        db.query(Evidence.concept_code, func.count(Evidence.id))
        .filter(Evidence.course_id == course_id)
        .group_by(Evidence.concept_code)
        .all()
    )
    return ConceptsOut(
        course_id=course_id,
        concepts=[
            ConceptOut(
                code=c.code,
                name=c.name,
                weight=c.weight,
                minutes=c.minutes,
                evidence_count=int(counts.get(c.code, 0)),
            )
            for c in rows
        ],
    )


@router.get("/{course_id}/traces", response_model=TracesOut)
def get_traces(course_id: int, db: Session = Depends(get_db)):
    """多智能体轨迹：每个 agent 在哪个阶段做了什么。"""
    _get_course(db, course_id)
    jobs = db.query(BuildJob).filter_by(course_id=course_id).all()
    ids = [j.id for j in jobs]
    if not ids:
        return TracesOut(course_id=course_id, events=[])
    rows = (
        db.query(BuildEvent)
        .filter(BuildEvent.job_id.in_(ids))
        .order_by(BuildEvent.id)
        .all()
    )
    return TracesOut(
        course_id=course_id, events=[TraceEvent.model_validate(r) for r in rows]
    )


@router.post("/{course_id}/next-stage/select", response_model=NextStageOut)
def select_next_stage(course_id: int, db: Session = Depends(get_db)):
    """按先修、掌握度和 Elo 信息量选下一关，只在未来关卡内重排。"""
    course = _get_course(db, course_id)
    if jobs.material_pending(db, course_id):
        current = get_current(course_id, db)
        return NextStageOut(stage_id=current.stage_id if current.card else None, concept_code=None, concept_name=current.concept, reason="等待当前关卡完成编排" if not current.card else "后台仍在编课，保持现有关卡顺序", info=0.0, reordered=False)
    result = scheduler.select_next_stage(db, course)
    return NextStageOut(**result)


@router.get("/{course_id}/stages", response_model=StagesOut)
def get_stages(course_id: int, db: Session = Depends(get_db)):
    """关卡列表：每关的状态、卡片进度、该知识点的独立正确率。"""
    _get_course(db, course_id)
    state = db.get(StudyState, course_id)
    cursor = state.cursor if state else 0
    cards = db.query(Card).filter_by(course_id=course_id).order_by(Card.order_index).all()
    stages = db.query(Stage).filter_by(course_id=course_id).order_by(Stage.order_index).all()
    concepts = {c.code: c for c in db.query(Concept).filter_by(course_id=course_id).all()}

    current_stage_id = next((c.stage_id for c in cards if c.order_index >= cursor), None)
    bkt_states = knowledge_tracing.course_states(db, course_id)
    attempted_concepts = {
        row[0]
        for row in db.query(Question.concept_code)
        .join(Attempt, Attempt.question_id == Question.id)
        .filter(Attempt.course_id == course_id)
        .distinct()
        .all()
    }
    items: list[StageItem] = []
    for s in stages:
        concept = concepts.get(
            next(
                (
                    c.payload.get("concept")
                    for c in cards
                    if c.stage_id == s.id and c.payload.get("concept")
                ),
                "",
            )
        )
        stage_cards = [c for c in cards if c.stage_id == s.id]
        has_question = any(card.type == "question" for card in stage_cards)
        visible_cards = []
        for card in stage_cards:
            if card.type in LEARNING_CONTENT_TYPES:
                if not _is_admin_content_card(card):
                    visible_cards.append(card)
            elif card.type == "question":
                if not _is_blocked_question_card(db, course_id, card):
                    visible_cards.append(card)
            else:
                visible_cards.append(card)
        if (
            (concept and (is_admin_concept_name(concept.name) or is_low_information_text(concept.name)))
            or not visible_cards
        ):
            continue
        done = sum(1 for c in stage_cards if c.order_index < cursor)
        accuracy = concept_accuracy(db, course_id, concept.code) if concept else None
        bkt = bkt_states.get(concept.code, {}) if concept else {}
        has_attempt = bool(concept and concept.code in attempted_concepts)
        # 自由跳关时，游标会越过未学关卡；只有真正做过题（或无题关卡）才算完成。
        if stage_cards and done == len(stage_cards) and (not has_question or has_attempt):
            status = "done"
        elif s.id == current_stage_id:
            status = "current"
        else:
            status = "open"
        if status != "done" and done == len(stage_cards):
            done = 0
        items.append(
            StageItem(
                stage_id=s.id,
                order=len(items),
                concept_code=concept.code if concept else "",
                concept_name=concept.name if concept else "",
                est_minutes=s.est_minutes,
                status=status,
                total_cards=len(stage_cards),
                done_cards=done,
                accuracy=accuracy,
                needs_retest=s.status == "needs_retest",
                qa_focus=s.status == "qa_focus",
                mastery_probability=bkt.get("probability"),
                mastery_confidence=bkt.get("confidence"),
                mastery_evidence=int(bkt.get("evidence_count") or 0),
                mastery_label=bkt.get("label"),
            )
        )
    return StagesOut(course_id=course_id, cursor=cursor, stages=items)


@router.post("/{course_id}/stages/{stage_id}/select", response_model=NextStageOut)
def select_stage(course_id: int, stage_id: int, db: Session = Depends(get_db)):
    """自由选关：把学习位置切到指定关卡；若已在该关学习则保持当前进度。"""
    _get_course(db, course_id)
    stage = db.get(Stage, stage_id)
    if not stage or stage.course_id != course_id:
        raise HTTPException(404, "关卡不存在")
    if jobs.material_pending(db, course_id, stage_id):
        raise HTTPException(409, "这一关正在编排，请等待发布")
    first_card = (
        db.query(Card)
        .filter_by(course_id=course_id, stage_id=stage_id)
        .order_by(Card.order_index)
        .first()
    )
    if not first_card:
        raise HTTPException(409, "这一关还没有可学习的内容")
    state = db.get(StudyState, course_id)
    if not state:
        state = StudyState(course_id=course_id, cursor=0)
        db.add(state)
        db.flush()
    current_card = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index >= state.cursor)
        .order_by(Card.order_index)
        .first()
    )
    if not current_card or current_card.stage_id != stage_id:
        state.cursor = first_card.order_index
        state.pending_help_level = 0
    concept = db.get(Concept, stage.concept_id)
    db.commit()
    return NextStageOut(
        stage_id=stage.id,
        concept_code=concept.code if concept else None,
        concept_name=concept.name if concept else None,
        reason="已切换到所选关卡",
        info=0.0,
        reordered=False,
    )


@router.get("/{course_id}/stages/{stage_id}/summary", response_model=StageSummaryOut)
def get_stage_summary(course_id: int, stage_id: int, db: Session = Depends(get_db)):
    """小结卡数据：本关正确率、证据数、维度快照、下一关。"""
    course = _get_course(db, course_id)
    stage = db.get(Stage, stage_id)
    if not stage or stage.course_id != course_id:
        raise HTTPException(404, "关卡不存在")
    cards = db.query(Card).filter_by(course_id=course_id, stage_id=stage_id).all()
    code = next((c.payload.get("concept") for c in cards if c.payload.get("concept")), "")
    concept = db.query(Concept).filter_by(course_id=course_id, code=code).first()
    nxt = (
        db.query(Stage)
        .filter(Stage.course_id == course_id, Stage.order_index > stage.order_index)
        .order_by(Stage.order_index)
        .first()
    )
    bkt = knowledge_tracing.concept_state(db, course_id, code)
    return StageSummaryOut(
        stage_id=stage_id,
        concept_code=code,
        concept_name=concept.name if concept else code,
        accuracy=concept_accuracy(db, course_id, code),
        evidence_count=concept_evidence_count(db, course_id, code),
        dimensions=mastery_for(db, course_id, course_dimensions(db, course)),
        next_stage_id=nxt.id if nxt else None,
        mastery_probability=bkt.get("probability"),
        mastery_confidence=bkt.get("confidence"),
        mastery_evidence=int(bkt.get("evidence_count") or 0),
        mastery_label=bkt.get("label"),
    )
