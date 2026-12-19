"""测试隔离：即使本地 .env 填了真实 key，也强制走离线路径，避免测试花钱/依赖网络。

数据库也使用独立的 data/test_app.db，测试运行会重置它，但不碰本地体验库 data/app.db。
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEST_DB = ROOT / "data" / "test_app.db"
# 每次 pytest 会话从干净测试库开始。
for suffix in ("", "-wal", "-shm"):
    try:
        Path(str(TEST_DB) + suffix).unlink()
    except FileNotFoundError:
        pass
os.environ["APP_DB_PATH"] = str(TEST_DB)

os.environ.setdefault("DEEPSEEK_API_KEY", "")
os.environ.setdefault("SEARCH_PROVIDER", "")
os.environ.setdefault("TAVILY_API_KEY", "")
os.environ.setdefault("BOCHA_API_KEY", "")
os.environ.setdefault("SERPER_API_KEY", "")
os.environ.setdefault("KEYLESS_SEARCH", "0")
os.environ.setdefault("OFFLINE_MODE", "1")
# Standard regression tests exercise lightweight deterministic paths. The
# specialist evaluation script opts into local neural model weights explicitly.
for key in ("VIDEO_FORMULA_MODEL", "VIDEO_FORMULA_DETECTOR", "VIDEO_CHART_MODEL"):
    os.environ.setdefault(key, "")
