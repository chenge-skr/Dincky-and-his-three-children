# -*- coding: utf-8 -*-
"""后台构建任务：复用 BuildJob/BuildEvent，不新增表。

- 异步建课由显式 ``async_build`` / ``background`` 开关开启，默认同步路径不变；
- 进度写入 BuildJob.status/phase 与 BuildEvent，前端轮询现有 /build 接口；
- 进程重启时把仍在 building 的课程标为 failed，保留错误事件并可重试。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from ..core.db import SessionLocal
from ..models.entities import AgentTask, BuildEvent, BuildJob, Course, utcnow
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
