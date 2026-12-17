from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from ...models.entities import AgentArtifact, AgentTask, BuildEvent, BuildJob, utcnow
from .contracts import Agent, AgentResult


def _fingerprint(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(slots=True)
class CompletedTask:
    task: AgentTask
    artifact: AgentArtifact
    result: AgentResult


class AgentRuntime:
    """串行持久化、并行推理；避免并行 Agent 同时写 SQLite。"""

    def __init__(
        self,
        db: Session,
        job: BuildJob,
        course_id: int,
        max_workers: int = 4,
        *,
        update_job_phase: bool = True,
        commit_changes: bool = True,
    ):
        self.db = db
        self.job = job
        self.course_id = course_id
        self.max_workers = max(1, max_workers)
        self.update_job_phase = update_job_phase
        self.commit_changes = commit_changes

    def _save(self) -> None:
        if self.commit_changes:
            self.db.commit()
        else:
            self.db.flush()

    def _prepare(
        self,
        task_key: str,
        agent: Agent,
        payload: dict[str, Any],
        dependencies: list[str],
        priority: int,
        scope: str,
    ) -> AgentTask:
        fp = _fingerprint(payload)
        existing = (
            self.db.query(AgentTask)
            .filter_by(job_id=self.job.id, task_key=task_key, input_fingerprint=fp, status="done")
            .order_by(AgentTask.id.desc())
            .first()
        )
        if existing:
            return existing
        task = AgentTask(
            job_id=self.job.id,
            course_id=self.course_id,
            task_key=task_key,
            agent_type=agent.agent_type,
            scope=scope,
            status="waiting",
            priority=priority,
            dependencies=dependencies,
            input_fingerprint=fp,
        )
        self.db.add(task)
        self._save()
        return task

    def _cached(self, task: AgentTask) -> CompletedTask | None:
        if task.status != "done":
            return None
        artifact = (
            self.db.query(AgentArtifact)
            .filter_by(task_id=task.id)
            .order_by(AgentArtifact.version.desc())
            .first()
        )
        if not artifact:
            return None
        result = AgentResult(
            artifact.artifact_type,
            artifact.payload or {},
            artifact.confidence,
            message="复用已有 Agent 产物",
        )
        return CompletedTask(task, artifact, result)

    def _start(self, task: AgentTask) -> None:
        dependencies = set(task.dependencies or [])
        if dependencies:
            completed = {
                row[0]
                for row in self.db.query(AgentTask.task_key)
                .filter(
                    AgentTask.job_id == self.job.id,
                    AgentTask.task_key.in_(dependencies),
                    AgentTask.status == "done",
                )
                .all()
            }
            missing = sorted(dependencies - completed)
            if missing:
                raise RuntimeError(f"Agent 依赖尚未完成：{', '.join(missing)}")
        task.status = "running"
        task.attempt += 1
        task.started_at = utcnow()
        if self.update_job_phase:
            self.job.phase = task.agent_type
        self._save()

    def _finish(
        self,
        task: AgentTask,
        result: AgentResult,
        input_artifacts: list[str],
        elapsed_ms: int,
    ) -> CompletedTask:
        version = int(
            self.db.query(AgentArtifact)
            .filter_by(job_id=self.job.id, artifact_key=task.task_key)
            .count()
        ) + 1
        artifact = AgentArtifact(
            job_id=self.job.id,
            course_id=self.course_id,
            task_id=task.id,
            artifact_key=task.task_key,
            artifact_type=result.artifact_type,
            version=version,
            payload=result.payload,
            confidence=max(0.0, min(1.0, result.confidence)),
            input_artifacts=input_artifacts,
        )
        task.status = "done"
        task.finished_at = utcnow()
        task.error = ""
        self.db.add(artifact)
        self.db.add(
            BuildEvent(
                job_id=self.job.id,
                agent=task.agent_type,
                phase="agent_done",
                message=result.message or f"{task.agent_type} 完成",
                payload={
                    "task_key": task.task_key,
                    "scope": task.scope,
                    "dependencies": task.dependencies or [],
                    "artifact_type": result.artifact_type,
                    "confidence": artifact.confidence,
                    "metrics": result.metrics,
                },
                ms=elapsed_ms,
            )
        )
        self._save()
        return CompletedTask(task, artifact, result)

    def _fail(self, task: AgentTask, exc: Exception) -> None:
        task.status = "failed"
        task.error = f"{type(exc).__name__}: {exc}"[:1000]
        task.finished_at = utcnow()
        self.db.add(
            BuildEvent(
                job_id=self.job.id,
                agent=task.agent_type,
                phase="agent_error",
                level="error",
                message=f"{task.agent_type} 失败：{task.error}",
                payload={"task_key": task.task_key, "scope": task.scope},
            )
        )
        self._save()

    def run(
        self,
        task_key: str,
        agent: Agent,
        payload: dict[str, Any],
        *,
        dependencies: list[str] | None = None,
        input_artifacts: list[str] | None = None,
        priority: int = 50,
        scope: str = "course",
    ) -> CompletedTask:
        task = self._prepare(task_key, agent, payload, dependencies or [], priority, scope)
        cached = self._cached(task)
        if cached:
            return cached
        self._start(task)
        started = time.perf_counter()
        try:
            result = agent.execute(payload)
        except Exception as exc:
            self._fail(task, exc)
            raise
        return self._finish(
            task,
            result,
            input_artifacts or [],
            int((time.perf_counter() - started) * 1000),
        )

    def run_parallel(self, specs: list[dict[str, Any]]) -> list[CompletedTask]:
        """每个 Agent 在独立调用栈运行，结果由编排器串行落库。"""
        prepared: list[tuple[AgentTask, dict[str, Any]]] = []
        completed: list[CompletedTask] = []
        for spec in specs:
            task = self._prepare(
                spec["task_key"],
                spec["agent"],
                spec["payload"],
                spec.get("dependencies") or [],
                spec.get("priority", 50),
                spec.get("scope", "course"),
            )
            cached = self._cached(task)
            if cached:
                completed.append(cached)
                continue
            self._start(task)
            prepared.append((task, spec))
        if not prepared:
            return completed
        with ThreadPoolExecutor(
            max_workers=min(self.max_workers, len(prepared)),
            thread_name_prefix="agent",
        ) as pool:
            futures = {
                pool.submit(spec["agent"].execute, spec["payload"]): (task, spec, time.perf_counter())
                for task, spec in prepared
            }
            for future in as_completed(futures):
                task, spec, started = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    self._fail(task, exc)
                    raise
                completed.append(
                    self._finish(
                        task,
                        result,
                        spec.get("input_artifacts") or [],
                        int((time.perf_counter() - started) * 1000),
                    )
                )
        completed.sort(key=lambda item: item.task.task_key)
        return completed
