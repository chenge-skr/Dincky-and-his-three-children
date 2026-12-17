# -*- coding: utf-8 -*-
"""可移植文档解析。

直接解析：DOCX / Markdown / TXT / HTML / CSV / XLSX。
旧版二进制格式：DOC / PPT / XLS 先由纯 Python 依赖转换（msdoc2docx、ppt2pptx、msxls2xlsx），
不依赖本机 Office、COM 或 LibreOffice。

没有真实页码/坐标的格式绝不补造：block 带 ``paged=False``，Evidence 会存 page=None，
用 locator 记录章节/段落/表格/工作表位置。
"""
from __future__ import annotations

import csv
import re
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

MAX_BLOCK_CHARS = 1500
MAX_DOC_BLOCKS = 400

LEGACY_CONVERTERS = {
    ".doc": (".docx", "doc2docx", "msdoc2docx"),
    ".ppt": (".pptx", "ppt2pptx", "ppt2pptx"),
    ".xls": (".xlsx", "xls2xlsx", "msxls2xlsx"),
}
DOCUMENT_EXTS = {
    ".docx",
    ".doc",
    ".md",
    ".markdown",
    ".txt",
    ".html",
    ".htm",
    ".csv",
    ".xlsx",
    ".xls",
}

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_MD_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_TEXT_HEADING = re.compile(
    r"^(?:"
    r"第\s*[0-9一二三四五六七八九十百]+\s*[章节讲部分]\s*.*|"
    r"(?:Chapter|Lecture|Part)\s+\d+\b.*|"
    r"[一二三四五六七八九十]+\s*[、.．]\s*\S.*|"
    r"[（(][一二三四五六七八九十0-9]+[）)]\s*\S.*|"
    r"\d+(?:\.\d+){0,2}\s*[、.．)]\s*\S.*|"
    r"\d+(?:\.\d+)+\s+\S.*"
    r")$",
    re.I,
)


def _text_heading(line: str) -> tuple[str, int] | None:
    """识别直接输入文字里的 Markdown / 第X章 / 1.1 标题，供知识点切分使用。"""
    markdown = _MD_HEADING.match(line)
    if markdown:
        title = _strip_markdown_inline(markdown.group(2))
        if title:
            return title, len(markdown.group(1))
    stripped = (line or "").strip()
    if not stripped or len(stripped) > 48:
        return None
    if re.search(r"[。；，,！？!?]", stripped):
        return None
    if not _TEXT_HEADING.match(stripped):
        return None
    # “第1章”单独一行可以当标题，不能把“第1章 绪论”后面的正文粘在一起。
    return stripped[:120], 1


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _chunks(text: str, limit: int = MAX_BLOCK_CHARS) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    parts = re.split(r"(?<=[。；！？.!?;])\s*|\n+", text)
    chunks: list[str] = []
    current = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if current and len(current) + len(part) + 1 > limit:
            chunks.append(current)
            current = part
        else:
            current = f"{current} {part}".strip() if current else part
        while len(current) > limit:
            chunks.append(current[:limit])
            current = current[limit:]
    if current:
        chunks.append(current)
    return chunks


def make_blocks(
    section: int,
    text: str,
    role: str = "body",
    locator: dict | None = None,
) -> list[dict]:
    chunks = _chunks(text)
    blocks: list[dict] = []
    for index, chunk in enumerate(chunks):
        loc = dict(locator or {})
        if len(chunks) > 1:
            loc["chunk"] = index + 1
        blocks.append(
            {
                "page": section,
                "bbox": None,
                "text": chunk,
                "role": role,
                "paged": False,
                "locator": loc,
            }
        )
    return blocks


def _strip_markdown_inline(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[*_`~]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _add_fallback_title(
    blocks: list[dict],
    path: Path,
    title: str = "",
    display_name: str | None = None,
    kind: str = "document",
) -> list[dict]:
    if not blocks or any(block.get("role") == "title" for block in blocks):
        return blocks
    name = (title or display_name or path.stem or "课程资料").strip()[:80]
    section = blocks[0]["page"]
    title_block = {
        "page": section,
        "bbox": None,
        "text": name,
        "role": "title",
        "paged": False,
        "locator": {"kind": kind, "section": section, "title": name},
    }
    return [title_block, *blocks]


def parse_markdown(path: Path, display_name: str | None = None) -> tuple[list[dict], dict, str]:
    lines = _read_text(path).splitlines()
    blocks: list[dict] = []
    section = 1
    current_heading = ""
    in_code = False
    code_lines: list[str] = []
    paragraph: list[str] = []
    paragraph_line = 1

    def flush_paragraph() -> None:
        nonlocal paragraph
        if not paragraph:
            return
        text = "\n".join(paragraph).strip()
        paragraph = []
        if text:
            blocks.extend(
                make_blocks(
                    section,
                    text,
                    "body",
                    {
                        "kind": "markdown",
                        "section": section,
                        "line": paragraph_line,
                        "heading": current_heading,
                    },
                )
            )

    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            if in_code:
                if code_lines:
                    blocks.extend(
                        make_blocks(
                            section,
                            "\n".join(code_lines),
                            "body",
                            {
                                "kind": "markdown",
                                "section": section,
                                "line": line_no,
                                "heading": current_heading,
                                "code": True,
                            },
                        )
                    )
                code_lines = []
                in_code = False
            else:
                flush_paragraph()
                in_code = True
            continue
        if in_code:
            code_lines.append(line.rstrip())
            continue
        heading = _MD_HEADING.match(line)
        if heading:
            flush_paragraph()
            title = _strip_markdown_inline(heading.group(2))
            if not title:
                continue
            if blocks:
                section += 1
            current_heading = title
            blocks.extend(
                make_blocks(
                    section,
                    title,
                    "title",
                    {
                        "kind": "markdown",
                        "section": section,
                        "line": line_no,
                        "heading": title,
                        "level": len(heading.group(1)),
                    },
                )
            )
            continue
        if not stripped:
            flush_paragraph()
            continue
        if not paragraph:
            paragraph_line = line_no
        paragraph.append(line.rstrip())
    flush_paragraph()
    if in_code and code_lines:
        blocks.extend(
            make_blocks(
                section,
                "\n".join(code_lines),
                "body",
                {
                    "kind": "markdown",
                    "section": section,
                    "line": len(lines),
                    "heading": current_heading,
                    "code": True,
                },
            )
        )
    blocks = _add_fallback_title(
        blocks, path, display_name=display_name, kind="markdown"
    )
    meta = {"pages": 0, "sections": max(section, 1)}
    return blocks[:MAX_DOC_BLOCKS], meta, "markdown"


def parse_text(path: Path, display_name: str | None = None) -> tuple[list[dict], dict, str]:
    text = _read_text(path).replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines()
    blocks: list[dict] = []
    section = 1
    heading_count = 0
    current_heading = ""
    paragraph: list[str] = []
    paragraph_line = 1
    in_code = False
    code_lines: list[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph
        if not paragraph:
            return
        value = "\n".join(paragraph).strip()
        paragraph = []
        if value:
            blocks.extend(
                make_blocks(
                    section,
                    value,
                    "body",
                    {
                        "kind": "text",
                        "section": section,
                        "line": paragraph_line,
                        "heading": current_heading,
                    },
                )
            )

    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            flush_paragraph()
            if in_code and code_lines:
                blocks.extend(
                    make_blocks(
                        section,
                        "\n".join(code_lines),
                        "body",
                        {
                            "kind": "text",
                            "section": section,
                            "line": line_no,
                            "heading": current_heading,
                            "code": True,
                        },
                    )
                )
                code_lines = []
            in_code = not in_code
            continue
        if in_code:
            code_lines.append(line.rstrip())
            continue
        heading = _text_heading(line)
        if heading:
            flush_paragraph()
            if blocks:
                section += 1
            title, level = heading
            heading_count += 1
            current_heading = title
            blocks.extend(
                make_blocks(
                    section,
                    title,
                    "title",
                    {
                        "kind": "text",
                        "section": section,
                        "line": line_no,
                        "heading": title,
                        "level": level,
                    },
                )
            )
            continue
        if not stripped:
            flush_paragraph()
            continue
        if not paragraph:
            paragraph_line = line_no
        paragraph.append(line.rstrip())
    flush_paragraph()
    if in_code and code_lines:
        blocks.extend(
            make_blocks(
                section,
                "\n".join(code_lines),
                "body",
                {
                    "kind": "text",
                    "section": section,
                    "line": len(lines),
                    "heading": current_heading,
                    "code": True,
                },
            )
        )
    blocks = _add_fallback_title(blocks, path, display_name=display_name, kind="text")
    meta = {
        "pages": 0,
        "sections": max(section, 1),
        "headings": heading_count,
    }
    return blocks[:MAX_DOC_BLOCKS], meta, "text"


def _docx_heading_level(style_name: str) -> int:
    style = (style_name or "").strip()
    match = re.match(r"^(?:Heading|标题)\s*(\d+)", style, re.I)
    if match:
        return int(match.group(1))
    if style.lower() == "title" or style == "标题":
        return 1
    return 0


def parse_docx(path: Path, display_name: str | None = None) -> tuple[list[dict], dict, str]:
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except Exception as exc:  # noqa: BLE001
        return [], {"pages": 0, "sections": 0, "note": f"缺少 python-docx：{exc}"}, "none"

    document = Document(str(path))
    blocks: list[dict] = []
    section = 1
    current_heading = ""
    paragraph_index = 0
    table_index = 0

    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            text = (paragraph.text or "").strip()
            paragraph_index += 1
            if not text:
                continue
            style_name = paragraph.style.name if paragraph.style is not None else ""
            level = _docx_heading_level(style_name)
            if level:
                if blocks:
                    section += 1
                current_heading = text[:120]
                blocks.extend(
                    make_blocks(
                        section,
                        text,
                        "title",
                        {
                            "kind": "docx",
                            "section": section,
                            "paragraph": paragraph_index,
                            "heading": current_heading,
                            "level": level,
                        },
                    )
                )
            else:
                blocks.extend(
                    make_blocks(
                        section,
                        text,
                        "body",
                        {
                            "kind": "docx",
                            "section": section,
                            "paragraph": paragraph_index,
                            "heading": current_heading,
                        },
                    )
                )
        elif tag == "tbl":
            table_index += 1
            table = Table(child, document)
            rows: list[str] = []
            for row in table.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    rows.append(" | ".join(cells))
            text = "\n".join(rows).strip()
            if text:
                blocks.extend(
                    make_blocks(
                        section,
                        text,
                        "table",
                        {
                            "kind": "docx",
                            "section": section,
                            "table": table_index,
                            "heading": current_heading,
                        },
                    )
                )
    core_title = ""
    try:
        core_title = (document.core_properties.title or "").strip()
    except Exception:  # noqa: BLE001
        pass
    blocks = _add_fallback_title(
        blocks, path, core_title, display_name=display_name, kind="docx"
    )
    meta = {
        "pages": 0,
        "sections": max(section, 1),
        "paragraphs": paragraph_index,
        "tables": table_index,
    }
    return blocks[:MAX_DOC_BLOCKS], meta, "python-docx"


class _HtmlBlocks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[dict] = []
        self.section = 1
        self.heading = ""
        self.buffer: list[str] = []
        self.tag: str | None = None
        self.skip = 0

    def _flush(self) -> None:
        if not self.tag:
            self.buffer = []
            return
        raw = "".join(self.buffer)
        self.buffer = []
        text = re.sub(r"[ \t\r\f\v]+", " ", raw)
        text = re.sub(r"\n\s*\n+", "\n", text).strip()
        tag = self.tag
        self.tag = None
        if not text:
            return
        if tag.startswith("h") and tag[1:].isdigit():
            if self.blocks:
                self.section += 1
            self.heading = text[:120]
            self.blocks.extend(
                make_blocks(
                    self.section,
                    text,
                    "title",
                    {
                        "kind": "html",
                        "section": self.section,
                        "heading": self.heading,
                        "level": int(tag[1:]),
                    },
                )
            )
        else:
            self.blocks.extend(
                make_blocks(
                    self.section,
                    text,
                    "body",
                    {
                        "kind": "html",
                        "section": self.section,
                        "heading": self.heading,
                        "tag": tag,
                    },
                )
            )

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in {"script", "style", "noscript"}:
            self.skip += 1
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "td", "th"}:
            self._flush()
            self.tag = tag
        elif tag == "br" and self.tag:
            self.buffer.append("\n")

    def handle_data(self, data):
        if self.skip or not self.tag:
            return
        self.buffer.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style", "noscript"}:
            if self.skip:
                self.skip -= 1
            return
        if self.tag == tag:
            self._flush()

    def close(self):
        self._flush()
        super().close()


def parse_html(path: Path, display_name: str | None = None) -> tuple[list[dict], dict, str]:
    parser = _HtmlBlocks()
    parser.feed(_read_text(path))
    parser.close()
    blocks = _add_fallback_title(parser.blocks, path, display_name=display_name, kind="html")
    return blocks[:MAX_DOC_BLOCKS], {"pages": 0, "sections": max(parser.section, 1)}, "html"


def parse_csv(path: Path, display_name: str | None = None) -> tuple[list[dict], dict, str]:
    text = _read_text(path)
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(StringIO(text), dialect)
    rows: list[str] = []
    for index, row in enumerate(reader, 1):
        cells = [str(cell).strip() for cell in row]
        if any(cells):
            rows.append(" | ".join(cells))
    blocks = make_blocks(
        1,
        "\n".join(rows),
        "table",
        {"kind": "csv", "section": 1, "rows": len(rows)},
    )
    blocks = _add_fallback_title(blocks, path, display_name=display_name, kind="csv")
    return blocks[:MAX_DOC_BLOCKS], {"pages": 0, "sections": 1, "rows": len(rows)}, "csv"


def _xml_text(node) -> str:
    return "".join(part.text or "" for part in node.iter() if part.tag.endswith("}t"))


def parse_xlsx(path: Path, display_name: str | None = None) -> tuple[list[dict], dict, str]:
    blocks: list[dict] = []
    sheet_count = 0
    try:
        with ZipFile(path) as archive:
            names = set(archive.namelist())
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                for item in root:
                    shared.append(_xml_text(item))
            rels: dict[str, str] = {}
            rel_path = "xl/_rels/workbook.xml.rels"
            if rel_path in names:
                rel_root = ET.fromstring(archive.read(rel_path))
                for rel in rel_root:
                    rel_id = rel.get("Id")
                    target = rel.get("Target")
                    if rel_id and target:
                        rels[rel_id] = target
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            sheet_nodes = workbook.findall(f".//{{{_MAIN}}}sheet")
            for sheet_index, sheet in enumerate(sheet_nodes, 1):
                name = (sheet.get("name") or f"Sheet{sheet_index}").strip()
                rid = sheet.get(f"{{{_REL}}}id")
                target = rels.get(rid or "")
                if not target:
                    continue
                if target.startswith("/"):
                    target = target.lstrip("/")
                elif not target.startswith("xl/"):
                    target = "xl/" + target
                target = re.sub(r"/\.\./", "/", target)
                if target not in names:
                    continue
                sheet_count += 1
                blocks.extend(
                    make_blocks(
                        sheet_count,
                        name,
                        "title",
                        {"kind": "xlsx", "sheet": name, "sheet_index": sheet_count},
                    )
                )
                root = ET.fromstring(archive.read(target))
                rows: list[str] = []
                row_numbers: list[int] = []
                for row in root.findall(f".//{{{_MAIN}}}row"):
                    values: list[str] = []
                    for cell in row.findall(f"{{{_MAIN}}}c"):
                        cell_type = cell.get("t")
                        value_node = cell.find(f"{{{_MAIN}}}v")
                        value = value_node.text if value_node is not None else ""
                        if cell_type == "s" and str(value).strip().isdigit():
                            idx = int(str(value).strip())
                            value = shared[idx] if 0 <= idx < len(shared) else ""
                        elif cell_type == "inlineStr":
                            value = _xml_text(cell)
                        elif cell_type == "b":
                            value = "TRUE" if str(value).strip() == "1" else "FALSE"
                        elif not value:
                            formula = cell.find(f"{{{_MAIN}}}f")
                            if formula is not None and formula.text:
                                value = f"={formula.text}"
                        if str(value).strip():
                            values.append(str(value).strip())
                    if values:
                        rows.append(" | ".join(values))
                        row_numbers.append(int(row.get("r"))) if (row.get("r") or "").isdigit() else row_numbers.append(len(rows))
                if rows:
                    blocks.extend(
                        make_blocks(
                            sheet_count,
                            "\n".join(rows),
                            "table",
                            {
                                "kind": "xlsx",
                                "sheet": name,
                                "sheet_index": sheet_count,
                                "rows": len(rows),
                                "first_row": row_numbers[0],
                            },
                        )
                    )
    except Exception as exc:  # noqa: BLE001
        return [], {"pages": 0, "sections": 0, "note": f"Excel 解析失败：{exc}"}, "none"
    if not blocks:
        blocks = _add_fallback_title(blocks, path, display_name=display_name, kind="xlsx")
    meta = {"pages": 0, "sections": max(sheet_count, 1), "sheets": sheet_count}
    return blocks[:MAX_DOC_BLOCKS], meta, "xlsx-stdlib"


def convert_legacy(path: Path, target_dir: Path, digest: str) -> tuple[Path | None, str, str]:
    """把旧版 doc/ppt/xls 转成新格式，返回 (转换后路径, 说明, 转换器名)。

    转换器都是可随 requirements 安装的纯 Python 包，不需要机器级 Office。
    """
    suffix = path.suffix.lower()
    if suffix not in LEGACY_CONVERTERS:
        return path, "", ""
    out_suffix, import_name, package_name = LEGACY_CONVERTERS[suffix]
    target = target_dir / f"{digest[:16]}.converted{out_suffix}"
    try:
        target.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        if suffix == ".doc":
            from doc2docx import convert as converter  # type: ignore

            converter(str(path), str(target))
        elif suffix == ".ppt":
            from ppt2pptx import convert as converter  # type: ignore

            converter(str(path), str(target))
        elif suffix == ".xls":
            from xls2xlsx import convert as converter  # type: ignore

            try:
                converter(str(path), str(target), overwrite=True)
            except TypeError:
                converter(str(path), str(target))
        else:  # pragma: no cover - 由 LEGACY_CONVERTERS 限定
            return None, f"不支持转换 {suffix}", ""
    except ImportError:
        return None, f"缺少转换依赖 {package_name}，请先安装 requirements.txt", ""
    except Exception as exc:  # noqa: BLE001
        return None, f"旧版 {suffix} 转换失败（可用 Office/WPS 另存为 {out_suffix}）：{exc}"[:300], ""
    if not target.exists() or target.stat().st_size == 0:
        return None, f"旧版 {suffix} 转换结果为空，请另存为 {out_suffix}", ""
    return target, f"已用纯 Python {import_name} 转换为 {out_suffix} 后解析", import_name
