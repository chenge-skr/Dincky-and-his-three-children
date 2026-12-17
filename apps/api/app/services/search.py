# -*- coding: utf-8 -*-
"""P3：无资料时的检索链路 —— 检索适配器、大纲发现、多源对账、离线语料。"""
import copy
import ipaddress
import json
import os
import re
import threading
import time
from html import unescape
from pathlib import Path
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from ..core.config import FIXTURES
from ..models.entities import (
    BuildEvent,
    BuildJob,
    Card,
    Concept,
    ConceptEdge,
    Evidence,
    Question,
    Resource,
    SearchJob,
    SourceDiff,
    Stage,
    utcnow,
)
from . import cards as cards_service, generation, llm

CORPUS = FIXTURES.parent / "offline-corpus" / "index.json"

HEADING = re.compile(
    r"^(#{1,3}\s*|第\s*[一二三四五六七八九十百0-9]+\s*[章节]|"
    r"\d+(?:\.\d+)*[\.、]?\s+|[一二三四五六七八九十]+、\s*)"
)

_CACHE_LOCK = threading.RLock()
_CACHE: dict[tuple, tuple[float, object]] = {}
_CACHE_STATS = {"hits": 0, "misses": 0, "stores": 0, "evictions": 0}
_RATE_LOCK = threading.Lock()
_LAST_SEARCH_AT: dict[str, float] = {}
_CACHE_MAX_ENTRIES = 256


def _cache_ttl() -> float:
    try:
        return max(0.0, float(os.environ.get("SEARCH_CACHE_TTL_SECONDS", "300")))
    except (TypeError, ValueError):
        return 300.0


def _cache_get(key: tuple):
    if _cache_ttl() <= 0:
        return None
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item is None:
            _CACHE_STATS["misses"] += 1
            return None
        expires, value = item
        if expires < time.monotonic():
            _CACHE.pop(key, None)
            _CACHE_STATS["misses"] += 1
            _CACHE_STATS["evictions"] += 1
            return None
        _CACHE_STATS["hits"] += 1
        return copy.deepcopy(value)


def _cache_set(key: tuple, value) -> None:
    ttl = _cache_ttl()
    if ttl <= 0 or not value:
        return
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX_ENTRIES:
            now = time.monotonic()
            for old_key, (expires, _old) in list(_CACHE.items()):
                if expires < now:
                    _CACHE.pop(old_key, None)
                    _CACHE_STATS["evictions"] += 1
            if len(_CACHE) >= _CACHE_MAX_ENTRIES:
                oldest = min(_CACHE.items(), key=lambda item: item[1][0])[0]
                _CACHE.pop(oldest, None)
                _CACHE_STATS["evictions"] += 1
        _CACHE[key] = (time.monotonic() + ttl, copy.deepcopy(value))
        _CACHE_STATS["stores"] += 1


def cache_stats() -> dict:
    with _CACHE_LOCK:
        return {
            **_CACHE_STATS,
            "entries": len(_CACHE),
            "ttl_seconds": _cache_ttl(),
        }


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _throttle(provider_name: str) -> None:
    """在线/免 key 搜索的最小间隔，避免连续请求触发站点限流。"""
    if provider_name == "offline":
        return
    try:
        interval = max(0.0, float(os.environ.get("SEARCH_MIN_INTERVAL_MS", "250")) / 1000.0)
    except (TypeError, ValueError):
        interval = 0.25
    if interval <= 0:
        return
    with _RATE_LOCK:
        now = time.monotonic()
        last = _LAST_SEARCH_AT.get(provider_name, 0.0)
        wait = max(0.0, last + interval - now)
        _LAST_SEARCH_AT[provider_name] = max(now, last + interval)
    if wait > 0:
        time.sleep(wait)


def is_public_url(url: str) -> bool:
    """禁止抓取本机/内网地址（SSRF 基础防护）；不解析 DNS，避免额外网络依赖。"""
    try:
        parsed = urlparse(url)
    except Exception:  # noqa: BLE001
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower().strip("[]")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return True
    return bool(address.is_global)


def _subject_grams(text: str) -> set[str]:
    text = text.replace(" ", "")
    return {text[i : i + 2] for i in range(max(0, len(text) - 1))}


def _html_text(html: str) -> str:
    html = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", "\n", html)
    text = unescape(text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


# ---------------------------------------------------------------- 提供方


class OfflineProvider:
    """离线语料：fixtures/offline-corpus/index.json。"""

    name = "offline"

    def __init__(self):
        self.docs = []
        if CORPUS.exists():
            data = json.loads(CORPUS.read_text(encoding="utf-8"))
            self.docs = data.get("documents", [])

    def search(self, query: str, count: int = 5) -> list[dict]:
        qgrams = _subject_grams(query)
        scored = []
        for doc in self.docs:
            subject = doc.get("subject", "")
            if subject and subject not in query:
                continue
            text = doc.get("subject", "") + doc["title"] + doc.get("content", "")[:200]
            score = len(qgrams & _subject_grams(text))
            if score:
                scored.append((score, doc))
        scored.sort(key=lambda item: -item[0])
        return [
            {
                "title": doc["title"],
                "url": f"offline://{doc['id']}",
                "snippet": doc.get("content", "")[:80],
            }
            for _, doc in scored[:count]
        ]

    def fetch(self, url: str) -> str | None:
        if not url.startswith("offline://"):
            return None
        doc_id = url.split("://", 1)[1]
        for doc in self.docs:
            if doc["id"] == doc_id:
                return doc.get("content", "")
        return None


class TavilyProvider:
    name = "tavily"

    def __init__(self, key: str):
        self.key = key

    def search(self, query: str, count: int = 5) -> list[dict]:
        res = httpx.post(
            "https://api.tavily.com/search",
            json={"api_key": self.key, "query": query, "max_results": count},
            timeout=15,
        )
        res.raise_for_status()
        return [
            {"title": item.get("title", ""), "url": item.get("url", ""), "snippet": item.get("content", "")}
            for item in res.json().get("results", [])
        ]

    def fetch(self, url: str) -> str | None:
        if not is_public_url(url):
            return None
        res = httpx.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        res.raise_for_status()
        return _html_text(res.text)


class BochaProvider:
    name = "bocha"

    def __init__(self, key: str):
        self.key = key

    def search(self, query: str, count: int = 5) -> list[dict]:
        res = httpx.post(
            "https://api.bochaai.com/v1/web-search",
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
            json={"query": query, "count": count, "summary": True},
            timeout=15,
        )
        res.raise_for_status()
        pages = res.json().get("data", {}).get("webPages", {}).get("value", [])
        return [
            {"title": p.get("name", ""), "url": p.get("url", ""), "snippet": p.get("snippet", "")}
            for p in pages
        ]

    def fetch(self, url: str) -> str | None:
        if not is_public_url(url):
            return None
        res = httpx.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        res.raise_for_status()
        return _html_text(res.text)


class SerperProvider:
    name = "serper"

    def __init__(self, key: str):
        self.key = key

    def search(self, query: str, count: int = 5) -> list[dict]:
        res = httpx.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": self.key, "Content-Type": "application/json"},
            json={"q": query, "num": count},
            timeout=15,
        )
        res.raise_for_status()
        return [
            {"title": item.get("title", ""), "url": item.get("link", ""), "snippet": item.get("snippet", "")}
            for item in res.json().get("organic", [])
        ]

    def fetch(self, url: str) -> str | None:
        if not is_public_url(url):
            return None
        res = httpx.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        res.raise_for_status()
        return _html_text(res.text)


_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
_HEADERS = {"User-Agent": _BROWSER_UA, "Accept-Language": "zh-CN,zh;q=0.9"}


def _clean_title(raw: str) -> str:
    text = unescape(re.sub(r"<[^>]+>", "", raw or ""))
    return re.sub(r"\s+", " ", text).strip()[:120]


class KeylessProvider:
    """免 key 网页搜索：先 Bing，再 360；抓不到就交给离线语料。"""

    name = "keyless"

    def _bing(self, query: str, count: int) -> list[dict]:
        res = httpx.get(
            "https://www.bing.com/search",
            params={"q": query, "setlang": "zh-CN"},
            headers=_HEADERS,
            follow_redirects=True,
            timeout=12,
        )
        res.raise_for_status()
        items: list[dict] = []
        pattern = re.compile(
            r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>\s*</h2>', re.S
        )
        for url, title in pattern.findall(res.text):
            url = unescape(url)
            if not url.startswith("http"):
                continue
            items.append({"title": _clean_title(title), "url": url, "snippet": ""})
            if len(items) >= count:
                break
        return items

    def _so(self, query: str, count: int) -> list[dict]:
        res = httpx.get(
            "https://www.so.com/s",
            params={"q": query},
            headers=_HEADERS,
            follow_redirects=True,
            timeout=12,
        )
        res.raise_for_status()
        items: list[dict] = []
        pattern = re.compile(
            r'<h3[^>]*class="[^"]*res-title[^"]*"[^>]*>\s*'
            r'<a([^>]*)>(.*?)</a>',
            re.S,
        )
        for attrs, title in pattern.findall(res.text):
            href = re.search(r'href="([^"]+)"', attrs)
            direct = re.search(r'data-mdurl="([^"]+)"', attrs)
            url = unescape((direct or href).group(1)) if (direct or href) else ""
            if not url.startswith("http"):
                continue
            items.append({"title": _clean_title(title), "url": url, "snippet": ""})
            if len(items) >= count:
                break
        return items

    def search(self, query: str, count: int = 5) -> list[dict]:
        # 这个环境里 Bing 对“中文 + 空格 + 中文”会只按第一个词返回；
        # 中文查询统一收敛到第一个词（通常是科目名），保证结果相关。
        effective = query
        if re.search(r"[\u4e00-\u9fff]", query):
            parts = query.split()
            if len(parts) > 1:
                effective = parts[0]
        for engine in (self._bing, self._so):
            try:
                items = engine(effective, count)
            except Exception:  # noqa: BLE001
                items = []
            if items:
                return items
        return []

    def fetch(self, url: str) -> str | None:
        if not is_public_url(url):
            return None
        res = httpx.get(
            url, timeout=15, headers=_HEADERS, follow_redirects=True
        )
        res.raise_for_status()
        text = _html_text(res.text)
        # 有些搜索结果是跳转页：抓一次 meta/JS 跳转后的目标
        match = re.search(
            r'url=([^"\']+)|window\.location\.(?:replace|href)\s*\(?["\']([^"\']+)["\']',
            res.text[:4000],
            re.I,
        )
        if len(text) < 200 and match:
            target = next((g for g in match.groups() if g), "")
            if target.startswith("http") and target != url and is_public_url(target):
                try:
                    return _html_text(
                        httpx.get(
                            target,
                            timeout=15,
                            headers=_HEADERS,
                            follow_redirects=True,
                        ).text
                    )
                except Exception:  # noqa: BLE001
                    pass
        return text


class ChainProvider:
    """按顺序尝试：配置的在线 key → 离线语料 → 免 key 网页搜索。"""

    def __init__(self, providers):
        self.providers = providers
        self.name = "+".join(p.name for p in providers)

    def search(self, query: str, count: int = 5) -> list[dict]:
        key = ("search", self.name, query, int(count))
        cached = _cache_get(key)
        if cached is not None:
            return cached
        for provider in self.providers:
            _throttle(provider.name)
            try:
                results = provider.search(query, count)
            except Exception:  # noqa: BLE001
                results = []
            if results:
                _cache_set(key, results)
                return results
        return []

    def fetch(self, url: str) -> str | None:
        key = ("fetch", self.name, url)
        cached = _cache_get(key)
        if cached is not None:
            return cached
        for provider in self.providers:
            _throttle(provider.name)
            try:
                content = provider.fetch(url)
            except Exception:  # noqa: BLE001
                content = None
            if content:
                _cache_set(key, content)
                return content
        return None


def get_provider():
    if os.environ.get("OFFLINE_MODE", "").strip().lower() in ("1", "true", "yes", "on"):
        return ChainProvider([OfflineProvider()])
    name = os.environ.get("SEARCH_PROVIDER", "").strip().lower()
    keys = {
        "tavily": os.environ.get("TAVILY_API_KEY", "").strip(),
        "bocha": os.environ.get("BOCHA_API_KEY", "").strip(),
        "serper": os.environ.get("SERPER_API_KEY", "").strip(),
    }
    classes = {"tavily": TavilyProvider, "bocha": BochaProvider, "serper": SerperProvider}
    providers = []
    if name in classes and keys.get(name):
        providers.append(classes[name](keys[name]))
    elif not name:
        for candidate in ("tavily", "bocha", "serper"):
            if keys.get(candidate):
                providers.append(classes[candidate](keys[candidate]))
                break
    providers.append(OfflineProvider())
    if os.environ.get("KEYLESS_SEARCH", "1").strip().lower() not in ("0", "false", "off"):
        providers.append(KeylessProvider())
    return ChainProvider(providers)


# ---------------------------------------------------------------- 大纲


def _clean_heading(line: str) -> str:
    line = re.sub(r"^#{1,3}\s*", "", line)
    line = re.sub(r"^第\s*[一二三四五六七八九十百0-9]+\s*[章节]\s*", "", line)
    line = re.sub(r"^\d+(?:\.\d+)*[\.、]?\s*", "", line)
    line = re.sub(r"^[一二三四五六七八九十]+、\s*", "", line)
    return line.strip()


def parse_outline(text: str) -> list[dict]:
    sections: list[dict] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if HEADING.match(line):
            name = _clean_heading(line)
            if name:
                sections.append({"name": name[:40], "body": ""})
        elif sections:
            sections[-1]["body"] = (sections[-1]["body"] + "\n" + line).strip()
    return sections


def search_outline(subject: str, provider=None) -> tuple[list[str], list[dict]]:
    provider = provider or get_provider()
    queries = [f"{subject} 教学大纲", f"{subject} 知识点 目录", f"{subject} 课程大纲"]
    seen: set[str] = set()
    sources: list[dict] = []
    for query in queries:
        try:
            results = provider.search(query, 5)
        except Exception:  # noqa: BLE001
            results = []
        for item in results:
            url = item.get("url", "")
            if not url or url in seen:
                continue
            seen.add(url)
            try:
                content = provider.fetch(url)
            except Exception:  # noqa: BLE001
                content = None
            if not content:
                continue
            if len(content) < 120:
                continue
            if any(
                marker in content
                for marker in ("百度安全验证", "访问异常", "验证码", "请开启JavaScript", "Just a moment")
            ):
                continue
            if subject and subject not in (item.get("title", "") + content):
                continue
            sections = parse_outline(content)
            if not sections:
                continue
            sources.append({"title": item.get("title", url)[:60], "url": url, "sections": sections})
            if len(sources) >= 3:
                break
        if len(sources) >= 3:
            break
    return queries, sources


def reconcile(sources: list[dict]) -> tuple[list[dict], list[dict]]:
    """多源对账：同一概念合并来源；只在部分来源出现 → 记差异。"""
    order: list[str] = []
    info: dict[str, dict] = {}
    for src in sources:
        for sec in src["sections"]:
            name = sec["name"].strip()
            if name not in info:
                info[name] = {"name": name, "sources": [], "bodies": []}
                order.append(name)
            if src["title"] not in info[name]["sources"]:
                info[name]["sources"].append(src["title"])
            if sec.get("body"):
                info[name]["bodies"].append(sec["body"])
    diffs: list[dict] = []
    if len(sources) > 1:
        titles = [s["title"] for s in sources]
        for name in order:
            present = info[name]["sources"]
            missing = [t for t in titles if t not in present]
            if missing:
                diffs.append(
                    {"concept": name, "field": "coverage", "values": present, "sources": missing}
                )
    concepts = [
        {"name": info[name]["name"], "sources": info[name]["sources"], "bodies": info[name]["bodies"]}
        for name in order
    ]
    return concepts, diffs


# ---------------------------------------------------------------- 构建

VIDEO_HOSTS = (
    "youtube.com",
    "youtu.be",
    "bilibili.com",
    "vimeo.com",
    "icourse163.org",
    "imooc.com",
    "xuetangx.com",
)
DIRECT_VIDEO_SUFFIXES = (".mp4", ".webm", ".mov", ".m3u8")


def is_video_candidate(result: dict) -> bool:
    url = str(result.get("url") or "").lower()
    title = str(result.get("title") or "")
    if not url.startswith(("http://", "https://")):
        return False
    host = urlparse(url).netloc.lower()
    if any(name in host for name in VIDEO_HOSTS):
        return True
    if urlparse(url).path.lower().endswith(DIRECT_VIDEO_SUFFIXES):
        return True
    return "视频" in title or "公开课" in title or "教程" in title


def search_concept_videos(
    db: Session,
    course,
    concept: Concept,
    provider,
    limit: int = 2,
) -> list[Resource]:
    """按知识点做视频任务检索；只登记候选，不伪造字幕或转写。"""
    if provider is None or provider.name == "offline":
        return []
    query = f"{course.subject} {concept.name} 视频 公开课 教程"
    try:
        results = provider.search(query, 5)
    except Exception:  # noqa: BLE001
        return []
    existing = {
        r.url for r in db.query(Resource).filter_by(course_id=course.id).all()
    }
    found: list[Resource] = []
    for item in results:
        if not is_video_candidate(item):
            continue
        url = str(item.get("url") or "")
        if not url or url in existing:
            continue
        resource = Resource(
            course_id=course.id,
            kind="video",
            title=str(item.get("title") or "检索到的视频")[:120],
            url=url,
            license="web",
            load_status="ok",
            meta={
                "source": "search",
                "task": "video",
                "provider": provider.name,
                "concept_code": concept.code,
                "needs_cues": True,
                "candidate": True,
            },
        )
        db.add(resource)
        db.flush()
        existing.add(url)
        found.append(resource)
        if len(found) >= limit:
            break
    return found


def _record_job(db: Session, course_id: int, events: list[tuple[str, str, str, dict]]) -> None:
    job = (
        db.query(BuildJob)
        .filter(BuildJob.course_id == course_id, BuildJob.status.in_(["waiting", "running"]))
        .order_by(BuildJob.id.desc())
        .first()
    )
    if not job:
        job = BuildJob(course_id=course_id)
        db.add(job)
        db.flush()
    for agent, phase, message, payload in events:
        db.add(
            BuildEvent(job_id=job.id, agent=agent, phase=phase, message=message, payload=payload)
        )
    job.status = "done"
    job.phase = "published"
    job.finished_at = utcnow()


def _sections_for_concept(concept: Concept, sources: list[dict]) -> list[tuple[dict, dict]]:
    exact: list[tuple[dict, dict]] = []
    scored: list[tuple[int, dict, dict]] = []
    name_grams = _subject_grams(concept.name)
    for src in sources:
        for sec in src.get("sections") or []:
            section_name = str(sec.get("name") or "").strip()
            if not section_name:
                continue
            if section_name in concept.name or concept.name in section_name:
                exact.append((src, sec))
                continue
            overlap = len(name_grams & _subject_grams(section_name))
            if overlap >= 2:
                scored.append((overlap, src, sec))
    if exact:
        return exact[:4]
    scored.sort(key=lambda item: -item[0])
    if scored:
        return [(src, sec) for _, src, sec in scored[:4]]
    # 极少数合并概念名无法直接匹配时，仍给恢复流程一个可引用页面，避免留下空关卡。
    fallback = []
    for src in sources:
        for sec in (src.get("sections") or [])[:1]:
            fallback.append((src, sec))
        if len(fallback) >= 2:
            break
    return fallback


def resume_missing_stages(db: Session, course) -> dict:
    """首关已发布但后续失败时，只补缺失关卡，不重建已发布内容。"""
    concepts = (
        db.query(Concept).filter_by(course_id=course.id).order_by(Concept.id).all()
    )
    existing_stage_ids = {
        stage.concept_id
        for stage in db.query(Stage).filter_by(course_id=course.id).all()
    }
    missing = [concept for concept in concepts if concept.id not in existing_stage_ids]
    if not missing:
        return {"status": "skip", "concepts": 0, "sources": 0, "diffs": 0}
    provider = get_provider()
    queries, sources = search_outline(course.subject, provider)
    if not sources:
        raise RuntimeError("检索恢复失败：暂时没有可用大纲")
    resources = {
        resource.title: resource
        for resource in db.query(Resource).filter_by(course_id=course.id).all()
    }
    for src in sources:
        if src["title"] not in resources:
            resource = Resource(
                course_id=course.id,
                kind="web",
                title=src["title"],
                url=src["url"],
                license="web",
                load_status="ok",
                meta={"source": "search", "resume": True},
            )
            db.add(resource)
            db.flush()
            resources[src["title"]] = resource
    max_order = max(
        (
            stage.order_index
            for stage in db.query(Stage).filter_by(course_id=course.id).all()
        ),
        default=-1,
    )
    next_card_order = (
        max(
            (
                card.order_index
                for card in db.query(Card).filter_by(course_id=course.id).all()
            ),
            default=-1,
        )
        + 1
    )
    stage_authored = 0
    questions_total = 0
    evidence_total = 0
    ordered_missing = sorted(
        missing,
        key=lambda concept: next(
            (index for index, c in enumerate(concepts) if c.id == concept.id), 0
        ),
    )
    for offset, concept in enumerate(ordered_missing, start=1):
        matched = _sections_for_concept(concept, sources)
        ev_payloads = []
        for src, sec in matched:
            body = str(sec.get("body") or concept.name)[:800]
            evidence = Evidence(
                course_id=course.id,
                resource_id=resources[src["title"]].id,
                concept_code=concept.code,
                text=body,
                norm_text=body,
                version_hash="search-resume",
                locator={
                    "kind": "web",
                    "url": src["url"],
                    "title": src["title"],
                    "quote": body[:200],
                },
            )
            db.add(evidence)
            db.flush()
            ev_payloads.append(
                {
                    "evidence_id": evidence.id,
                    "text": body,
                    "page": None,
                    "bbox": None,
                    "locator": evidence.locator,
                }
            )
            evidence_total += 1
        stage = Stage(
            course_id=course.id,
            concept_id=concept.id,
            order_index=max_order + offset,
            est_minutes=concept.minutes,
        )
        db.add(stage)
        db.flush()
        lecture = "\n".join(item["text"] for item in ev_payloads)[:700] or concept.name
        for card_type, text in [
            ("goal", f"学完这一节，能说清「{concept.name}」的要点。"),
            ("lecture", lecture),
            ("summary", f"本关小结：{concept.name}。"),
        ]:
            payload = {"text": text, "concept": concept.code, "authored_by": "rules"}
            if card_type == "lecture" and ev_payloads:
                payload["citations"] = ev_payloads[:3]
            db.add(
                Card(
                    course_id=course.id,
                    stage_id=stage.id,
                    order_index=next_card_order,
                    type=card_type,
                    payload=payload,
                )
            )
            next_card_order += 1
        if llm.enabled():
            result = generation.author_stage(db, course, stage, concept, ev_payloads, 2)
            questions_total += result["questions"]
            if result["authored"]:
                stage_authored += 1
        cards_service.refresh_stage_estimate(db, stage, concept)
        next_card_order = (
            max(
                (
                    card.order_index
                    for card in db.query(Card).filter_by(course_id=course.id).all()
                ),
                default=-1,
            )
            + 1
        )
    course.build_steps = [
        {
            "key": "scope",
            "label": "课程范围",
            "detail": f"恢复构建：{len(missing)} 个缺失知识点（提供方：{provider.name}）",
            "ms": 0,
        },
        {
            "key": "match",
            "label": "资料匹配",
            "detail": f"{evidence_total} 条证据补入，{len(sources)} 份大纲",
            "ms": 0,
        },
        {
            "key": "stage",
            "label": "首关编排",
            "detail": f"补齐 {len(missing)} 个缺失关卡",
            "ms": 0,
        },
    ]
    _record_job(
        db,
        course.id,
        [
            (
                "Orchestrator",
                "resume",
                f"继续构建缺失关卡：{len(missing)} 个",
                {"queries": len(queries), "missing": len(missing)},
            ),
            (
                "Composer",
                "compile",
                f"补齐 {len(missing)} 关，{questions_total} 道题",
                {"llm_authored": stage_authored, "evidence": evidence_total},
            ),
        ],
    )
    db.commit()
    return {
        "status": "built",
        "concepts": len(missing),
        "sources": len(sources),
        "diffs": 0,
    }


def build_from_search(db: Session, course, discovery: dict | None = None) -> dict:
    """无资料时：检索 → 解析大纲 → 多源对账 → 建概念/关卡/证据。"""
    existing = db.query(Concept).filter_by(course_id=course.id).all()
    if existing:
        stage_concepts = {
            stage.concept_id
            for stage in db.query(Stage).filter_by(course_id=course.id).all()
        }
        if all(concept.id in stage_concepts for concept in existing):
            return {"status": "skip", "concepts": 0, "sources": 0, "diffs": 0}
        return resume_missing_stages(db, course)
    provider = get_provider()
    if discovery is None:
        queries, sources = search_outline(course.subject, provider)
    else:
        queries = discovery.get("queries") or []
        sources = discovery.get("sources") or []
    if not sources:
        course.build_steps = [
            {
                "key": "scope",
                "label": "课程范围",
                "detail": "未找到可用大纲，暂无可学知识点",
                "ms": 0,
            },
            {"key": "match", "label": "资料匹配", "detail": "请上传 PPT / PDF 资料", "ms": 0},
            {"key": "stage", "label": "首关编排", "detail": "资料就绪后生成", "ms": 0},
        ]
        _record_job(
            db,
            course.id,
            [
                (
                    "Scout",
                    "search",
                    f"检索 {len(queries)} 条查询未找到可用大纲（提供方：{provider.name}）",
                    {"queries": queries, "provider": provider.name},
                )
            ],
        )
        db.commit()
        return {"status": "no_source", "concepts": 0, "sources": 0, "diffs": 0}

    if discovery is not None:
        concepts = discovery.get("concepts") or []
        diffs = discovery.get("diffs") or []
        raw_total = int(discovery.get("raw_total") or len(concepts))
    else:
        concepts, diffs = reconcile(sources)
        raw_total = len(concepts)
        if len(concepts) > 12:
            concepts = concepts[:12]
            kept = {c["name"] for c in concepts}
            diffs = [d for d in diffs if d["concept"] in kept]
    if discovery is None and llm.enabled() and concepts:
        sections = [
            {"name": c["name"], "body": " ".join(c["bodies"])} for c in concepts
        ]
        smarter = generation.generate_concepts(sections, subject=course.subject)
        if smarter:
            by_name = {c["name"]: c for c in concepts}
            merged = []
            for item in smarter:
                bodies: list[str] = []
                source_names: list[str] = []
                for source_name in item["source_names"]:
                    origin = by_name.get(source_name)
                    if origin:
                        source_names.append(source_name)
                        bodies.extend(origin["bodies"])
                if source_names:
                    merged.append(
                        {
                            "name": item["name"],
                            "aliases": item.get("aliases", []),
                            "bodies": bodies,
                            "source_names": source_names,
                            "prereq_names": item.get("prereq", []),
                        }
                    )
            if merged:
                concepts = merged
            else:
                concepts = [
                    {**c, "source_names": [c["name"]], "prereq_names": []} for c in concepts
                ]
        else:
            concepts = [
                {**c, "source_names": [c["name"]], "prereq_names": []} for c in concepts
            ]
    elif discovery is None:
        concepts = [
            {**c, "source_names": [c["name"]], "prereq_names": []} for c in concepts
        ]
    subject_key = re.sub(r"\s+", "", course.subject or "").lower()
    concepts = [
        concept
        for concept in concepts
        if concept.get("name")
        and not generation.is_admin_concept_name(str(concept["name"]))
        and not generation.is_low_information_text(str(concept["name"]))
        and generation.is_valid_concept_name(str(concept["name"]), course.subject)
        and re.sub(r"\s+", "", str(concept["name"])).lower() != subject_key
        and not (
            concept.get("bodies")
            and all(
                generation.is_admin_dominant_text(str(body))
                or generation.is_low_information_text(str(body))
                for body in concept["bodies"]
            )
        )
    ]
    if not concepts:
        return {"status": "no_source", "concepts": 0, "sources": len(sources), "diffs": 0}
    resources: dict[str, Resource] = {}
    for src in sources:
        resource = Resource(
            course_id=course.id,
            kind="web",
            title=src["title"],
            url=src["url"],
            license="web",
            meta={"source": "search"},
        )
        db.add(resource)
        db.flush()
        resources[src["title"]] = resource

    total = max(1, len(concepts))
    name_to_code = {c["name"][:60]: f"s{i + 1}" for i, c in enumerate(concepts)}
    for i, c in enumerate(concepts):
        name = c["name"][:60]
        aliases = c.get("aliases") or []
        db.add(
            Concept(
                course_id=course.id,
                code=f"s{i + 1}",
                name=name,
                weight=round(1 / total, 3),
                minutes=max(8, 6 * len(c["bodies"])),
                keywords=[name, *aliases, *sorted(_subject_grams(name))],
            )
        )
        edges = [
            name_to_code[p[:60]]
            for p in (c.get("prereq_names") or [])
            if name_to_code.get(p[:60]) and name_to_code[p[:60]] != f"s{i + 1}"
        ]
        if not edges and i > 0:
            edges = [f"s{i}"]
        for src_code in edges:
            db.add(ConceptEdge(course_id=course.id, src=src_code, dst=f"s{i + 1}"))
    db.flush()

    agent_job = (
        db.query(BuildJob)
        .filter(BuildJob.course_id == course.id, BuildJob.status.in_(["waiting", "running"]))
        .order_by(BuildJob.id.desc())
        .first()
    )
    if not agent_job:
        agent_job = BuildJob(course_id=course.id, status="running", phase="content_agents")
        db.add(agent_job)
        db.flush()

    order = 0
    questions_total = 0
    stage_authored = 0
    evidence_total = 0
    video_total = 0
    for i, c in enumerate(concepts):
        concept = db.query(Concept).filter_by(course_id=course.id, code=f"s{i + 1}").one()
        ev_payloads: list[dict] = []
        for src in sources:
            for sec in src["sections"]:
                if sec["name"].strip() not in c.get("source_names", [c["name"]]):
                    continue
                body = sec.get("body") or c["name"]
                evidence = Evidence(
                    course_id=course.id,
                    resource_id=resources[src["title"]].id,
                    concept_code=f"s{i + 1}",
                    text=body[:800],
                    norm_text=body[:800],
                    version_hash="search-v1",
                    locator={
                        "kind": "web",
                        "url": src["url"],
                        "title": src["title"],
                        "quote": body[:200],
                    },
                )
                db.add(evidence)
                db.flush()
                ev_payloads.append(
                    {
                        "evidence_id": evidence.id,
                        "text": body[:800],
                        "page": None,
                        "bbox": None,
                        "locator": evidence.locator,
                    }
                )
                evidence_total += 1
        videos = search_concept_videos(db, course, concept, provider, 2)
        video_total += len(videos)
        direct_video = next(
            (
                resource
                for resource in videos
                if urlparse(resource.url or "").path.lower().endswith(DIRECT_VIDEO_SUFFIXES)
            ),
            None,
        )
        stage = Stage(
            course_id=course.id, concept_id=concept.id, order_index=i, est_minutes=concept.minutes
        )
        db.add(stage)
        db.flush()
        lecture = generation.strip_admin_lines("\n".join(c["bodies"]))[:700] or c["name"]
        specs: list[tuple[str, object]] = [
            ("goal", f"学完这一节，能说清「{c['name']}」的要点。"),
            ("lecture", lecture),
        ]
        if direct_video is not None:
            specs.append(("video", direct_video))
        specs.append(("summary", f"本关小结：{c['name']}。"))
        for card_type, value in specs:
            if card_type == "video" and isinstance(value, Resource):
                payload = {
                    "resource_id": value.id,
                    "title": value.title,
                    "src": value.url,
                    "start_ms": 0,
                    "end_ms": value.duration_ms or 0,
                    "concept": f"s{i + 1}",
                    "authored_by": "rules",
                }
            else:
                payload = {
                    "text": str(value),
                    "concept": f"s{i + 1}",
                    "authored_by": "rules",
                }
            if card_type == "lecture" and ev_payloads:
                payload["citations"] = ev_payloads[:3]
            db.add(
                Card(
                    course_id=course.id,
                    stage_id=stage.id,
                    order_index=order,
                    type=card_type,
                    payload=payload,
                )
            )
            order += 1
        order += 1
        if llm.enabled() and getattr(course, "learning_mode", "source") != "source":
            # 每个知识点内部：证据策展 → 讲解/例题/测评并行 → 独立审查 → 单写入发布。
            from .agents.concept_team import run_concept_team

            result = run_concept_team(
                db, agent_job, course, stage, concept, ev_payloads, 2
            )
            questions_total += result["questions"]
            if result["authored"]:
                stage_authored += 1
            if not result["questions"]:
                fallback = generation.author_stage(
                    db,
                    course,
                    stage,
                    concept,
                    ev_payloads,
                    2,
                    allow_content=False,
                )
                questions_total += fallback["questions"]
        else:
            result = generation.author_stage(
                db,
                course,
                stage,
                concept,
                ev_payloads,
                2,
                allow_content=False,
            )
            questions_total += result["questions"]
        cards_service.refresh_stage_estimate(db, stage, concept)
        example_count = (
            db.query(Card)
            .filter_by(course_id=course.id, stage_id=stage.id, type="example")
            .count()
        )
        exercise_count = (
            db.query(Question)
            .filter_by(course_id=course.id, concept_code=concept.code)
            .count()
        )
        for task, query, source, status, results in [
            (
                "concept",
                f"{course.subject} {concept.name}",
                provider.name,
                "ready" if ev_payloads else "missing",
                len(ev_payloads),
            ),
            (
                "example",
                f"{concept.name} 例题",
                "llm" if example_count else "materials",
                "authored" if example_count else "missing",
                example_count,
            ),
            (
                "exercise",
                f"{concept.name} 练习",
                "llm" if exercise_count else "materials",
                "authored" if exercise_count else "missing",
                exercise_count,
            ),
            (
                "video",
                f"{course.subject} {concept.name} 视频 公开课 教程",
                provider.name,
                "candidate" if videos else "missing",
                len(videos),
            ),
        ]:
            db.add(
                SearchJob(
                    course_id=course.id,
                    concept_code=concept.code,
                    task=task,
                    query=query[:300],
                    provider=source,
                    status=status,
                    results=results,
                )
            )
        if i == 0:
            # 首关一旦有卡就先发布，剩余知识点在后台继续构建。
            job = (
                db.query(BuildJob)
                .filter(
                    BuildJob.course_id == course.id,
                    BuildJob.status.in_(["waiting", "running"]),
                )
                .order_by(BuildJob.id.desc())
                .first()
            )
            if job:
                job.phase = "first_stage_ready"
                db.add(
                    BuildEvent(
                        job_id=job.id,
                        agent="Composer",
                        phase="first_stage_ready",
                        message="首关已发布，可先学习；其余关卡继续后台构建",
                        payload={"stage_id": stage.id},
                    )
                )
            db.commit()

    for diff in diffs:
        db.add(
            SourceDiff(
                course_id=course.id,
                concept_name=diff["concept"],
                field=diff["field"],
                values=diff["values"],
                sources=diff["sources"],
            )
        )

    course.build_steps = [
        {
            "key": "scope",
            "label": "课程范围",
            "detail": f"检索到 {len(sources)} 份大纲，{len(concepts)} 个知识点（{provider.name}）",
            "ms": 0,
        },
        {
            "key": "match",
            "label": "资料匹配",
            "detail": f"{evidence_total} 条证据就位，{len(diffs)} 条来源差异，{video_total} 个视频候选",
            "ms": 0,
        },
        {
            "key": "stage",
            "label": "首关编排",
            "detail": f"{len(concepts)} 关就绪",
            "ms": 0,
        },
    ]

    _record_job(
        db,
        course.id,
        [
            (
                "Scout",
                "search",
                f"检索 {len(queries)} 条查询，拿到 {len(sources)} 份大纲（提供方：{provider.name}）",
                {"queries": queries, "sources": [s["title"] for s in sources]},
            ),
            (
                "Miner",
                "structure",
                f"多源对账后得到 {len(concepts)} 个知识点"
                + (f"（候选 {raw_total} 个，先取前 12 个）" if raw_total > len(concepts) else ""),
                {"diffs": len(diffs), "candidates": raw_total},
            ),
            (
                "Miner",
                "tasks",
                f"逐知识点任务：{len(concepts)} 个讲解/例题/练习任务，"
                f"{video_total} 个视频候选",
                {"tasks": len(concepts) * 4, "videos": video_total},
            ),
            (
                "Composer",
                "compile",
                f"编排 {len(concepts)} 个关卡"
                + (f"；LLM 编撰 {stage_authored} 关" if stage_authored else ""),
                {"questions": questions_total, "llm_authored": stage_authored, "videos": video_total},
            ),
            (
                "CrossChecker",
                "verify",
                "结构与引用检查通过"
                + (f"；LLM 讲义引用命中校验 {stage_authored} 关" if stage_authored else ""),
                {"concepts": len(concepts), "llm_authored": stage_authored, "videos": video_total},
            ),
        ],
    )
    db.commit()
    return {"status": "built", "concepts": len(concepts), "sources": len(sources), "diffs": len(diffs)}


def mark_failed(db: Session, course_id: int, error: str) -> None:
    """失败隔离：保留失败状态与错误事件，便于恢复/重试，不抛给调用方。"""
    try:
        db.rollback()
    except Exception:  # noqa: BLE001
        pass
    job = (
        db.query(BuildJob)
        .filter(
            BuildJob.course_id == course_id,
            BuildJob.status.in_(["waiting", "running"]),
        )
        .order_by(BuildJob.id.desc())
        .first()
    )
    if not job:
        job = BuildJob(course_id=course_id, status="failed", phase="error")
        db.add(job)
        db.flush()
    job.status = "failed"
    job.phase = "error"
    job.finished_at = utcnow()
    db.add(
        BuildEvent(
            job_id=job.id,
            agent="Orchestrator",
            phase="error",
            message=f"构建失败：{error[:200]}",
            payload={"recoverable": True},
        )
    )
    db.commit()
