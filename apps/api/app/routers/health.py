import os

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..core.config import ROOT
from ..core.db import get_db
from ..services import metrics as metrics_service

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok", "service": "ai-learning-api", "version": "0.1.0"}


@router.get("/health/config")
def config_status():
    """不暴露 key 本身，只告诉前端/命令行：模型与搜索配好了没有。"""
    from ..services import llm
    from ..services.search import get_provider

    provider = get_provider()
    names = [p.name for p in getattr(provider, "providers", [provider])]
    offline_mode = os.environ.get("OFFLINE_MODE", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    return {
        "deepseek_enabled": llm.enabled(),
        "deepseek_model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        "search_provider": provider.name,
        "search_chain": names,
        "search_online": any(item != "offline" for item in names),
        "keyless_search": os.environ.get("KEYLESS_SEARCH", "1").strip().lower()
        not in ("0", "false", "off"),
        "offline_mode": offline_mode,
        "env_files": [
            str(p) for p in (ROOT / ".env", ROOT / "apps" / "api" / ".env") if p.exists()
        ],
    }


@router.get("/metrics")
@router.get("/health/metrics")
def metrics_snapshot(db: Session = Depends(get_db)):
    """运行/评测指标（不暴露 key 与用户文件内容）。"""
    return metrics_service.snapshot(db)
