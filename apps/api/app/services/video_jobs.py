"""Video resource registration, background indexing and atomic evidence publication."""
from __future__ import annotations

import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy.orm import Session

from ..core.config import DATA_DIR
from ..core.db import SessionLocal
from ..models.entities import Concept, Evidence, Resource, SubtitleCue
from . import video_index

UPLOADS = DATA_DIR / "uploads"
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lecture-index")
_LOCK = threading.Lock()
_ACTIVE: dict[int, int] = {}


def is_active(course_id: int) -> bool:
    with _LOCK:
        return course_id in _ACTIVE.values()


def local_path(resource: Resource) -> Path | None:
    if resource.kind != "video" or resource.license != "user-upload":
        return None
    base = (UPLOADS / str(resource.course_id)).resolve()
    path = Path(resource.url).resolve()
    if path.parent != base or not path.is_file():
        return None
    return path


def register(db: Session, course_id: int, filename: str, temporary: Path, digest: str) -> tuple[Resource, bool]:
    base = UPLOADS / str(course_id)
    base.mkdir(parents=True, exist_ok=True)
    target = (base / f"{digest[:16]}{Path(filename).suffix.lower()}").resolve()
    if target.parent != base.resolve():
        raise ValueError("非法视频文件路径")
    existing = next((row for row in db.query(Resource).filter_by(course_id=course_id, kind="video").all()
                     if (row.meta or {}).get("content_hash") == digest), None)
    if existing and local_path(existing):
        temporary.unlink(missing_ok=True)
        return existing, True
    temporary.replace(target)
    resource = existing or Resource(course_id=course_id, kind="video", title=Path(filename).stem[:60], license="user-upload")
    resource.url = str(target)
    resource.meta = {"filename": Path(filename).name[:200], "content_hash": digest, "parser": "video-index", "video_index": {"status": "queued", "phase": "waiting"}, "note": "视频分析已排队"}
    db.add(resource)
    db.commit()
    return resource, False


def _set_state(resource: Resource, **changes) -> None:
    meta = dict(resource.meta or {})
    state = dict(meta.get("video_index") or {})
    state.update(changes)
    meta["video_index"] = state
    if "status" in changes:
        meta["note"] = {"queued": "视频分析已排队", "processing": "正在分析视频", "ready": "视频证据已就绪", "partial": "视频证据存在缺项，可查看详情或重试", "failed": "视频分析失败，可重试"}.get(changes["status"], "")
    resource.meta = meta


def enqueue(db: Session, resource: Resource, *, retry: bool = False) -> bool:
    if local_path(resource) is None:
        return False
    rid, cid = resource.id, resource.course_id
    with _LOCK:
        if rid in _ACTIVE:
            return False
        status = (resource.meta or {}).get("video_index", {}).get("status")
        if status in {"ready", "partial"} and not retry:
            return False
        _ACTIVE[rid] = cid
    try:
        _set_state(resource, status="queued", phase="waiting", error=None)
        db.commit()
        _EXECUTOR.submit(_run, rid)
        return True
    except Exception:
        with _LOCK:
            _ACTIVE.pop(rid, None)
        raise


def recover() -> int:
    count = 0
    with SessionLocal() as db:
        for resource in db.query(Resource).filter_by(kind="video", license="user-upload").all():
            status = (resource.meta or {}).get("video_index", {}).get("status")
            if status in {"queued", "processing"} and enqueue(db, resource):
                count += 1
    return count


def directory_for(resource: Resource) -> Path | None:
    generation = (resource.meta or {}).get("video_index", {}).get("generation")
    if not isinstance(generation, str) or len(generation) != 32 or any(c not in "0123456789abcdef" for c in generation):
        return None
    return UPLOADS / str(resource.course_id) / f"video-{resource.id}" / generation


def load_index(resource: Resource) -> dict | None:
    directory = directory_for(resource)
    if directory is None:
        return None
    try:
        data = json.loads((directory / "index.json").read_text(encoding="utf-8"))
        return data if data.get("version") == video_index.VERSION else None
    except (OSError, ValueError):
        return None


def match_concept(text: str, concepts: list[Concept]) -> str:
    normalized = text.casefold()
    best_score, best_code = 0, ""
    for concept in concepts:
        name = concept.name.casefold()
        score = len(name) * 2 if len(name) > 1 and name in normalized else 0
        score += sum(len(str(word)) for word in (concept.keywords or []) if len(str(word)) > 1 and str(word).casefold() in normalized)
        if score > best_score:
            best_score, best_code = score, concept.code
    return best_code


def persist_evidence(db: Session, resource: Resource, index: dict, generation: str) -> None:
    """Publish exact transcript and frame regions. Existing references remain valid."""
    concepts = db.query(Concept).filter_by(course_id=resource.course_id).all()
    existing = {}
    for row in db.query(Evidence).filter_by(resource_id=resource.id).all():
        locator = row.locator or {}
        key = (locator.get("kind"), row.t_start, row.t_end, tuple(row.bbox or []), row.text)
        existing[key] = row
    version = (resource.meta or {}).get("content_hash", "")[:32] or "video-v1"

    def add(kind, start, end, text, bbox=None, **fields):
        key = (kind, start, end, tuple(bbox or []), text)
        row = existing.get(key)
        if row is None:
            row = Evidence(course_id=resource.course_id, resource_id=resource.id, concept_code=match_concept(text, concepts),
                           t_start=start, t_end=end, bbox=bbox, text=text, norm_text=text, version_hash=version,
                           locator={"kind": kind, "generation": generation, "t_start": start, "t_end": end, **fields})
            db.add(row)
            db.flush()
            existing[key] = row
        return row.id

    old_cues = {(row.t_start, row.t_end, row.text) for row in db.query(SubtitleCue).filter_by(resource_id=resource.id).all()}
    for cue in index["cues"]:
        key = (cue["start"], cue["end"], cue["text"])
        if key not in old_cues:
            db.add(SubtitleCue(resource_id=resource.id, t_start=key[0], t_end=key[1], text=key[2]))
            old_cues.add(key)
        cue["evidence_id"] = add("video_cue", *key, source=index["metrics"]["audio_mode"], confidence=cue.get("confidence"))
    for frame in index["frames"]:
        for line in frame["lines"]:
            line["evidence_id"] = add("video_frame", frame["t"], min(index["duration_ms"], frame["t"] + 1), line["text"], line["bbox"],
                                      frame_file=frame["file"], frame_id=frame["id"], bbox_format="normalized_xyxy", ocr_confidence=line.get("confidence"))
    db.flush()


def process_resource(resource_id: int, session_factory=SessionLocal) -> dict:
    """Compute outside a DB transaction, then atomically publish a generation."""
    with session_factory() as db:
        resource = db.get(Resource, resource_id)
        path = local_path(resource) if resource else None
        if not resource or path is None:
            raise ValueError("视频不存在或无法读取")
        generation = uuid.uuid4().hex
        directory = UPLOADS / str(resource.course_id) / f"video-{resource.id}" / generation
        _set_state(resource, status="processing", phase="probe", error=None)
        db.commit()

    def progress(phase, details):
        with session_factory() as db:
            resource = db.get(Resource, resource_id)
            if not resource:
                raise RuntimeError("视频已移除")
            _set_state(resource, status="processing", phase=phase, progress=details)
            db.commit()

    try:
        index = video_index.build_index(path, directory, progress)
        with session_factory() as db:
            resource = db.get(Resource, resource_id)
            if not resource or local_path(resource) != path:
                raise RuntimeError("视频来源已修改，请重新分析")
            persist_evidence(db, resource, index, generation)
            temporary = directory / "index.json.tmp"
            temporary.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            temporary.replace(directory / "index.json")
            resource.duration_ms = index["duration_ms"]
            _set_state(resource, status="partial" if index["degraded"] else "ready", phase="published", generation=generation,
                       metrics=index["metrics"], warnings=index["warnings"], error=None)
            db.commit()
        return index
    except Exception as exc:
        with session_factory() as db:
            resource = db.get(Resource, resource_id)
            if resource:
                _set_state(resource, status="failed", phase="error", error=f"{type(exc).__name__}: {exc}"[:800])
                db.commit()
        raise


def _run(resource_id: int) -> None:
    try:
        process_resource(resource_id)
    except Exception:
        # Details are already recorded on the resource.
        pass
    finally:
        with _LOCK:
            _ACTIVE.pop(resource_id, None)
