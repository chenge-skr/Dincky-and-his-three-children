# -*- coding: utf-8 -*-
"""轻量 SQLite 迁移工具。

只做向前、幂等的结构/数据迁移；新增表结构前仍需与队长确认并补充测试。
当前没有破坏性迁移，0001 仅记录基线版本。命令行：
    python -m app.core.migrations
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.engine import Engine

from .db import engine as default_engine

# (版本号, 按顺序执行的 SQL 列表)。版本号只追加，不修改已发布版本。
MIGRATIONS: list[tuple[str, list[str]]] = [
    ("0001_baseline", []),
]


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
