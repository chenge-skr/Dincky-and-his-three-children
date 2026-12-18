# -*- coding: utf-8 -*-
"""轻量 SQLite 迁移工具。

只做向前、幂等的结构/数据迁移；新增表结构前仍需与队长确认并补充测试。
当前没有破坏性迁移，0001 仅记录基线版本。命令行：
    python -m app.core.migrations
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.engine import Engine

from .db import engine as default_engine

# (版本号, 按顺序执行的 SQL 列表)。版本号只追加，不修改已发布版本。
MIGRATIONS: list[tuple[str, list[str]]] = [
    ("0001_baseline", []),
    (
        "0002_content_review",
        [
            "ALTER TABLE courses ADD COLUMN content_version INTEGER DEFAULT 1",
            "ALTER TABLE courses ADD COLUMN content_frozen_at DATETIME",
            "ALTER TABLE questions ADD COLUMN review_status VARCHAR(16) DEFAULT 'approved'",
            "ALTER TABLE questions ADD COLUMN version INTEGER DEFAULT 1",
        ],
    ),
    (
        "0003_multiagent_control_plane",
        [
            "CREATE TABLE IF NOT EXISTS agent_tasks ("
            "id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES build_jobs(id), "
            "course_id INTEGER NOT NULL REFERENCES courses(id), task_key VARCHAR(96) NOT NULL, "
            "agent_type VARCHAR(48) NOT NULL, scope VARCHAR(128) DEFAULT 'course', "
            "status VARCHAR(16) DEFAULT 'waiting', priority INTEGER DEFAULT 50, "
            "dependencies JSON, input_fingerprint VARCHAR(64) DEFAULT '', attempt INTEGER DEFAULT 0, "
            "error TEXT DEFAULT '', started_at DATETIME, finished_at DATETIME, created_at DATETIME)",
            "CREATE INDEX IF NOT EXISTS ix_agent_tasks_job_id ON agent_tasks(job_id)",
            "CREATE INDEX IF NOT EXISTS ix_agent_tasks_course_id ON agent_tasks(course_id)",
            "CREATE INDEX IF NOT EXISTS ix_agent_tasks_task_key ON agent_tasks(task_key)",
            "CREATE INDEX IF NOT EXISTS ix_agent_tasks_status ON agent_tasks(status)",
            "CREATE INDEX IF NOT EXISTS ix_agent_tasks_agent_type ON agent_tasks(agent_type)",
            "CREATE INDEX IF NOT EXISTS ix_agent_tasks_input_fingerprint ON agent_tasks(input_fingerprint)",
            "CREATE TABLE IF NOT EXISTS agent_artifacts ("
            "id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES build_jobs(id), "
            "course_id INTEGER NOT NULL REFERENCES courses(id), "
            "task_id INTEGER NOT NULL REFERENCES agent_tasks(id), artifact_key VARCHAR(128) NOT NULL, "
            "artifact_type VARCHAR(48) NOT NULL, version INTEGER DEFAULT 1, payload JSON, "
            "confidence FLOAT DEFAULT 1.0, input_artifacts JSON, created_at DATETIME)",
            "CREATE INDEX IF NOT EXISTS ix_agent_artifacts_job_id ON agent_artifacts(job_id)",
            "CREATE INDEX IF NOT EXISTS ix_agent_artifacts_course_id ON agent_artifacts(course_id)",
            "CREATE INDEX IF NOT EXISTS ix_agent_artifacts_task_id ON agent_artifacts(task_id)",
            "CREATE INDEX IF NOT EXISTS ix_agent_artifacts_artifact_key ON agent_artifacts(artifact_key)",
            "CREATE INDEX IF NOT EXISTS ix_agent_artifacts_artifact_type ON agent_artifacts(artifact_type)",
        ],
    ),
    (
        "0004_learning_mode",
        [
            "ALTER TABLE courses ADD COLUMN learning_mode VARCHAR(16) DEFAULT 'source'",
            "UPDATE courses SET learning_mode='assist' WHERE EXISTS ("
            "SELECT 1 FROM cards WHERE cards.course_id = courses.id "
            "AND cards.type IN ('goal','lecture','summary','example') "
            "AND json_extract(cards.payload, '$.authored_by') = 'llm')",
        ],
    ),
    (
        "0005_user_feedback",
        [
            "CREATE TABLE IF NOT EXISTS feedback ("
            "id INTEGER PRIMARY KEY, client_id VARCHAR(64) NOT NULL, "
            "type VARCHAR(24) DEFAULT 'issue', rating INTEGER DEFAULT 0, "
            "content TEXT DEFAULT '', images JSON DEFAULT '[]', "
            "page VARCHAR(256) DEFAULT '', contact VARCHAR(128) DEFAULT '', "
            "status VARCHAR(24) DEFAULT 'pending', created_at DATETIME)",
            "CREATE INDEX IF NOT EXISTS ix_feedback_client_id ON feedback(client_id)",
            "CREATE INDEX IF NOT EXISTS ix_feedback_status ON feedback(status)",
        ],
    ),
]


def _skip_existing_column(conn, statement: str) -> bool:
    """create_all 已建出的新库不需要再执行 ADD COLUMN；旧库则补列。"""
    match = re.match(
        r"ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(\w+)",
        statement,
        flags=re.IGNORECASE,
    )
    if not match:
        return False
    table, column = match.group(1), match.group(2)
    table_exists = conn.execute(
        text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:name"),
        {"name": table},
    ).first()
    if not table_exists:
        return True
    columns = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return any(row[1] == column for row in columns)


def _skip_missing_update_table(conn, statement: str) -> bool:
    match = re.match(r"\s*UPDATE\s+(\w+)", statement, flags=re.IGNORECASE)
    if not match:
        return False
    table = match.group(1)
    return (
        conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:name"),
            {"name": table},
        ).first()
        is None
    )


def run_migrations(target: Engine | None = None) -> list[str]:
    """创建 schema_migrations 并应用尚未执行的版本，返回本次应用的版本。"""
    target = target or default_engine
    applied: list[str] = []
    with target.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
        )
        existing = {
            row[0]
            for row in conn.execute(text("SELECT version FROM schema_migrations"))
        }
        for version, statements in MIGRATIONS:
            if version in existing:
                continue
            for statement in statements:
                if _skip_existing_column(conn, statement):
                    continue
                if _skip_missing_update_table(conn, statement):
                    continue
                conn.execute(text(statement))
            conn.execute(
                text(
                    "INSERT INTO schema_migrations (version, applied_at) "
                    "VALUES (:version, :applied_at)"
                ),
                {
                    "version": version,
                    "applied_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            applied.append(version)
    return applied


if __name__ == "__main__":
    print("applied migrations:", run_migrations())
