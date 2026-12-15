"""DeepSeek 适配层：没配 API key 时自动降级为预置回答，保证离线可演示。"""

import json
import os
import re

import httpx

from ..core import config as _config  # noqa: F401  确保 .env 先被加载

API_URL = "https://api.deepseek.com/chat/completions"
LAST_ERROR: str | None = None


def enabled() -> bool:
    if os.environ.get("OFFLINE_MODE", "").strip().lower() in ("1", "true", "yes", "on"):
        return False
    _config.refresh_env_file()
    return bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())


def chat(
    system: str,
    user: str,
    timeout: float = 25.0,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> str | None:
    """返回模型文本；任何异常都返回 None，由调用方降级。"""
    if os.environ.get("OFFLINE_MODE", "").strip().lower() in ("1", "true", "yes", "on"):
        return None
    _config.refresh_env_file()
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        return None
    global LAST_ERROR
    try:
        base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
        if max_tokens is None:
            try:
                max_tokens = int(os.environ.get("DEEPSEEK_MAX_TOKENS", "1400"))
            except ValueError:
                max_tokens = 1400
        body = {
            "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
            "max_tokens": max(300, min(max_tokens, 4000)),
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        trust_env = os.environ.get("LLM_TRUST_ENV", "").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
        res = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=body,
            timeout=timeout,
            trust_env=trust_env,
        )
        res.raise_for_status()
        data = res.json()
        LAST_ERROR = None
        return data["choices"][0]["message"]["content"].strip()
    except Exception as exc:  # noqa: BLE001
        LAST_ERROR = f"{type(exc).__name__}: {exc}"[:300]
        return None


def _loads(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except Exception:  # noqa: BLE001
            return None


def chat_json(system: str, user: str, timeout: float = 40.0, max_tokens: int | None = None):
    """结构化输出：返回 dict/list，失败返回 None（由调用方降级）。"""
    text = chat(
        system,
        user,
        timeout=timeout,
        json_mode=True,
        max_tokens=max_tokens,
    )
    if not text:
        return None
    return _loads(text)
