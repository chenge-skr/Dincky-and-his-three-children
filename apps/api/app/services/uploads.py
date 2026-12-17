# -*- coding: utf-8 -*-
"""个人资料上传解析：PDF / PPT / PPTX / Word / Markdown / TXT / HTML / Excel → 证据块；视频 → 登记资源。"""
import hashlib
import re
import subprocess
from io import BytesIO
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
    Question,
    Resource,
    Stage,
    utcnow,
)
from . import cards as cards_service
from . import documents, generation, llm, material as material_service, ocr

UPLOAD_DIR = DATA_DIR / "uploads"
MAX_BLOCKS = 400
OCR_PDF_MIN_TEXT = 30

TEXT_EXTS = {
    ".pdf",
    ".pptx",
    ".docx",
    ".md",
    ".markdown",
    ".txt",
    ".html",
    ".htm",
    ".csv",
    ".xlsx",
}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
LEGACY_CONVERT_EXTS = {".doc", ".ppt", ".xls"}
LEGACY_PPT_EXTS = {".ppt"}
ALLOWED_EXTS = TEXT_EXTS | VIDEO_EXTS | LEGACY_CONVERT_EXTS


# ---------------------------------------------------------------- PDF


def _ocr_pymupdf_page(page, page_no: int) -> list[dict]:
    """扫描页/图片页：渲染整页后 OCR，把像素框按比例映射回页内坐标。"""
    try:
        import fitz
        from PIL import Image
    except Exception:  # noqa: BLE001
        return []
    try:
        scale = 2.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        image = Image.open(BytesIO(pix.tobytes("png"))).convert("RGB")
        result = ocr.ocr_image(image)
    except Exception:  # noqa: BLE001
        return []
    lines = result.get("lines") or []
    page_w = float(page.rect.width or 0)
    page_h = float(page.rect.height or 0)
    if not lines or page_w <= 0 or page_h <= 0:
        return []
    sx = float(pix.width) / page_w
    sy = float(pix.height) / page_h
    converted: list[dict] = []
    for line in lines:
        text = str(line.get("text") or "").strip()
        bbox = line.get("bbox")
        if len(text) < 2 or not (
            isinstance(bbox, (list, tuple))
            and len(bbox) == 4
            and all(isinstance(v, (int, float)) for v in bbox)
        ):
            continue
        mapped = [
            round(max(0.0, min(page_w, float(bbox[0]) / sx)), 1),
            round(max(0.0, min(page_h, float(bbox[1]) / sy)), 1),
            round(max(0.0, min(page_w, float(bbox[2]) / sx)), 1),
            round(max(0.0, min(page_h, float(bbox[3]) / sy)), 1),
        ]
        converted.append(
            {"page": page_no, "bbox": mapped, "text": text[:1500], "role": "ocr"}
        )
    return converted


def _parse_with_pymupdf(path: Path) -> list[dict]:
    import fitz  # PyMuPDF

    blocks: list[dict] = []
    with fitz.open(path) as doc:
        for page in doc:
            page_text: list[str] = []
            for raw in page.get_text("blocks"):
                x0, y0, x1, y1, text, _no, block_type = raw[:7]
                text = (text or "").strip()
                if block_type != 0 or len(text) < 8:
                    continue
                page_text.append(text)
                blocks.append(
                    {
                        "page": page.number + 1,
                        "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                        "text": text,
                        "role": "body",
                    }
                )
            # 扫描件/纯图片页：正文几乎为空时才 OCR，避免正常文本页重复识别。
            if len("".join(page_text).strip()) < OCR_PDF_MIN_TEXT:
                blocks.extend(_ocr_pymupdf_page(page, page.number + 1))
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
        blocks = _parse_with_pymupdf(path)
        parser = "pymupdf+ocr" if any(b.get("role") == "ocr" for b in blocks) else "pymupdf"
        return blocks, parser
    except ImportError:
        return _parse_with_pypdf(path), "pypdf"
    except Exception:  # noqa: BLE001
        # PyMuPDF 对个别文件失败时退到 pypdf；仍失败则向上抛。
        try:
            return _parse_with_pypdf(path), "pypdf"
        except Exception:
            raise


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


def _picture_shape(shape) -> bool:
    try:
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        return shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    except Exception:  # noqa: BLE001
        return False


def _pptx_block_order(block: dict) -> tuple:
    if block.get("role") == "note":
        return (4, 0.0, 0.0)
    bbox = block.get("bbox")
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        return (0, float(bbox[1]), float(bbox[0]))
    return (2, 0.0, 0.0)


def _finalize_pptx_slide(blocks: list[dict], start: int) -> None:
    """同一页按阅读顺序排列；没有标题占位符时，从短的首行文本中保守识别标题。"""
    slide_blocks = blocks[start:]
    if not slide_blocks:
        return
    slide_blocks.sort(key=_pptx_block_order)
    blocks[start:] = slide_blocks
    if any(block.get("role") == "title" for block in slide_blocks):
        return
    candidates: list[tuple[float, int, int]] = []
    for index, block in enumerate(slide_blocks):
        if block.get("role") != "body":
            continue
        text = str(block.get("text") or "").strip()
        if not (2 <= len(text) <= 60):
            continue
        if re.search(r"[。；;，,！？!?]$", text):
            continue
        if re.fullmatch(r"第\s*[0-9一二三四五六七八九十百]+\s*[章节]\s*", text):
            continue
        bbox = block.get("bbox")
        top = float(bbox[1]) if isinstance(bbox, (list, tuple)) and len(bbox) == 4 else 99999.0
        # 越靠上、越短、越不靠后的文本越像标题；没有把握时宁可不改。
        candidates.append((top, len(text), index))
    if not candidates:
        return
    _, _, index = min(candidates)
    slide_blocks[index]["role"] = "title"


def parse_pptx(path: Path) -> tuple[list[dict], dict, str]:
    """PPTX：文本/表格/图表/备注/图片 OCR；能定位的块带 bbox，不能定位的保持 None。"""
    from pptx import Presentation

    prs = Presentation(str(path))
    slide_w = _emu_to_pt(prs.slide_width)
    slide_h = _emu_to_pt(prs.slide_height)
    blocks: list[dict] = []
    image_count = 0
    image_ocr_blocks = 0
    used_ocr_engine: str | None = None

    for index, slide in enumerate(prs.slides):
        page = index + 1
        slide_start = len(blocks)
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
            if getattr(shape, "has_chart", False):
                chart_parts: list[str] = []
                try:
                    chart = shape.chart
                    title = chart.chart_title
                    if title and getattr(title, "has_text_frame", False):
                        value = (title.text_frame.text or "").strip()
                        if value:
                            chart_parts.append(value)
                    for plot in chart.plots:
                        try:
                            categories = [str(value) for value in plot.categories]
                        except Exception:  # noqa: BLE001
                            categories = []
                        if categories:
                            chart_parts.append("分类：" + "、".join(categories[:20]))
                        names = [
                            str(series.name).strip()
                            for series in plot.series
                            if str(series.name or "").strip()
                        ]
                        if names:
                            chart_parts.append("系列：" + "、".join(names[:12]))
                except Exception:  # noqa: BLE001
                    chart_parts = []
                if chart_parts:
                    blocks.append(
                        {
                            "page": page,
                            "bbox": bbox,
                            "text": "\n".join(chart_parts)[:1500],
                            "role": "chart",
                        }
                    )
            if _picture_shape(shape):
                image_count += 1
                try:
                    from PIL import Image

                    picture = shape.image
                    image = Image.open(BytesIO(picture.blob)).convert("RGB")
                    result = ocr.ocr_image(image)
                except Exception:  # noqa: BLE001
                    result = {"engine": None, "lines": []}
                lines = result.get("lines") or []
                if result.get("engine"):
                    used_ocr_engine = result["engine"]
                if lines:
                    img_w, img_h = image.size
                    if bbox and img_w > 0 and img_h > 0:
                        shape_w = bbox[2] - bbox[0]
                        shape_h = bbox[3] - bbox[1]
                    for line in lines:
                        text = str(line.get("text") or "").strip()
                        if len(text) < 2:
                            continue
                        line_bbox = line.get("bbox")
                        mapped = None
                        if (
                            bbox
                            and img_w > 0
                            and img_h > 0
                            and isinstance(line_bbox, (list, tuple))
                            and len(line_bbox) == 4
                            and all(isinstance(v, (int, float)) for v in line_bbox)
                        ):
                            mapped = [
                                round(bbox[0] + float(line_bbox[0]) / img_w * shape_w, 1),
                                round(bbox[1] + float(line_bbox[1]) / img_h * shape_h, 1),
                                round(bbox[0] + float(line_bbox[2]) / img_w * shape_w, 1),
                                round(bbox[1] + float(line_bbox[3]) / img_h * shape_h, 1),
                            ]
                        blocks.append(
                            {
                                "page": page,
                                "bbox": mapped,
                                "text": text[:1500],
                                "role": "image_ocr",
                            }
                        )
                        image_ocr_blocks += 1
        try:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                blocks.append(
                    {"page": page, "bbox": None, "text": notes[:1000], "role": "note"}
                )
        except Exception:  # noqa: BLE001
            pass
        _finalize_pptx_slide(blocks, slide_start)

    meta = {
        "slides": len(prs.slides),
        "slide_w": slide_w,
        "slide_h": slide_h,
        "images": image_count,
        "image_ocr_blocks": image_ocr_blocks,
        "ocr_engine": used_ocr_engine,
    }
    return blocks[:MAX_BLOCKS], meta, "python-pptx"


def parse_file(
    path: Path, display_name: str | None = None
) -> tuple[list[dict], dict, str]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        blocks, parser = parse_pdf(path)
        page_w, page_h = 595, 842
        pages = max((b["page"] for b in blocks), default=0)
        if parser.startswith("pymupdf"):
            try:
                import fitz

                with fitz.open(path) as doc:
                    pages = max(pages, doc.page_count)
                    if doc.page_count:
                        rect = doc[0].rect
                        page_w, page_h = round(rect.width, 1), round(rect.height, 1)
            except Exception:  # noqa: BLE001
                pass
        meta = {
            "pages": pages,
            "page_w": page_w,
            "page_h": page_h,
        }
        return blocks, meta, parser
    if suffix == ".pptx":
        return parse_pptx(path)
    if suffix == ".docx":
        return documents.parse_docx(path, display_name=display_name)
    if suffix in {".md", ".markdown"}:
        return documents.parse_markdown(path, display_name=display_name)
    if suffix == ".txt":
        return documents.parse_text(path, display_name=display_name)
    if suffix in {".html", ".htm"}:
        return documents.parse_html(path, display_name=display_name)
    if suffix == ".csv":
        return documents.parse_csv(path, display_name=display_name)
    if suffix == ".xlsx":
        return documents.parse_xlsx(path, display_name=display_name)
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
    lines: list[str] = []
    # PPT 的文本框/表格单元格可能含换行；Pillow 不能直接测量多行文本。
    for segment in (text or "").splitlines():
        current = ""
        for ch in segment:
            if draw.textlength(current + ch, font=font) <= width:
                current += ch
            else:
                if current:
                    lines.append(current)
                current = ch
        if current:
            lines.append(current)
    return lines


def render_pptx_pages(
    blocks: list[dict], meta: dict, out_dir: Path, source_path: Path | None = None
) -> None:
    """按形状 bbox 画文字并贴入原始图片，保证页图与证据坐标一致。"""
    from PIL import Image, ImageDraw

    scale = 2
    width = max(200, int(meta.get("slide_w", 960) * scale))
    height = max(200, int(meta.get("slide_h", 540) * scale))
    out_dir.mkdir(parents=True, exist_ok=True)
    presentation = None
    if source_path is not None:
        try:
            from pptx import Presentation

            presentation = Presentation(str(source_path))
        except Exception:  # noqa: BLE001
            presentation = None
    if presentation is not None:
        pages = list(range(1, len(presentation.slides) + 1))
    else:
        pages = sorted({b["page"] for b in blocks})
    for page in pages:
        img = Image.new("RGB", (width, height), "white")
        if presentation is not None and page <= len(presentation.slides):
            slide = presentation.slides[page - 1]
            for shape in _iter_shapes(slide.shapes):
                if not _picture_shape(shape):
                    continue
                if shape.left is None or shape.top is None:
                    continue
                try:
                    picture = shape.image
                    pic = Image.open(BytesIO(picture.blob)).convert("RGB")
                    x0 = int(_emu_to_pt(shape.left) * scale)
                    y0 = int(_emu_to_pt(shape.top) * scale)
                    pic_w = max(1, int(_emu_to_pt(shape.width) * scale))
                    pic_h = max(1, int(_emu_to_pt(shape.height) * scale))
                    img.paste(pic.resize((pic_w, pic_h)), (x0, y0))
                except Exception:  # noqa: BLE001
                    continue
        draw = ImageDraw.Draw(img)
        page_blocks = [b for b in blocks if b["page"] == page and b.get("bbox")]
        page_blocks.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
        for block in page_blocks:
            if block.get("role") == "image_ocr":
                # 图片本身已贴进页图；OCR 文字只作为证据，不重复画。
                continue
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


def _record_job(db: Session, course_id: int, events: list[tuple[str, str, str, dict]], *, finish: bool = True) -> None:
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
    if finish:
        job.status = "done"
        job.phase = "published"
        job.finished_at = utcnow()


def _resource_summary(db: Session, resource: Resource) -> dict:
    rows = db.query(Evidence).filter_by(resource_id=resource.id).all()
    matched: dict[str, int] = {}
    unmatched = 0
    for row in rows:
        if row.concept_code:
            matched[row.concept_code] = matched.get(row.concept_code, 0) + 1
        else:
            unmatched += 1
    return {
        "resource_id": resource.id,
        "evidences": len(rows),
        "matched": matched,
        "unmatched": unmatched,
        "parser": (resource.meta or {}).get("parser", "none"),
        "concepts_created": 0,
    }


def _find_resource_by_hash(db: Session, course_id: int, digest: str) -> Resource | None:
    for row in db.query(Resource).filter_by(course_id=course_id).all():
        if (row.meta or {}).get("content_hash") == digest:
            return row
    return None


def _find_upload_by_filename(db: Session, course_id: int, filename_key: str) -> Resource | None:
    stem = Path(filename_key).stem[:60]
    for row in db.query(Resource).filter_by(course_id=course_id).all():
        if row.kind == "video" or row.license != "user-upload":
            continue
        meta = row.meta or {}
        if meta.get("filename") == filename_key:
            return row
        # 兼容旧数据：之前没有 filename，按用户上传资源的 title 匹配。
        if not meta.get("filename") and row.title == stem:
            return row
    return None


def _clear_page_images(page_dir: Path) -> None:
    if not page_dir.exists():
        return
    for old in page_dir.glob("slide-*.png"):
        try:
            old.unlink()
        except Exception:  # noqa: BLE001
            pass


def _render_resource_pages(
    resource: Resource,
    blocks: list[dict],
    meta: dict,
    path: Path,
    suffix: str,
    course_id: int,
) -> None:
    if suffix == ".pptx":
        page_dir = UPLOAD_DIR / str(course_id) / "pages" / str(resource.id)
        _clear_page_images(page_dir)
        rendered = False
        try:
            render_pptx_pages(blocks, meta, page_dir, path)
            rendered = True
        except Exception as exc:  # noqa: BLE001
            # 页图只是引用高亮的辅助；渲染失败不能连累文本证据入库。
            meta = {**meta, "page_render_error": f"{type(exc).__name__}: {exc}"[:240]}
        if rendered:
            resource.meta = {
                **meta,
                "page_dir": f"uploads/{course_id}/pages/{resource.id}",
                "page_w": meta.get("slide_w", 960),
                "page_h": meta.get("slide_h", 540),
            }
        else:
            resource.meta = meta
    elif suffix == ".pdf":
        page_dir = UPLOAD_DIR / str(course_id) / "pages" / str(resource.id)
        _clear_page_images(page_dir)
        if render_pdf_pages(path, page_dir):
            resource.meta = {
                **meta,
                "page_dir": f"uploads/{course_id}/pages/{resource.id}",
            }
        else:
            resource.meta = meta
    else:
        resource.meta = meta


STRUCTURE_SUFFIXES = {
    ".pptx",
    ".docx",
    ".md",
    ".markdown",
    ".txt",
    ".html",
    ".htm",
    ".csv",
    ".xlsx",
    ".pdf",
}
MAX_NEW_CONCEPTS = 8
_GENERIC_CONCEPT_NAMES = {
    "课程资料",
    "目录",
    "大纲",
    "教学内容",
    "教学重点",
    "教学提示",
    "教学特点",
    "考核要求",
    "使用教材",
    "课程介绍",
    "about me",
    "参考文献",
    "正文",
    "前言",
    "谢谢",
}


_CODE_CONCEPT = re.compile(
    r"^\s*(?:;|//|#)?\s*"
    r"(MOV|PUSH|POP|CALL|JMP|JZ|JNZ|CMP|ADD|SUB|INC|DEC|LEA|INT|RET|"
    r"DB|DW|DD|ASSUME|SEGMENT|ENDS|PROC|ENDP)\b",
    re.IGNORECASE,
)
_EXAMPLE_CONCEPT = re.compile(r"^(?:例题?|例\s*\d)")


def _is_generic_concept_name(
    name: str,
    display_name: str | None = None,
    subject: str | None = None,
) -> bool:
    value = (name or "").strip()
    if not value or value.lower() in _GENERIC_CONCEPT_NAMES:
        return True
    if not generation.is_valid_concept_name(value, subject):
        return True
    if generation.is_admin_concept_name(value) or generation.is_low_information_text(value):
        return True
    if re.fullmatch(r"第\s*\d+\s*[章节]", value):
        return True
    if _CODE_CONCEPT.match(value) or _EXAMPLE_CONCEPT.match(value):
        return True
    if subject and re.fullmatch(rf"{re.escape(subject.strip())}\s*\d{{1,2}}", value):
        return True
    if subject:
        compact = lambda text: re.sub(r"\s+", "", text or "").lower()
        if compact(value) == compact(subject):
            return True
    if display_name:
        base = Path(display_name).stem.strip()
        if base and value in {base, re.sub(r"\d+$", "", base)}:
            return True
    return False


def _is_admin_dominated_concept(concept: dict, blocks: list[dict]) -> bool:
    slides = set(concept.get("slides") or [])
    text = "\n".join(
        str(block.get("text") or "")
        for block in blocks
        if block.get("page") in slides
    )
    return generation.is_admin_dominant_text(text) or generation.is_low_information_text(text)


def _derive_candidate_concepts(
    blocks: list[dict],
    suffix: str,
    display_name: str,
    subject: str | None = None,
) -> list[dict]:
    """从一个新资料里抽候选概念（LLM 可用时优先，离线按标题降级）。"""
    pdf_single = None
    if suffix == ".pdf":
        pdf_single = [
            {
                "code": "m1",
                "name": display_name or "课程资料",
                "slides": sorted({b["page"] for b in blocks}),
            }
        ]
        derived = (
            material_service.derive_concepts(blocks)
            if llm.enabled()
            else pdf_single
        )
    elif suffix in STRUCTURE_SUFFIXES:
        derived = material_service.derive_concepts(blocks)
    else:
        return []
    if llm.enabled():
        sections = []
        for concept in derived:
            body = " ".join(
                b["text"] for b in blocks if b.get("page") in concept["slides"]
            )
            sections.append({"name": concept["name"], "body": body})
        smarter = generation.generate_concepts(sections, subject=subject)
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
        elif pdf_single is not None:
            derived = pdf_single
    if derived:
        def is_generic(concept: dict) -> bool:
            return _is_generic_concept_name(
                concept["name"], display_name, subject
            ) or _is_admin_dominated_concept(concept, blocks)

        meaningful = [c for c in derived if not is_generic(c)]
        generic_slides = [
            slide
            for concept in derived
            if is_generic(concept)
            for slide in concept["slides"]
        ]
        if not meaningful:
            if derived and all(_is_admin_dominated_concept(c, blocks) for c in derived):
                return []
            derived = [
                {
                    "code": "m1",
                    "name": display_name or "课程资料",
                    "slides": sorted({b["page"] for b in blocks}),
                }
            ]
        else:
            if generic_slides:
                meaningful[-1]["slides"] = sorted(
                    set(meaningful[-1]["slides"]) | set(generic_slides)
                )
            derived = meaningful
    if len(derived) > MAX_NEW_CONCEPTS:
        kept = derived[:MAX_NEW_CONCEPTS]
        extra_slides = [
            slide
            for concept in derived[MAX_NEW_CONCEPTS:]
            for slide in concept["slides"]
        ]
        if extra_slides:
            kept[-1]["slides"] = sorted(set(kept[-1]["slides"]) | set(extra_slides))
        derived = kept
    return derived


def _augment_structure(
    db: Session,
    course: Course,
    blocks: list[dict],
    suffix: str,
    display_name: str,
    course_id: int,
) -> tuple[list[Concept], list[dict], dict[int, str], list[dict]]:
    """已有课程收到新资料时，增量补知识点/关卡，不删除旧结构。"""
    existing = (
        db.query(Concept)
        .filter_by(course_id=course_id)
        .order_by(Concept.id)
        .all()
    )
    if not existing or not blocks or suffix not in STRUCTURE_SUFFIXES:
        return existing, [], {}, []
    candidates = _derive_candidate_concepts(blocks, suffix, display_name, course.subject)
    if not candidates:
        return existing, [], {}, []

    by_name: dict[str, Concept] = {}
    existing_name_to_code: dict[str, str] = {}
    for concept in existing:
        normalized = material_service.normalize_title(concept.name) or concept.name
        by_name.setdefault(normalized, concept)
        existing_name_to_code[concept.name] = concept.code
        existing_name_to_code.setdefault(normalized, concept.code)

    new_derived: list[dict] = []
    concept_map: dict[int, str] = {}
    incorporated: list[dict] = []
    new_names: set[str] = set()
    for candidate in candidates:
        normalized = (
            material_service.normalize_title(candidate["name"]) or candidate["name"]
        )
        existing_concept = by_name.get(normalized)
        if existing_concept is not None:
            for slide in candidate["slides"]:
                concept_map[slide] = existing_concept.code
            incorporated.append(
                {
                    "code": existing_concept.code,
                    "name": existing_concept.name,
                    "slides": candidate["slides"],
                }
            )
            continue
        if normalized in new_names:
            for item in new_derived:
                if item["name"] == candidate["name"]:
                    item["slides"] = sorted(
                        set(item["slides"]) | set(candidate["slides"])
                    )
                    break
            continue
        new_names.add(normalized)
        new_derived.append(dict(candidate))
    if not new_derived:
        return existing, [], concept_map, incorporated

    used_codes = {concept.code for concept in existing}
    numbers = []
    for code in used_codes:
        match = re.fullmatch(r"m(\d+)", code)
        if match:
            numbers.append(int(match.group(1)))
    next_number = max(numbers, default=0) + 1
    for candidate in new_derived:
        while f"m{next_number}" in used_codes:
            next_number += 1
        candidate["code"] = f"m{next_number}"
        used_codes.add(candidate["code"])
        next_number += 1

    max_stage_order = max(
        (
            stage.order_index
            for stage in db.query(Stage).filter_by(course_id=course_id).all()
        ),
        default=-1,
    )
    max_card_order = max(
        (
            card.order_index
            for card in db.query(Card).filter_by(course_id=course_id).all()
        ),
        default=-1,
    )
    material_service.create_structure(
        db,
        course,
        blocks,
        new_derived,
        existing_name_to_code=existing_name_to_code,
        stage_order_start=max_stage_order + 1,
        card_order_start=max_card_order + 1,
    )
    for candidate in new_derived:
        for slide in candidate["slides"]:
            concept_map[slide] = candidate["code"]
        incorporated.append(
            {
                "code": candidate["code"],
                "name": candidate["name"],
                "slides": candidate["slides"],
            }
        )
    concepts = (
        db.query(Concept)
        .filter_by(course_id=course_id)
        .order_by(Concept.id)
        .all()
    )
    return concepts, new_derived, concept_map, incorporated


def _derive_structure(
    db: Session,
    course: Course,
    blocks: list[dict],
    suffix: str,
    course_id: int,
) -> tuple[list[Concept], int, list[dict], dict[int, str]]:
    concepts = db.query(Concept).filter_by(course_id=course_id).all()
    concepts_created = 0
    concept_map: dict[int, str] = {}
    derived: list[dict] = []
    # 自定义主题（没有概念）时，从资料生成知识点与关卡。
    if not concepts and blocks and suffix in {
        ".pptx",
        ".docx",
        ".md",
        ".markdown",
        ".txt",
        ".html",
        ".htm",
        ".csv",
        ".xlsx",
        ".pdf",
    }:
        pdf_single = None
        if suffix == ".pdf":
            pdf_single = [
                {
                    "code": "m1",
                    "name": "课程资料",
                    "slides": sorted({b["page"] for b in blocks}),
                }
            ]
            derived = (
                material_service.derive_concepts(blocks)
                if llm.enabled()
                else pdf_single
            )
        else:
            derived = material_service.derive_concepts(blocks)
        if llm.enabled():
            sections = []
            for c in derived:
                body = " ".join(b["text"] for b in blocks if b.get("page") in c["slides"])
                sections.append({"name": c["name"], "body": body})
            smarter = generation.generate_concepts(
                sections, subject=course.subject
            )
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
            elif pdf_single is not None:
                derived = pdf_single
        def is_generic(concept: dict) -> bool:
            return _is_generic_concept_name(
                concept["name"], subject=course.subject
            ) or _is_admin_dominated_concept(concept, blocks)

        meaningful = [c for c in derived if not is_generic(c)]
        generic_slides = [
            slide
            for concept in derived
            if is_generic(concept)
            for slide in concept["slides"]
        ]
        if not meaningful:
            if derived and all(_is_admin_dominated_concept(c, blocks) for c in derived):
                return [], concepts_created, [], concept_map
            derived = [
                {
                    "code": "m1",
                    "name": course.subject,
                    "slides": sorted({b["page"] for b in blocks}),
                }
            ]
        else:
            if generic_slides:
                meaningful[-1]["slides"] = sorted(
                    set(meaningful[-1]["slides"]) | set(generic_slides)
                )
            derived = meaningful
        concepts_created = material_service.create_structure(db, course, blocks, derived)
        concepts = db.query(Concept).filter_by(course_id=course_id).all()
        for item in derived:
            for slide in item["slides"]:
                concept_map[slide] = item["code"]
    return concepts, concepts_created, derived, concept_map


def _refresh_citations(
    db: Session,
    course_id: int,
    resource_id: int,
    removed_ids: set[int],
) -> None:
    """重传后只修正引用了本资源的引用；保留其他资源和已学进度。"""
    from .debate import quote_hit

    current = {
        e.id: e
        for e in db.query(Evidence).filter_by(resource_id=resource_id).all()
    }
    if not removed_ids and not current:
        return

    for card in db.query(Card).filter_by(course_id=course_id).all():
        payload = dict(card.payload or {})
        cites = payload.get("citations")
        if not isinstance(cites, list):
            continue
        changed = False
        new: list = []
        for citation in cites:
            if not isinstance(citation, dict):
                new.append(citation)
                continue
            eid = citation.get("evidence_id")
            if eid in removed_ids:
                changed = True
                continue
            if eid in current:
                evidence = current[eid]
                updated = dict(citation)
                for key in ("page", "bbox", "locator"):
                    if updated.get(key) != getattr(evidence, key):
                        updated[key] = getattr(evidence, key)
                        changed = True
                quote = str(updated.get("quote") or "")
                if not quote or not quote_hit(quote, [evidence.text]):
                    updated["quote"] = (evidence.text or "")[:160]
                    changed = True
                new.append(updated)
            else:
                new.append(citation)
        if changed and card.type == "lecture":
            concept = payload.get("concept")
            if concept:
                existing_ids = {
                    c.get("evidence_id") for c in new if isinstance(c, dict)
                }
                rows = (
                    db.query(Evidence)
                    .filter_by(course_id=course_id, concept_code=concept)
                    .order_by(Evidence.id)
                    .all()
                )
                for evidence in rows:
                    if len(new) >= 3:
                        break
                    if evidence.id in existing_ids:
                        continue
                    new.append(
                        {
                            "evidence_id": evidence.id,
                            "page": evidence.page,
                            "bbox": evidence.bbox,
                            "quote": (evidence.text or "")[:160],
                        }
                    )
                    existing_ids.add(evidence.id)
        if changed:
            payload["citations"] = new
            card.payload = payload

    for question in db.query(Question).filter_by(course_id=course_id).all():
        cites = question.citations or []
        if not isinstance(cites, list):
            continue
        changed = False
        new_questions: list = []
        for citation in cites:
            if not isinstance(citation, dict):
                new_questions.append(citation)
                continue
            eid = citation.get("evidence_id")
            if eid in removed_ids:
                changed = True
                continue
            if eid in current:
                evidence = current[eid]
                updated = dict(citation)
                updated["page"] = evidence.page
                updated["bbox"] = evidence.bbox
                updated["locator"] = evidence.locator or {}
                quote = str(updated.get("quote") or "")
                if quote and not quote_hit(quote, [evidence.text]):
                    # 原句已不在新资料里：宁可移除不可验证的引用，也不静默放行。
                    changed = True
                    continue
                if updated != citation:
                    changed = True
                new_questions.append(updated)
            else:
                new_questions.append(citation)
        if changed:
            log = list(question.repair_log or [])
            log.append(
                {
                    "reupload": "citation_refreshed",
                    "resource_id": resource_id,
                    "removed": sorted(removed_ids),
                }
            )
            if not new_questions:
                log.append(
                    {
                        "reupload": "citations_empty",
                        "resource_id": resource_id,
                        "note": "原有引用随旧资料失效，需重新生成或复核题目",
                    }
                )
            question.citations = new_questions
            question.repair_log = log


def ingest_file(db: Session, course_id: int, filename: str, payload: bytes, *, progress=None, batch: bool = False) -> dict:
    target_dir = UPLOAD_DIR / str(course_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower() or ".pdf"
    filename_key = Path(filename).name[:200]
    digest = hashlib.sha256(payload).hexdigest()
    path = target_dir / f"{digest[:16]}{suffix}"

    course = db.get(Course, course_id)
    # 同一份文件重复上传：不重复建资源/证据；但 0 证据的旧资源、以及尚未参与
    # 结构构建的自定义课资料允许重新解析/补建知识点。
    same_content = _find_resource_by_hash(db, course_id, digest)
    if same_content is not None:
        has_evidence = (
            db.query(Evidence).filter_by(resource_id=same_content.id).first() is not None
        )
        meta_old = same_content.meta or {}
        needs_structure = bool(
            course
            and course.pack_id == "custom"
            and suffix not in VIDEO_EXTS
            and not meta_old.get("structure_incorporated")
            and meta_old.get("filename") == filename_key
        )
        if (same_content.kind == "video" or has_evidence) and not needs_structure:
            result = _resource_summary(db, same_content)
            result.update({"deduplicated": True, "incremental": False})
            return result

    path.write_bytes(payload)

    if suffix in VIDEO_EXTS:
        resource = Resource(course_id=course_id, kind="video", title=Path(filename).stem[:60],
                            url=str(path), license="user-upload", duration_ms=probe_duration_ms(path),
                            meta={"parser": "video-index", "note": "视频已保存，等待分析", "filename": filename_key,
                                  "content_hash": digest, "video_index": {"status": "queued", "phase": "waiting"}})
        db.add(resource)
        db.commit()
        return {
            "resource_id": resource.id,
            "evidences": 0,
            "matched": {},
            "unmatched": 0,
            "parser": "video-index",
            "concepts_created": 0,
            "incremental": False,
            "deduplicated": False,
        }

    if progress:
        progress("parse_material", f"正在解析《{filename_key}》的文本、图片及表格")
    parse_path = path
    parse_suffix = suffix
    conversion_note = ""
    converter_name = ""
    if suffix in LEGACY_CONVERT_EXTS:
        converted, conversion_note, converter_name = documents.convert_legacy(
            path, target_dir, digest
        )
        if converted is None:
            blocks, meta, parser = (
                [],
                {"pages": 0, "sections": 0, "note": conversion_note},
                "none",
            )
        else:
            parse_path = converted
            parse_suffix = converted.suffix.lower()
            blocks, meta, parser = parse_file(
                parse_path, display_name=Path(filename).stem
            )
    else:
        blocks, meta, parser = parse_file(path, display_name=Path(filename).stem)

    if progress:
        progress("render_material", f"《{filename_key}》提取到 {len(blocks)} 个文本块，正在准备证据定位")
    previous = _find_upload_by_filename(db, course_id, filename_key)
    old_meta = dict(previous.meta or {}) if previous is not None else {}
    if previous is not None and not blocks:
        # 重传文件没解析出任何文本（例如扫描件且无 OCR）时，不能静默删掉旧证据。
        result = _resource_summary(db, previous)
        result.update(
            {
                "deduplicated": False,
                "incremental": False,
                "warning": conversion_note or "新文件未解析出文本证据，已保留旧版本资料",
            }
        )
        return result

    kind = "md" if suffix in {".md", ".markdown"} else suffix.lstrip(".")
    parser_label = f"{converter_name}+{parser}" if converter_name and parser != "none" else parser
    note = conversion_note
    if not blocks and not note:
        note = "未解析出文本证据（可能是纯图片/扫描件；安装 OCR 引擎后可识别）"
    authority = (
        "syllabus"
        if re.search(r"(教学)?(大纲|考纲)|syllabus", filename, flags=re.IGNORECASE)
        else ""
    )
    meta = {
        **meta,
        "parser": parser_label,
        "authority": authority,
        "pages": meta.get("pages") or meta.get("slides") or 0,
        "note": note,
        "filename": filename_key,
        "content_hash": digest,
        "converted_from": suffix if suffix in LEGACY_CONVERT_EXTS and parse_suffix != suffix else "",
    }

    incremental = previous is not None
    if previous is not None:
        resource = previous
        resource.kind = kind
        resource.title = Path(filename).stem[:60]
        resource.url = str(path)
        resource.license = "user-upload"
        resource.meta = meta
    else:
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
    _render_resource_pages(resource, blocks, meta, parse_path, parse_suffix, course_id)
    meta = dict(resource.meta or meta)

    # 解析是确定性工具；解析后的语义分析作为独立 Agent 产物进入共享黑板。
    upload_agent_task = None
    upload_agent_artifact = None
    if blocks:
        if progress:
            progress("analyze_material", f"正在分析《{filename_key}》的知识内容")
        from .agents.runtime import AgentRuntime
        from .agents.workers import SourceAnalyst

        agent_job = (
            db.query(BuildJob)
            .filter(
                BuildJob.course_id == course_id,
                BuildJob.status.in_(["waiting", "running"]),
            )
            .order_by(BuildJob.id.desc())
            .first()
        )
        if not agent_job:
            agent_job = BuildJob(course_id=course_id, status="running", phase="upload_agents")
            db.add(agent_job)
            db.commit()
        runtime = AgentRuntime(db, agent_job, course_id, max_workers=2)
        analyzed = runtime.run(
            f"upload-{resource.id}-{digest[:8]}-source-analysis",
            SourceAnalyst(),
            {
                "source": {
                    "title": Path(filename).stem,
                    "url": str(path),
                    "sections": [
                        {
                            "name": str(block.get("title") or f"第{block.get('page') or index + 1}部分"),
                            "body": str(block.get("text") or "")[:800],
                        }
                        for index, block in enumerate(blocks[:40])
                    ],
                }
            },
            scope=f"resource:{resource.id}",
            priority=90,
        )
        upload_agent_task = analyzed.task.task_key
        upload_agent_artifact = analyzed.artifact.artifact_key

    course = db.get(Course, course_id)
    concepts, concepts_created, derived, concept_map = _derive_structure(
        db, course, blocks, parse_suffix, course_id
    )

    if concepts_created:
        meta["derived_concepts"] = [
            {"code": item["code"], "name": item["name"], "slides": item["slides"]}
            for item in derived
        ]
        meta["structure_incorporated"] = True
        resource.meta = meta
    else:
        if incremental and parse_suffix in {
            ".pptx",
            ".docx",
            ".md",
            ".markdown",
            ".txt",
            ".html",
            ".htm",
            ".csv",
            ".xlsx",
        } and concepts:
            old_derived = old_meta.get("derived_concepts") or []
            new_derived = material_service.derive_concepts(blocks)
            if old_derived and len(old_derived) == len(new_derived):
                for old_item, new_item in zip(old_derived, new_derived):
                    concept = next(
                        (c for c in concepts if c.code == old_item.get("code")), None
                    )
                    if not concept:
                        continue
                    if concept.name != new_item["name"]:
                        concept.name = new_item["name"]
                        concept.keywords = material_service.concept_keywords(
                            new_item["name"]
                        )
                        stage = (
                            db.query(Stage)
                            .filter_by(course_id=course_id, concept_id=concept.id)
                            .first()
                        )
                        if stage:
                            for card in (
                                db.query(Card)
                                .filter_by(course_id=course_id, stage_id=stage.id)
                                .all()
                            ):
                                payload = dict(card.payload or {})
                                if card.type == "goal":
                                    payload["text"] = (
                                        f"学完这一节，能说清「{new_item['name']}」的要点。"
                                    )
                                    card.payload = payload
                                elif card.type == "summary":
                                    payload["text"] = (
                                        f"本关小结：{new_item['name']}。建议回到原文对应页再核对一遍。"
                                    )
                                    card.payload = payload
                    for slide in new_item["slides"]:
                        concept_map[slide] = concept.code
                meta["derived_concepts"] = [
                    {"code": item["code"], "name": item["name"], "slides": item["slides"]}
                    for item in new_derived
                ]
                resource.meta = meta

        # 自定义课已有关卡时，新资料自动补入新的知识点/关卡；不按上传顺序建先修。
        if course.pack_id == "custom" and concepts and blocks:
            concepts, augmented, aug_map, incorporated = _augment_structure(
                db,
                course,
                blocks,
                parse_suffix,
                Path(filename).stem,
                course_id,
            )
            if augmented:
                concepts_created += len(augmented)
                derived = augmented
                concept_map.update(aug_map)
            if incorporated:
                meta["derived_concepts"] = incorporated
            meta["structure_incorporated"] = True
            resource.meta = meta

    old_rows = (
        db.query(Evidence).filter_by(resource_id=resource.id).all()
        if incremental
        else []
    )
    old_exact: dict[tuple, list[Evidence]] = {}
    old_page_text: dict[tuple, list[Evidence]] = {}
    for row in old_rows:
        box = tuple(row.bbox) if row.bbox else None
        old_exact.setdefault((row.page, box, row.text), []).append(row)
        old_page_text.setdefault((row.page, row.text), []).append(row)
    used_ids: set[int] = set()
    removed_ids: set[int] = {row.id for row in old_rows}

    matched: dict[str, int] = {}
    unmatched = 0
    for block in blocks:
        code = concept_map.get(block["page"], "")
        if not code:
            code = match_concept(block["text"], concepts)
        if code:
            matched[code] = matched.get(code, 0) + 1
        else:
            unmatched += 1
        page_value = block["page"] if block.get("paged", True) else None
        locator = block.get("locator") or {}
        box = tuple(block["bbox"]) if block.get("bbox") else None
        row = None
        queue = old_exact.get((page_value, box, block["text"]))
        if queue:
            row = queue.pop(0)
        else:
            queue = old_page_text.get((page_value, block["text"]))
            while queue:
                candidate = queue.pop(0)
                if candidate.id not in used_ids:
                    row = candidate
                    break
        if row is not None:
            row.concept_code = code
            row.page = page_value
            row.bbox = block.get("bbox")
            row.text = block["text"]
            row.norm_text = block["text"]
            row.locator = locator
            row.version_hash = digest[:32]
            used_ids.add(row.id)
        else:
            row = Evidence(
                course_id=course_id,
                resource_id=resource.id,
                concept_code=code,
                page=page_value,
                bbox=block.get("bbox"),
                text=block["text"],
                norm_text=block["text"],
                locator=locator,
                version_hash=digest[:32],
            )
            db.add(row)
    for row in old_rows:
        if row.id not in used_ids:
            db.delete(row)
    db.flush()
    removed_ids -= used_ids

    if incremental and (removed_ids or old_rows):
        _refresh_citations(db, course_id, resource.id, removed_ids)

    question_total = 0
    stage_authored = 0
    if progress:
        progress("compile_material", f"已建立 {len(blocks)} 条证据，准备 {concepts_created} 个新增关卡")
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
                    "locator": e.locator or {},
                }
                for e in rows
            ]
            lecture = (
                db.query(Card)
                .filter_by(course_id=course_id, stage_id=stage.id, type="lecture")
                .first()
            )
            if lecture:
                payload = dict(lecture.payload or {})
                if not payload.get("citations"):
                    payload["citations"] = [
                        {
                            "evidence_id": e.id,
                            "page": e.page,
                            "bbox": e.bbox,
                            "locator": e.locator or {},
                            "quote": (e.text or "")[:160],
                        }
                        for e in rows[:3]
                    ]
                    lecture.payload = payload
            if llm.enabled() and getattr(course, "learning_mode", "source") != "source":
                from .agents.concept_team import run_concept_team

                if progress:
                    progress("compile_material", f"正在生成知识点《{concept.name}》的讲解、例题与练习")
                result = run_concept_team(
                    db,
                    agent_job,
                    course,
                    stage,
                    concept,
                    ev_payload,
                    per_concept,
                    root_dependencies=[upload_agent_task] if upload_agent_task else [],
                    root_artifacts=[upload_agent_artifact] if upload_agent_artifact else [],
                )
                question_total += result["questions"]
                if result["authored"]:
                    stage_authored += 1
                if not result["questions"]:
                    fallback = generation.author_stage(
                        db,
                        course,
                        stage,
                        concept,
                        ev_payload,
                        per_concept,
                        allow_content=False,
                    )
                    rule_total = fallback["questions"]
                    question_total += rule_total
                    if rule_total:
                        result["questions"] = rule_total
            else:
                if progress:
                    progress("compile_material", f"正在为知识点《{concept.name}》生成资料练习")
                result = generation.author_stage(
                    db,
                    course,
                    stage,
                    concept,
                    ev_payload,
                    per_concept,
                    allow_content=False,
                )
                question_total += result["questions"]
            cards_service.refresh_stage_estimate(db, stage, concept)
            if progress:
                progress("material_stage_ready", f"《{concept.name}》已准备好", {"stage_id": stage.id})

    if concepts_created:
        _record_job(
            db,
            course_id,
            [
                ("Miner", "structure", f"从资料抽取 {concepts_created} 个知识点", {"concepts": concepts_created}),
                ("Scout", "evidence", f"切出 {len(blocks)} 条证据块", {"blocks": len(blocks)}),
                (
                    "Composer",
                    "compile",
                    f"编排 {concepts_created} 个关卡"
                    + (f"；LLM 编撰 {stage_authored} 关" if stage_authored else ""),
                    {"stages": concepts_created, "llm_authored": stage_authored},
                ),
                (
                    "CrossChecker",
                    "verify",
                    (
                        f"生成并校验 {question_total} 道题；规则门/盲审/冲突辩论通过，引用入库"
                        if question_total
                        else (
                            "规则检查通过；关卡讲解引用已校验，题目生成需配置模型"
                            if stage_authored
                            else "规则检查通过；题目生成需配置模型（当前无题目）"
                        )
                    ),
                    {
                        "gates": ["citation", "structure"],
                        "questions": question_total,
                        "llm_authored": stage_authored,
                    },
                ),
            ],
            finish=not batch,
        )
    elif incremental:
        _record_job(
            db,
            course_id,
            [
                (
                    "Miner",
                    "structure",
                    f"重传资料：保留已有结构，增量重建 {len(blocks)} 条证据",
                    {"resource_id": resource.id, "incremental": True},
                ),
                (
                    "Scout",
                    "evidence",
                    f"更新 {len(blocks)} 条证据，替换 {len(removed_ids)} 条旧证据",
                    {"evidences": len(blocks), "removed": len(removed_ids)},
                ),
                (
                    "CrossChecker",
                    "verify",
                    "证据定位与引用检查通过（引用已随资料版本修正）",
                    {"gates": ["citation", "structure"]},
                ),
            ],
            finish=not batch,
        )
    if authority == "syllabus":
        syllabus_codes = {
            evidence.concept_code
            for evidence in db.query(Evidence).filter_by(resource_id=resource.id).all()
            if evidence.concept_code
        }
        for concept in db.query(Concept).filter_by(course_id=course_id).all():
            if concept.code in syllabus_codes:
                concept.weight = max(float(concept.weight or 0), 0.6)
    db.commit()
    return {
        "resource_id": resource.id,
        "evidences": len(blocks),
        "matched": matched,
        "unmatched": unmatched,
        "parser": parser,
        "concepts_created": concepts_created,
        "incremental": incremental,
        "deduplicated": False,
    }


def ingest_text(
    db: Session,
    course_id: int,
    title: str,
    text: str,
    *,
    progress=None,
    batch: bool = False,
) -> dict:
    """把直接输入的文字资料当作虚拟 txt 文件，复用完整的证据化/知识点链路。"""
    value = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not value:
        raise ValueError("文字资料为空")
    if len(value) > 200_000:
        raise ValueError("文字资料太长（最多 200,000 字）")
    name = re.sub(r'[\\/:*?"<>|\r\n]+', " ", title or "").strip(" .")
    name = name[:60] or "文字资料"
    return ingest_file(
        db,
        course_id,
        f"{name}.txt",
        value.encode("utf-8"),
        progress=progress,
        batch=batch,
    )


def ingest_pdf(db: Session, course_id: int, filename: str, payload: bytes) -> dict:
    return ingest_file(db, course_id, filename, payload)
