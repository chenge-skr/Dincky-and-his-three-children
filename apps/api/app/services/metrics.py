# -*- coding: utf-8 -*-
"""评测/运行指标：构建成功率、解析器分布、引用/拒答与搜索缓存状态。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models.entities import (
    AgentArtifact,
    AgentTask,
    BuildJob,
    DebateSession,
    Evidence,
    GapEvent,
    Message,
    Question,
    Resource,
    utcnow,
)
from . import search as search_service


def snapshot(db: Session) -> dict:
    jobs = db.query(BuildJob).all()
    status: dict[str, int] = {}
    durations: list[float] = []
    for job in jobs:
        status[job.status] = status.get(job.status, 0) + 1
        if job.finished_at and job.created_at:
            try:
                durations.append((job.finished_at - job.created_at).total_seconds())
            except Exception:  # noqa: BLE001
                pass
    done = status.get("done", 0)
    failed = status.get("failed", 0)
    finished = done + failed

    resources = db.query(Resource).all()
    by_kind: dict[str, int] = {}
    parsers: dict[str, int] = {}
    ocr_used = 0
    for resource in resources:
        by_kind[resource.kind] = by_kind.get(resource.kind, 0) + 1
        meta = resource.meta or {}
        parser = str(meta.get("parser") or "unknown")
        parsers[parser] = parsers.get(parser, 0) + 1
        if meta.get("ocr_engine") or parser.endswith("+ocr"):
            ocr_used += 1

    questions = db.query(Question).all()
    with_citations = sum(1 for q in questions if q.citations)
    with_repair_log = sum(1 for q in questions if q.repair_log)

    messages = db.query(Message).all()
    qa_messages = [m for m in messages if (m.meta or {}).get("kind") == "qa"]
    declined = sum(1 for m in qa_messages if (m.meta or {}).get("declined"))

    agent_tasks = db.query(AgentTask).all()
    agent_status: dict[str, int] = {}
    agent_types: dict[str, int] = {}
    for task in agent_tasks:
        agent_status[task.status] = agent_status.get(task.status, 0) + 1
        agent_types[task.agent_type] = agent_types.get(task.agent_type, 0) + 1

    return {
        "generated_at": utcnow().isoformat(),
        "build_jobs": {
            "total": len(jobs),
            "by_status": status,
            "success_rate": round(done / finished, 4) if finished else None,
            "avg_duration_seconds": round(sum(durations) / len(durations), 3)
            if durations
            else None,
        },
        "resources": {
            "total": len(resources),
            "by_kind": by_kind,
            "parsers": parsers,
            "ocr_used": ocr_used,
        },
        "evidences": db.query(Evidence).count(),
        "questions": {
            "total": len(questions),
            "with_citations": with_citations,
            "with_repair_log": with_repair_log,
        },
        "debates": db.query(DebateSession).count(),
        "agents": {
            "tasks": len(agent_tasks),
            "by_status": agent_status,
            "by_type": agent_types,
            "artifacts": db.query(AgentArtifact).count(),
        },
        "qa": {
            "messages": len(qa_messages),
            "declined": declined,
            "decline_rate": round(declined / len(qa_messages), 4) if qa_messages else None,
            "gap_events": db.query(GapEvent).count(),
        },
        "search_cache": search_service.cache_stats(),
    }
