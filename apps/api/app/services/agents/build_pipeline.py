from __future__ import annotations

import inspect

from sqlalchemy.orm import Session

from ...models.entities import BuildJob, Course
from .. import search
from .runtime import AgentRuntime
from .workers import (
    CurriculumPlanner,
    KnowledgeArchitect,
    RequirementAnalyst,
    SourceAnalyst,
    SourceScout,
)


def _job(db: Session, course_id: int) -> BuildJob:
    job = (
        db.query(BuildJob)
        .filter(BuildJob.course_id == course_id, BuildJob.status.in_(["waiting", "running"]))
        .order_by(BuildJob.id.desc())
        .first()
    )
    if not job:
        job = BuildJob(course_id=course_id, status="running", phase="agent_bootstrap")
        db.add(job)
        db.commit()
    return job


def discover(db: Session, course: Course) -> dict:
    """真实 Agent DAG：需求 → 检索 → 多来源并行分析 → 架构汇合 → 规划。"""
    job = _job(db, course.id)
    runtime = AgentRuntime(db, job, course.id, max_workers=4)
    requirement = runtime.run(
        "requirement-spec",
        RequirementAnalyst(),
        {
            "subject": course.subject,
            "goal_type": course.goal_type,
            "mode": course.mode,
            "deadline_days": course.deadline_days,
            "daily_minutes": course.daily_minutes,
        },
        priority=100,
    )
    scout = runtime.run(
        "source-candidates",
        SourceScout(),
        {"subject": requirement.result.payload["subject"]},
        dependencies=[requirement.task.task_key],
        input_artifacts=[requirement.artifact.artifact_key],
        priority=95,
    )
    sources = scout.result.payload.get("sources") or []
    analyses = runtime.run_parallel(
        [
            {
                "task_key": f"source-analysis-{index + 1}",
                "agent": SourceAnalyst(),
                "payload": {"source": source},
                "dependencies": [scout.task.task_key],
                "input_artifacts": [scout.artifact.artifact_key],
                "scope": f"source:{index + 1}",
                "priority": 90,
            }
            for index, source in enumerate(sources)
        ]
    )
    architect = runtime.run(
        "concept-graph",
        KnowledgeArchitect(),
        {
            "sources": sources,
            "source_analyses": [item.result.payload for item in analyses],
            "subject": course.subject,
        },
        dependencies=[item.task.task_key for item in analyses] or [scout.task.task_key],
        input_artifacts=[item.artifact.artifact_key for item in analyses]
        or [scout.artifact.artifact_key],
        priority=85,
    )
    plan = runtime.run(
        "curriculum-plan",
        CurriculumPlanner(),
        {
            "requirements": requirement.result.payload,
            "concepts": architect.result.payload.get("concepts") or [],
        },
        dependencies=[architect.task.task_key],
        input_artifacts=[architect.artifact.artifact_key],
        priority=80,
    )
    return {
        "queries": scout.result.payload.get("queries") or [],
        "sources": sources,
        "provider_name": scout.result.payload.get("provider") or "",
        "concepts": architect.result.payload.get("concepts") or [],
        "diffs": architect.result.payload.get("diffs") or [],
        "raw_total": architect.result.payload.get("raw_total") or 0,
        "plan": plan.result.payload,
    }


def build_from_search(db: Session, course: Course) -> dict:
    """Agent 先产出可审计草案，现有确定性发布器负责写正式课程数据。"""
    # 恢复缺失关卡时直接走原有恢复器，避免再次检索和改变既有知识图谱。
    from ...models.entities import Concept, Stage

    existing = db.query(Concept).filter_by(course_id=course.id).all()
    if existing:
        staged = {row.concept_id for row in db.query(Stage).filter_by(course_id=course.id).all()}
        if all(item.id in staged for item in existing):
            return {"status": "skip", "concepts": 0, "sources": 0, "diffs": 0}
        return search.resume_missing_stages(db, course)
    discovery = discover(db, course)
    # 保留测试/插件对旧二参数发布器的替换能力；正式实现接收 discovery，避免重复检索。
    publisher = search.build_from_search
    if "discovery" in inspect.signature(publisher).parameters:
        return publisher(db, course, discovery=discovery)
    return publisher(db, course)
