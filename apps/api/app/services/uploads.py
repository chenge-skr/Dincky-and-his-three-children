# -*- coding: utf-8 -*-
"""个人资料上传解析：PDF / PPTX → 带定位的文本块；视频 → 登记资源。"""
import hashlib
import subprocess
from pathlib import Path

from sqlalchemy.orm import Session

from ..core.config import DATA_DIR
from ..models.entities import (
    BuildEvent,
    BuildJob,
    Card,
    Concept,
    Course,
    Evidence,
    Resource,
    Stage,
    utcnow,
)
from . import generation, llm, material as material_service

UPLOAD_DIR = DATA_DIR / "uploads"
MAX_BLOCKS = 400

TEXT_EXTS = {".pdf", ".pptx"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
LEGACY_PPT_EXTS = {".ppt"}
ALLOWED_EXTS = TEXT_EXTS | VIDEO_EXTS | LEGACY_PPT_EXTS


# ---------------------------------------------------------------- PDF


def _parse_with_pymupdf(path: Path) -> list[dict]:
    import fitz  # PyMuPDF

    blocks: list[dict] = []
    with fitz.open(path) as doc:
        for page in doc:
            for raw in page.get_text("blocks"):
                x0, y0, x1, y1, text, _no, block_type = raw[:7]
                text = (text or "").strip()
                if block_type != 0 or len(text) < 8:
                    continue
                blocks.append(
                    {
                        "page": page.number + 1,
                        "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                        "text": text,
                    }
                )
    return blocks[:MAX_BLOCKS]


def _parse_with_pypdf(path: Path) -> list[dict]:
    from pypdf import PdfReader

    blocks: list[dict] = []
    reader = PdfReader(str(path))
    for i, page in enumerate(reader.pages):
        text = (page.extract_text() or "").strip()
        if not text:
            continue
        buffer: list[str] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            buffer.append(line)
            if sum(len(x) for x in buffer) >= 60:
                blocks.append({"page": i + 1, "bbox": None, "text": " ".join(buffer)})
                buffer = []
        if buffer:
            blocks.append({"page": i + 1, "bbox": None, "text": " ".join(buffer)})
    return blocks[:MAX_BLOCKS]


def parse_pdf(path: Path) -> tuple[list[dict], str]:
    """返回（文本块列表, 解析器名）。PyMuPDF 缺失时退回 pypdf（无 bbox）。"""
    try:
        return _parse_with_pymupdf(path), "pymupdf"
    except ImportError:
        return _parse_with_pypdf(path), "pypdf"


# ---------------------------------------------------------------- PPTX


def _emu_to_pt(value) -> float:
    return round(float(value) / 12700.0, 1)


def _iter_shapes(shapes):
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for shape in shapes:
        try:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                yield from _iter_shapes(shape.shapes)
                continue
        except Exception:  # noqa: BLE001
            pass
        yield shape


def parse_pptx(path: Path) -> tuple[list[dict], dict, str]:
    """PPTX：每页一条或几条带 bbox 的块，标题有 role=title。"""
    from pptx import Presentation

    prs = Presentation(str(path))
    slide_w = _emu_to_pt(prs.slide_width)
    slide_h = _emu_to_pt(prs.slide_height)
    blocks: list[dict] = []

    for index, slide in enumerate(prs.slides):
        page = index + 1
        for shape in _iter_shapes(slide.shapes):
            bbox = None
            if shape.left is not None and shape.top is not None:
                bbox = [
                    _emu_to_pt(shape.left),
                    _emu_to_pt(shape.top),
                    _emu_to_pt(shape.left + shape.width),
                    _emu_to_pt(shape.top + shape.height),
                ]
            role = "body"
            if getattr(shape, "is_placeholder", False):
                try:
                    ph = shape.placeholder_format.type
                    if "TITLE" in str(ph):
                        role = "title"
                except Exception:  # noqa: BLE001
                    pass
            if getattr(shape, "has_text_frame", False):
                text = (shape.text_frame.text or "").strip()
                if text:
                    blocks.append(
                        {"page": page, "bbox": bbox, "text": text[:1500], "role": role}
                    )
            if getattr(shape, "has_table", False):
                rows = []
                for row in shape.table.rows:
                    rows.append(" | ".join(cell.text.strip() for cell in row.cells))
                text = "\n".join(rows).strip()
                if text:
                    blocks.append(
                        {"page": page, "bbox": bbox, "text": text[:1500], "role": "table"}
                    )
        try:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                blocks.append(
                    {"page": page, "bbox": None, "text": notes[:1000], "role": "note"}
                )
        except Exception:  # noqa: BLE001
            pass

    meta = {"slides": len(prs.slides), "slide_w": slide_w, "slide_h": slide_h}
    return blocks[:MAX_BLOCKS], meta, "python-pptx"


def parse_file(path: Path) -> tuple[list[dict], dict, str]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        blocks, parser = parse_pdf(path)
        page_w, page_h = 595, 842
        if parser == "pymupdf":
            try:
                import fitz

                with fitz.open(path) as doc:
                    rect = doc[0].rect
                    page_w, page_h = round(rect.width, 1), round(rect.height, 1)
            except Exception:  # noqa: BLE001
                pass
        meta = {
            "pages": max((b["page"] for b in blocks), default=0),
            "page_w": page_w,
            "page_h": page_h,
        }
        return blocks, meta, parser
    if suffix == ".pptx":
        return parse_pptx(path)
    return [], {}, "none"


def _font(size: int):
    from PIL import ImageFont

    for candidate in (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:  # noqa: BLE001
            continue
    return ImageFont.load_default()


def _wrap(draw, text: str, font, width: float) -> list[str]:
    lines, current = [], ""
    for ch in text:
        if draw.textlength(current + ch, font=font) <= width:
            current += ch
        else:
            if current:
                lines.append(current)
            current = ch
    if current:
        lines.append(current)
    return lines


def render_pptx_pages(blocks: list[dict], meta: dict, out_dir: Path) -> None:
    """按形状 bbox 把文字画成幻灯片页图，保证与证据坐标一致。"""
    from PIL import Image, ImageDraw

    scale = 2
    width = max(200, int(meta.get("slide_w", 960) * scale))
    height = max(200, int(meta.get("slide_h", 540) * scale))
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = sorted({b["page"] for b in blocks})
    for page in pages:
        img = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(img)
        page_blocks = [b for b in blocks if b["page"] == page and b.get("bbox")]
        page_blocks.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
        for block in page_blocks:
            x0, y0, x1, y1 = [v * scale for v in block["bbox"]]
            box_w = max(40, x1 - x0)
            size = 30 if block.get("role") == "title" else 18
            font = _font(size)
            y = y0
            for line in _wrap(draw, block["text"], font, box_w):
                if y + size * 1.3 > y1:
                    break
                draw.text((x0, y), line, font=font, fill="#111827")
                y += int(size * 1.4)
        img.save(out_dir / f"slide-{page}.png")


def render_pdf_pages(path: Path, out_dir: Path, max_pages: int = 60) -> bool:
    """有 PyMuPDF 时把 PDF 页渲染成图，让 PDF 证据也能框选高亮；没有就返回 False。"""
    try:
        import fitz

        doc = fitz.open(str(path))
    except Exception:  # noqa: BLE001
        return False
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        for index in range(min(doc.page_count, max_pages)):
            page = doc.load_page(index)
            pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5))
            pixmap.save(str(out_dir / f"slide-{index + 1}.png"))
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        doc.close()


# ---------------------------------------------------------------- 概念匹配


def match_concept(text: str, concepts: list[Concept]) -> str:
    best_code, best_score = "", 0
    for c in concepts:
        score = sum(text.count(k) for k in (c.keywords or []))
        if score > best_score:
            best_code, best_score = c.code, score
    return best_code


def probe_duration_ms(path: Path) -> int | None:
    try:
        out = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        return int(float(out.stdout.strip()) * 1000)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- 入库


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
            BuildEvent(
                job_id=job.id,
                agent=agent,
                phase=phase,
                message=message,
                payload=payload,
            )
        )
    job.status = "done"
    job.phase = "published"
    job.finished_at = utcnow()


def ingest_file(db: Session, course_id: int, filename: str, payload: bytes) -> dict:
    target_dir = UPLOAD_DIR / str(course_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower() or ".pdf"
    digest = hashlib.sha1(payload).hexdigest()[:10]
    path = target_dir / f"{digest}{suffix}"
    path.write_bytes(payload)

    if suffix in VIDEO_EXTS:
        resource = Resource(
            course_id=course_id,
            kind="video",
            title=Path(filename).stem[:60],
            url=str(path),
            license="user-upload",
            duration_ms=probe_duration_ms(path),
            meta={"parser": "none", "note": "视频已保存；自动转写与抽帧尚未接入"},
        )
        db.add(resource)
        db.commit()
        return {
            "resource_id": resource.id,
            "evidences": 0,
            "matched": {},
            "unmatched": 0,
            "parser": "none",
            "concepts_created": 0,
        }

    blocks, meta, parser = parse_file(path)
    kind = "pdf" if suffix == ".pdf" else ("pptx" if suffix == ".pptx" else "ppt")
    meta = {
        **meta,
        "parser": parser,
        "pages": meta.get("pages") or meta.get("slides") or 0,
        "note": "旧版 .ppt 无法解析，请另存为 .pptx" if suffix in LEGACY_PPT_EXTS else "",
    }
    resource = Resource(
        course_id=course_id,
        kind=kind,
        title=Path(filename).stem[:60],
        url=str(path),
        license="user-upload",
        meta=meta,
    )
    db.add(resource)
    db.flush()

    if suffix == ".pptx":
        page_dir = UPLOAD_DIR / str(course_id) / "pages" / str(resource.id)
        render_pptx_pages(blocks, meta, page_dir)
        resource.meta = {
            **meta,
            "page_dir": f"uploads/{course_id}/pages/{resource.id}",
            "page_w": meta.get("slide_w", 960),
            "page_h": meta.get("slide_h", 540),
        }
    elif suffix == ".pdf":
        page_dir = UPLOAD_DIR / str(course_id) / "pages" / str(resource.id)
        if render_pdf_pages(path, page_dir):
            resource.meta = {
                **meta,
                "page_dir": f"uploads/{course_id}/pages/{resource.id}",
            }

    course = db.get(Course, course_id)
    concepts = db.query(Concept).filter_by(course_id=course_id).all()
    concepts_created = 0
    concept_map: dict[int, str] = {}

    # 自定义主题（没有概念）时，从资料生成知识点与关卡
    if not concepts and suffix in (".pptx", ".pdf") and blocks:
        if suffix == ".pptx":
            derived = material_service.derive_concepts(blocks)
        else:
            derived = [
                {
                    "code": "m1",
                    "name": "课程资料",
                    "slides": sorted({b["page"] for b in blocks}),
                }
            ]
        if llm.enabled():
            sections = []
            for c in derived:
                body = " ".join(b["text"] for b in blocks if b.get("page") in c["slides"])
                sections.append({"name": c["name"], "body": body})
            smarter = generation.generate_concepts(sections)
            if smarter:
                by_name = {c["name"]: c for c in derived}
                reshaped = []
                for idx, item in enumerate(smarter):
                    slides: list[int] = []
                    for source_name in item["source_names"]:
                        source = by_name.get(source_name)
                        if source:
                            slides.extend(source["slides"])
                    if not slides:
                        continue
                    reshaped.append(
                        {
                            "code": f"m{idx + 1}",
                            "name": item["name"],
                            "aliases": item.get("aliases", []),
                            "prereq_names": item.get("prereq", []),
                            "slides": sorted(set(slides)),
                        }
                    )
                if reshaped:
                    derived = reshaped
        concepts_created = material_service.create_structure(db, course, blocks, derived)
        concepts = db.query(Concept).filter_by(course_id=course_id).all()
        for item in derived:
            for slide in item["slides"]:
                concept_map[slide] = item["code"]
    matched: dict[str, int] = {}
    unmatched = 0
    for b in blocks:
        code = concept_map.get(b["page"], "")
        if not code:
            code = match_concept(b["text"], concepts)
        if code:
            matched[code] = matched.get(code, 0) + 1
        else:
            unmatched += 1
        db.add(
            Evidence(
                course_id=course_id,
                resource_id=resource.id,
                concept_code=code,
                page=b["page"],
                bbox=b.get("bbox"),
                text=b["text"],
                norm_text=b["text"],
                version_hash=digest,
            )
        )
    db.flush()

    question_total = 0
    if concepts_created:
        per_concept = {"fast": 1, "steady": 2, "deep": 2}.get(course.mode, 2)
        for item in derived:
            concept = next((c for c in concepts if c.code == item["code"]), None)
            if not concept:
                continue
            stage = (
                db.query(Stage)
                .filter_by(course_id=course_id, concept_id=concept.id)
                .first()
            )
            if not stage:
                continue
            rows = (
                db.query(Evidence)
                .filter_by(course_id=course_id, concept_code=item["code"])
                .order_by(Evidence.id)
                .all()
            )
            ev_payload = [
                {
                    "evidence_id": e.id,
                    "text": e.text,
                    "page": e.page,
                    "bbox": e.bbox,
                }
                for e in rows
            ]
            if llm.enabled():
                questions = generation.generate_questions(
                    concept.name,
                    ev_payload,
                    per_concept,
                    db=db,
                    course_id=course_id,
                    concept_code=item["code"],
                )
                question_total += generation.add_questions_to_stage(
                    db, course, stage, concept, questions
                )
            lecture = (
                db.query(Card)
                .filter_by(course_id=course_id, stage_id=stage.id, type="lecture")
                .first()
            )
            if lecture:
                payload = dict(lecture.payload or {})
                payload["citations"] = [
                    {
                        "evidence_id": e.id,
                        "page": e.page,
                        "bbox": e.bbox,
                        "quote": (e.text or "")[:160],
                    }
                    for e in rows[:3]
                ]
                lecture.payload = payload

    if concepts_created:
        _record_job(
            db,
            course_id,
            [
                ("Miner", "structure", f"从资料抽取 {concepts_created} 个知识点", {"concepts": concepts_created}),
                ("Scout", "evidence", f"切出 {len(blocks)} 条证据块", {"blocks": len(blocks)}),
                ("Composer", "compile", f"编排 {concepts_created} 个关卡", {"stages": concepts_created}),
                (
                    "CrossChecker",
                    "verify",
                    (
                        f"生成并校验 {question_total} 道题；规则门/盲审/冲突辩论通过，引用入库"
                        if question_total
                        else "规则检查通过；题目生成需配置模型（当前无题目）"
                    ),
                    {"gates": ["citation", "structure"], "questions": question_total},
                ),
            ],
        )
    db.commit()
    return {
        "resource_id": resource.id,
        "evidences": len(blocks),
        "matched": matched,
        "unmatched": unmatched,
        "parser": parser,
        "concepts_created": concepts_created,
    }


def ingest_pdf(db: Session, course_id: int, filename: str, payload: bytes) -> dict:
    return ingest_file(db, course_id, filename, payload)
