# -*- coding: utf-8 -*-
"""后台构建任务：复用 BuildJob/BuildEvent，不新增表。

- 异步建课由显式 ``async_build`` / ``background`` 开关开启，默认同步路径不变；
- 进度写入 BuildJob.status/phase 与 BuildEvent，前端轮询现有 /build 接口；
- 进程重启时把仍在 building 的课程标为 failed，保留错误事件并可重试。
"""
from __future__ import annotations

import threading
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..core.db import SessionLocal
from ..models.entities import AgentTask, BuildEvent, BuildJob, Course, Concept, Evidence, Resource, Stage, utcnow
from . import search as search_service
from .agents.build_pipeline import build_from_search as multiagent_build

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="build-job")
_LOCK = threading.Lock()
_ACTIVE: set[int] = set()


def is_active(course_id: int) -> bool:
    with _LOCK:
        return course_id in _ACTIVE


def latest_job(db, course_id: int) -> BuildJob | None:
    return (
        db.query(BuildJob)
        .filter_by(course_id=course_id)
        .order_by(BuildJob.id.desc())
        .first()
    )


def material_manifest(db, job_id: int) -> list[dict]:
    event = db.query(BuildEvent).filter_by(job_id=job_id, phase="material_batch").first()
    return (event.payload or {}).get("files", []) if event else []


def material_pending(db, course_id: int, stage_id: int | None = None) -> bool:
    job = latest_job(db, course_id)
    if not job or job.status not in {"waiting", "running"}:
        return False
    batch = bool(material_manifest(db, job.id))
    if not batch:
        plan = db.query(BuildEvent).filter_by(job_id=job.id, phase="video_stage_plan").order_by(BuildEvent.id.desc()).first()
        if not plan:
            return False
        if stage_id is not None and stage_id not in (plan.payload or {}).get("stage_ids", []):
            return False
    if stage_id is None:
        return True
    ready = db.query(BuildEvent).filter_by(job_id=job.id, phase="material_stage_ready").all()
    return not any((event.payload or {}).get("stage_id") == stage_id for event in ready)


def enqueue_material_build(db, course: Course, entries: list[dict], job: BuildJob | None = None) -> bool:
    with _LOCK:
        if course.id in _ACTIVE:
            return False
        _ACTIVE.add(course.id)
    try:
        course.status = "building"
        if job is None:
            job = db.query(BuildJob).filter_by(course_id=course.id, status="running", phase="materials").order_by(BuildJob.id.desc()).first()
            if job is None:
                job = BuildJob(course_id=course.id)
                db.add(job)
                db.flush()
            db.add(BuildEvent(job_id=job.id, agent="Orchestrator", phase="material_batch", message=f"已收到 {len(entries)} 份资料，进入后台编课队列", payload={"files": entries}))
        job.status, job.phase, job.finished_at = "waiting", "material_queue", None
        db.commit()
        _EXECUTOR.submit(_run_material_build, course.id, job.id)
        return True
    except Exception:
        db.rollback()
        with _LOCK:
            _ACTIVE.discard(course.id)
        raise


def retry_material_build(db, course: Course, job: BuildJob) -> bool:
    return enqueue_material_build(db, course, material_manifest(db, job.id), job=job)


def _material_path(base: Path, entry: dict) -> Path:
    pending_root = (base / ".pending").resolve()
    path = (base / entry["path"]).resolve()
    if not path.is_relative_to(pending_root):
        raise ValueError("资料任务路径无效")
    return path


def _run_material_build(course_id: int, job_id: int) -> None:
    from . import uploads, video_jobs, scheduler, llm

    try:
        with SessionLocal() as db:
            course, job = db.get(Course, course_id), db.get(BuildJob, job_id)
            if not course or not job:
                return
            entries = material_manifest(db, job_id)
            done = {event.payload.get("path") for event in db.query(BuildEvent).filter_by(job_id=job_id, phase="material_done").all()}
            base = uploads.UPLOAD_DIR / str(course_id)
            errors = []

            def progress(phase: str, message: str, payload: dict | None = None):
                job.status, job.phase = "running", phase
                db.add(BuildEvent(job_id=job_id, agent="Orchestrator", phase=phase, message=message, payload=payload or {}))
                db.commit()

            progress("material_queue", f"开始处理 {len(entries)} 份资料")
            # Complete text structure first, then compile each video within this job.
            ordered = sorted(entries, key=lambda item: Path(item["filename"]).suffix.lower() in uploads.VIDEO_EXTS)
            for entry in ordered:
                if entry["path"] in done:
                    continue
                try:
                    path = _material_path(base, entry)
                    filename = entry["filename"]
                    progress("parse_material", f"正在处理第 {len(done) + 1}/{len(entries)} 份资料《{filename}》")
                    if Path(filename).suffix.lower() in uploads.VIDEO_EXTS:
                        # Preserve the original staged file until the whole batch is published.
                        temporary = path.with_suffix(".video-tmp")
                        try:
                            shutil.copyfile(path, temporary)
                            resource, _ = video_jobs.register(db, course_id, filename, temporary, entry["digest"])
                            resource_id = resource.id
                            db.commit()
                            index = video_jobs.process_for_build(resource_id, course_id, job_id)
                            db.expire_all()
                            if index["metrics"].get("curriculum_status") == "insufficient_evidence" and not db.query(Stage).filter_by(course_id=course_id).first():
                                raise ValueError("视频缺少可用于编课的字幕或画面文字，可补充模型或资料后重试")
                        finally:
                            temporary.unlink(missing_ok=True)
                    else:
                        result = uploads.ingest_file(db, course_id, filename, path.read_bytes(), progress=progress, batch=True)
                        if not result["evidences"]:
                            raise ValueError(result.get("warning") or "没有提取到可用于编课的文字证据，请检查 PDF 或 OCR 配置")
                        # Repeated ingestion after an interrupted authoring step may reuse
                        # the persisted resource. Fill only missing content on that retry.
                        if result.get("deduplicated") and llm.enabled():
                            resource = db.get(Resource, result["resource_id"])
                            for info in (resource.meta or {}).get("derived_concepts", []):
                                concept = db.query(Concept).filter_by(course_id=course_id, code=info.get("code")).first()
                                if concept:
                                    stage = db.query(Stage).filter_by(course_id=course_id, concept_id=concept.id).first()
                                    if stage:
                                        scheduler._backfill_stage(db, course, stage, concept)
                            db.commit()
                    db.add(BuildEvent(job_id=job_id, agent="Orchestrator", phase="material_done", message=f"《{filename}》处理完成", payload={"path": entry["path"]}))
                    db.commit()
                    done.add(entry["path"])
                except Exception as exc:
                    db.rollback()
                    message = f"《{entry['filename']}》处理失败：{str(exc)[:240]}"
                    errors.append(message)
                    db.add(BuildEvent(job_id=job_id, agent="Orchestrator", phase="error", level="error", message=message, payload={"path": entry["path"]}))
                    db.commit()
            concepts = db.query(Concept).filter_by(course_id=course_id).count()
            stages = db.query(Stage).filter_by(course_id=course_id).count()
            evidences = db.query(Evidence).filter_by(course_id=course_id).count()
            course.build_steps = [
                {"key": "scope", "label": "课程范围", "detail": f"已识别 {concepts} 个知识点", "ms": 0},
                {"key": "match", "label": "资料匹配", "detail": f"{len(done)}/{len(entries)} 份资料已处理，当前有 {evidences} 条证据", "ms": 0},
                {"key": "stage", "label": "首关编排", "detail": f"已准备 {stages} 个关卡" if stages else "可在课程页查看视频分析或补充资料", "ms": 0},
            ]
            course.status = "failed" if errors else "ready"
            job.status, job.phase, job.finished_at = ("failed", "material_failed", utcnow()) if errors else ("done", "published", utcnow())
            db.commit()
            if not errors:
                directories = set()
                for entry in entries:
                    path = _material_path(base, entry)
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    directories.add(path.parent)
                for directory in directories:
                    try:
                        directory.rmdir()
                    except OSError:
                        pass
    except Exception as exc:
        with SessionLocal() as db:
            course, job = db.get(Course, course_id), db.get(BuildJob, job_id)
            if course and job:
                course.status, job.status, job.phase = "failed", "failed", "material_failed"
                job.finished_at = utcnow()
                db.add(BuildEvent(job_id=job_id, agent="Orchestrator", phase="error", level="error", message=str(exc)[:300], payload={}))
                db.commit()
    finally:
        with _LOCK:
            _ACTIVE.discard(course_id)


def enqueue_search_build(db, course: Course) -> bool:
    """把一次检索建课放入后台队列；同一课程同时只允许一个任务。"""
    with _LOCK:
        if course.id in _ACTIVE:
            return False
        _ACTIVE.add(course.id)
    try:
        course.status = "building"
        job = (
            db.query(BuildJob)
            .filter(
                BuildJob.course_id == course.id,
                BuildJob.status.in_(["waiting", "running"]),
            )
            .order_by(BuildJob.id.desc())
            .first()
        )
        if not job:
            job = BuildJob(course_id=course.id, status="waiting", phase="search")
            db.add(job)
            db.flush()
        else:
            job.status = "waiting"
            job.phase = "search"
        db.add(
            BuildEvent(
                job_id=job.id,
                agent="Orchestrator",
                phase="queue",
                message="已进入后台构建队列",
                payload={"async": True},
            )
        )
        db.commit()
    except Exception:
        with _LOCK:
            _ACTIVE.discard(course.id)
        raise
    _EXECUTOR.submit(_run_search_build, course.id)
    return True


def _run_search_build(course_id: int) -> None:
    try:
        with SessionLocal() as db:
            course = db.get(Course, course_id)
            if not course:
                return
            job = (
                db.query(BuildJob)
                .filter(
                    BuildJob.course_id == course_id,
                    BuildJob.status.in_(["waiting", "running"]),
                )
                .order_by(BuildJob.id.desc())
                .first()
            )
            if job:
                job.status = "running"
                job.phase = "search"
                db.commit()
            try:
                multiagent_build(db, course)
                course = db.get(Course, course_id)
                if course:
                    course.status = "ready"
                job = (
                    db.query(BuildJob)
                    .filter(
                        BuildJob.course_id == course_id,
                        BuildJob.status.in_(["waiting", "running"]),
                    )
                    .order_by(BuildJob.id.desc())
                    .first()
                )
                if job:
                    job.status = "done"
                    job.phase = "published"
                    job.finished_at = utcnow()
                db.commit()
            except Exception as exc:  # noqa: BLE001
                try:
                    db.rollback()
                except Exception:  # noqa: BLE001
                    pass
                course = db.get(Course, course_id)
                if course:
                    course.status = "failed"
                    db.commit()
                search_service.mark_failed(db, course_id, str(exc))
    finally:
        with _LOCK:
            _ACTIVE.discard(course_id)


def recover_interrupted() -> int:
    """启动时处理上次进程遗留的 building 状态（只处理显式异步建课）。"""
    count = 0
    with SessionLocal() as db:
        courses = db.query(Course).filter(Course.status == "building").all()
        for course in courses:
            job = (
                db.query(BuildJob)
                .filter(
                    BuildJob.course_id == course.id,
                    BuildJob.status.in_(["waiting", "running"]),
                )
                .order_by(BuildJob.id.desc())
                .first()
            )
            if job:
                interrupted_tasks = (
                    db.query(AgentTask)
                    .filter(
                        AgentTask.job_id == job.id,
                        AgentTask.status.in_(["waiting", "running"]),
                    )
                    .all()
                )
                for task in interrupted_tasks:
                    task.status = "failed"
                    task.error = "服务重启导致 Agent 任务中断，可随构建任务重试"
                    task.finished_at = utcnow()
                job.status = "failed"
                job.phase = "interrupted"
                job.finished_at = utcnow()
                db.add(
                    BuildEvent(
                        job_id=job.id,
                        agent="Orchestrator",
                        phase="error",
                        message="服务重启，后台构建被中断，可点击重试",
                        payload={
                            "recoverable": True,
                            "interrupted_agent_tasks": len(interrupted_tasks),
                        },
                    )
                )
            course.status = "failed"
            count += 1
        db.commit()
    return count
