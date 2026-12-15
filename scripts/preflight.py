# -*- coding: utf-8 -*-
"""上场前自检：服务、素材、依赖、数据库。"""
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
FAILS = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global FAILS
    if not ok:
        FAILS += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))


def main() -> int:
    try:
        api = httpx.get("http://127.0.0.1:8000/health", timeout=5).json()
        check("后端在线", api.get("status") == "ok")
    except Exception as exc:  # noqa: BLE001
        check("后端在线", False, str(exc))

    try:
        web = httpx.get("http://127.0.0.1:5173/", timeout=5)
        check("前端在线", web.status_code == 200)
    except Exception as exc:  # noqa: BLE001
        check("前端在线", False, str(exc))

    for rel in [
        "fixtures/preset-packs/probability-v1/pack.json",
        "fixtures/preset-packs/assembly-v1/pack.json",
        "fixtures/uploads/sample-syllabus.pdf",
        "apps/web/public/videos/probability-lecture.mp4",
        "apps/web/public/docs/lecture-p2.png",
        "apps/web/public/manifest.webmanifest",
        "apps/web/public/sw.js",
    ]:
        check(f"素材存在：{rel}", (ROOT / rel).exists())

    for mod in ["fastapi", "sqlalchemy", "pydantic", "sympy", "httpx"]:
        try:
            __import__(mod)
            check(f"依赖已装：{mod}", True)
        except Exception:  # noqa: BLE001
            check(f"依赖已装：{mod}", False)

    try:
        data = httpx.get("http://127.0.0.1:8000/packs", timeout=5).json()["packs"]
        check("课包可列出", len(data) >= 2, ",".join(p["id"] for p in data))
    except Exception as exc:  # noqa: BLE001
        check("课包可列出", False, str(exc))

    print(f"\n自检完成：失败 {FAILS} 项")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
