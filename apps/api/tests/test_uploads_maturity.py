"""② PPT/PDF 解析：OCR、真实坐标、标题合并与重传增量重建。"""
import shutil
import uuid
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import DATA_DIR
from app.main import app
from app.services import material, uploads


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def workdir():
    path = DATA_DIR / "test-work" / uuid.uuid4().hex
    path.mkdir(parents=True, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _pptx_bytes(slides: list[tuple[str, str]]) -> bytes:
    from pptx import Presentation

    prs = Presentation()
    for title, body in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    buffer = BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def _pptx_with_picture(workdir):
    from PIL import Image
    from pptx import Presentation
    from pptx.util import Inches

    image_buffer = BytesIO()
    Image.new("RGB", (300, 150), "white").save(image_buffer, format="PNG")
    image_buffer.seek(0)
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_picture(image_buffer, Inches(1), Inches(1), width=Inches(4))
    path = workdir / "picture.pptx"
    prs.save(path)
    return path


def test_pptx_image_ocr_maps_to_shape_bbox(workdir, monkeypatch):
    path = _pptx_with_picture(workdir)

    def fake_ocr(image):
        width, height = image.size
        return {
            "engine": "fake",
            "lines": [
                {
                    "text": "图片里的公式",
                    "bbox": [0, 0, width, height // 2],
                    "confidence": 0.95,
                }
            ],
        }

    monkeypatch.setattr(uploads.ocr, "ocr_image", fake_ocr)
    blocks, meta, parser = uploads.parse_pptx(path)
    image_blocks = [b for b in blocks if b.get("role") == "image_ocr"]
    assert image_blocks and image_blocks[0]["text"] == "图片里的公式"
    assert len(image_blocks[0]["bbox"]) == 4
    assert meta["images"] == 1
    assert meta["image_ocr_blocks"] == 1
    assert parser == "python-pptx"

    out_dir = workdir / "pages"
    uploads.render_pptx_pages(blocks, meta, out_dir, path)
    assert (out_dir / "slide-1.png").exists()


def test_pptx_without_ocr_does_not_fabricate_blocks(workdir, monkeypatch):
    path = _pptx_with_picture(workdir)
    monkeypatch.setattr(
        uploads.ocr, "ocr_image", lambda image: {"engine": None, "lines": []}
    )
    blocks, meta, _ = uploads.parse_pptx(path)
    assert not [b for b in blocks if b.get("role") == "image_ocr"]
    assert meta["image_ocr_blocks"] == 0


def test_pptx_without_title_placeholder_infers_title(workdir):
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    title = slide.shapes.add_textbox(Inches(1), Inches(0.5), Inches(6), Inches(0.6))
    title.text_frame.text = "条件概率"
    body = slide.shapes.add_textbox(Inches(1), Inches(1.4), Inches(6), Inches(2))
    body.text_frame.text = "条件概率是条件样本空间中的概率。"
    path = workdir / "textbox-title.pptx"
    prs.save(path)

    blocks, _meta, _parser = uploads.parse_pptx(path)
    titles = [block["text"] for block in blocks if block.get("role") == "title"]
    assert "条件概率" in titles
    assert all(
        block["text"] == "条件概率"
        for block in blocks
        if block.get("role") == "title"
    )


def test_pptx_multiline_text_upload_succeeds(client):
    course = client.post(
        "/courses",
        json={
            "subject": "线性代数",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()
    response = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "multiline.pptx",
                _pptx_bytes([("多行文本", "第一行\n第二行\n第三行")]),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["evidences"] >= 2


def test_pdf_ocr_adds_real_page_bbox(workdir, monkeypatch):
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    page = doc.new_page(width=300, height=400)
    page_width, page_height = page.rect.width, page.rect.height
    path = workdir / "scan.pdf"
    doc.save(path)
    doc.close()

    def fake_ocr(image):
        width, height = image.size
        return {
            "engine": "fake",
            "lines": [
                {
                    "text": "扫描页文字",
                    "bbox": [0, 0, width / 2, height / 4],
                    "confidence": 0.9,
                }
            ],
        }

    monkeypatch.setattr(uploads.ocr, "ocr_image", fake_ocr)
    blocks, parser = uploads.parse_pdf(path)
    assert parser == "pymupdf+ocr"
    ocr_blocks = [b for b in blocks if b.get("role") == "ocr"]
    assert ocr_blocks and ocr_blocks[0]["text"] == "扫描页文字"
    bbox = ocr_blocks[0]["bbox"]
    assert 0 <= bbox[0] < bbox[2] <= page_width
    assert 0 <= bbox[1] < bbox[3] <= page_height
    assert page_width > 0


def test_pdf_text_keeps_pymupdf_bbox(workdir):
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((40, 60), "This is a PDF text block for citation.")
    path = workdir / "text.pdf"
    doc.save(path)
    doc.close()

    blocks, parser = uploads.parse_pdf(path)
    assert parser == "pymupdf"
    assert blocks and blocks[0]["bbox"] and len(blocks[0]["bbox"]) == 4


def test_title_merge_and_normalization():
    blocks = [
        {"page": 1, "text": "第1章 矩阵与行列式", "role": "title", "bbox": [0, 0, 10, 10]},
        {"page": 1, "text": "矩阵是数表", "role": "body", "bbox": [0, 20, 10, 30]},
        {"page": 2, "text": "矩阵与行列式（续）", "role": "title", "bbox": [0, 0, 10, 10]},
        {"page": 2, "text": "行列式是一个数", "role": "body", "bbox": [0, 20, 10, 30]},
        {"page": 3, "text": "第2节 向量空间", "role": "title", "bbox": [0, 0, 10, 10]},
    ]
    derived = material.derive_concepts(blocks)
    assert [c["name"] for c in derived] == ["矩阵与行列式", "向量空间"]
    assert derived[0]["slides"] == [1, 2]


def test_reupload_is_incremental_and_keeps_progress(client):
    course = client.post(
        "/courses",
        json={
            "subject": "线性代数",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()
    cid = course["id"]
    original = _pptx_bytes(
        [
            ("矩阵与行列式", "矩阵是数表，行列式是一个数。"),
            ("向量空间", "向量空间对加法和数乘封闭。"),
        ]
    )
    files = {
        "file": (
            "linear.pptx",
            original,
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )
    }
    first = client.post(f"/courses/{cid}/resources/upload", files=files).json()
    assert first["resource"]["kind"] == "pptx"
    assert first["evidences"] >= 4
    resources_before = client.get(f"/courses/{cid}/resources").json()["resources"]
    evidences_before = client.get(f"/courses/{cid}/evidences").json()["evidences"]
    concepts_before = client.get(f"/courses/{cid}/concepts").json()["concepts"]
    assert len(resources_before) == 1

    # 推进学习游标，重传后必须保留。
    client.post(f"/courses/{cid}/events", json={"type": "skip"})
    cursor_before = client.get(f"/courses/{cid}/stages").json()["cursor"]
    assert cursor_before >= 1

    same = client.post(f"/courses/{cid}/resources/upload", files=files).json()
    assert same["resource"]["id"] == first["resource"]["id"]
    assert same["evidences"] == len(evidences_before)
    assert len(client.get(f"/courses/{cid}/resources").json()["resources"]) == 1

    changed = _pptx_bytes(
        [
            ("矩阵与行列式", "矩阵是数表；行列式按行展开。"),
            ("向量空间", "向量空间对加法和数乘封闭。"),
        ]
    )
    files_changed = {
        "file": (
            "linear.pptx",
            changed,
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )
    }
    second = client.post(f"/courses/{cid}/resources/upload", files=files_changed).json()
    assert second["resource"]["id"] == first["resource"]["id"]
    resources_after = client.get(f"/courses/{cid}/resources").json()["resources"]
    evidences_after = client.get(f"/courses/{cid}/evidences").json()["evidences"]
    concepts_after = client.get(f"/courses/{cid}/concepts").json()["concepts"]
    assert len(resources_after) == 1
    assert len(evidences_after) == len(evidences_before)
    assert [c["name"] for c in concepts_after] == [c["name"] for c in concepts_before]
    assert client.get(f"/courses/{cid}/stages").json()["cursor"] == cursor_before
    traces = client.get(f"/courses/{cid}/traces").json()["events"]
    assert any("重传资料" in event["message"] for event in traces)


def test_reupload_updates_affected_concept_titles(client):
    course = client.post(
        "/courses",
        json={
            "subject": "线性代数",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()
    cid = course["id"]
    first = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "titles.pptx",
                _pptx_bytes(
                    [
                        ("矩阵与行列式", "矩阵是数表。"),
                        ("向量空间", "向量空间对加法和数乘封闭。"),
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    ).json()
    assert [c["name"] for c in client.get(f"/courses/{cid}/concepts").json()["concepts"]] == [
        "矩阵与行列式",
        "向量空间",
    ]
    client.post(f"/courses/{cid}/events", json={"type": "skip"})
    cursor = client.get(f"/courses/{cid}/stages").json()["cursor"]

    second = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "titles.pptx",
                _pptx_bytes(
                    [
                        ("矩阵基础", "矩阵是数表。"),
                        ("向量空间", "向量空间对加法和数乘封闭。"),
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    ).json()
    assert second["resource"]["id"] == first["resource"]["id"]
    assert [c["name"] for c in client.get(f"/courses/{cid}/concepts").json()["concepts"]] == [
        "矩阵基础",
        "向量空间",
    ]
    assert client.get(f"/courses/{cid}/stages").json()["cursor"] == cursor
    assert len(client.get(f"/courses/{cid}/resources").json()["resources"]) == 1


def test_multiple_files_are_registered_separately(client):
    course = client.post(
        "/courses",
        json={
            "subject": "线性代数",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()
    cid = course["id"]
    first = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "one.pptx",
                _pptx_bytes([("矩阵与行列式", "矩阵是数表。")]),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    second = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "two.pptx",
                _pptx_bytes([("矩阵与行列式", "行列式按行展开。")]),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert first.status_code == 200 and second.status_code == 200
    resources = client.get(f"/courses/{cid}/resources").json()["resources"]
    assert {r["title"] for r in resources} == {"one", "two"}
    assert client.get(f"/courses/{cid}/concepts").json()["concepts"]


def test_upload_rejects_oversize_before_parsing(client, monkeypatch):
    from app.routers import uploads as uploads_router

    course = client.post(
        "/courses",
        json={
            "subject": "线性代数",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()
    monkeypatch.setattr(uploads_router, "MAX_TEXT_BYTES", 10)
    response = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={"file": ("big.pdf", b"x" * 100, "application/pdf")},
    )
    assert response.status_code == 413
