# -*- coding: utf-8 -*-
"""资源可用性：上传文件是否存在、网页链接是否可公开访问。"""
from __future__ import annotations

from pathlib import Path

from ..models.entities import Resource


def resource_available(resource: Resource | None) -> bool:
    if resource is None:
        return False
    if resource.load_status in {"missing", "blocked", "failed", "unavailable"}:
        return False
    if resource.license == "user-upload":
        try:
            path = Path(resource.url)
            return path.exists() and path.stat().st_size > 0
        except OSError:
            return False
    if resource.license == "preset-alt":
        return True
    if resource.license == "web":
        if not resource.url:
            return False
        if resource.url.startswith("offline://"):
            return True
        from .search import is_public_url

        return is_public_url(resource.url)
    # 预置课包和本地登记的媒体允许使用；许可证字段本身必须存在。
    return bool(resource.license) and resource.load_status not in {"missing", "blocked"}


def refresh_status(resource: Resource) -> str:
    if resource_available(resource):
        if resource.load_status in {"missing", "blocked", "failed", "unavailable"}:
            resource.load_status = "ok"
        return resource.load_status or "ok"
    if resource.license == "user-upload":
        resource.load_status = "missing"
    elif resource.license in {"web", "preset-alt"}:
        resource.load_status = "blocked"
    else:
        resource.load_status = "unavailable"
    return resource.load_status
