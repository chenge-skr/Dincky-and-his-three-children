"""全局路径与运行配置。"""

import os
from pathlib import Path

# apps/api/app/core/config.py -> 工作区根目录
ROOT = Path(__file__).resolve().parents[4]
DATA_DIR = ROOT / "data"
FIXTURES = ROOT / "fixtures" / "preset-packs"
# 测试可通过 APP_DB_PATH 指向独立数据库，避免污染本地体验/演示数据。
_db_override = os.environ.get("APP_DB_PATH", "").strip()
DB_PATH = Path(_db_override) if _db_override else DATA_DIR / "app.db"

DATA_DIR.mkdir(parents=True, exist_ok=True)
if DB_PATH.parent != DATA_DIR:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def load_env_file(path: Path) -> None:
    """读取简单的 KEY=VALUE 文件；不覆盖进程里已经设置的变量。"""
    if not path.exists():
        return
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and value and key not in os.environ:
                os.environ[key] = value
    except Exception:  # noqa: BLE001
        pass


# 两个常见位置都支持：项目根目录 .env 优先，其次是 apps/api/.env
load_env_file(ROOT / ".env")
load_env_file(ROOT / "apps" / "api" / ".env")
