"""多格式学习资料解析：docx/doc/ppt/pptx/md/txt/html/csv/xlsx。"""
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import documents


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _course(client, subject: str = "线性代数") -> int:
    return client.post(
        "/courses",
        json={
            "subject": subject,
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()["id"]


def _docx_bytes() -> bytes:
    from docx import Document

    document = Document()
    document.add_heading("矩阵与行列式", level=1)
    document.add_paragraph("矩阵是数表，行列式是一个数。")
    document.add_heading("向量空间", level=1)
    document.add_paragraph("向量空间对加法和数乘封闭。")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "名称"
    table.cell(0, 1).text = "公式"
    table.cell(1, 0).text = "条件概率"
    table.cell(1, 1).text = "P(B|A)"
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pptx_bytes() -> bytes:
    from pptx import Presentation

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "逆向基础"
    slide.placeholders[1].text = "寄存器与栈帧。"
    buffer = BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def _xlsx_bytes() -> bytes:
    workbook = (
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="公式表" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData>'
        '<row r="1"><c r="A1" t="inlineStr"><is><t>名称</t></is></c>'
        '<c r="B1" t="inlineStr"><is><t>公式</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>条件概率</t></is></c>'
        '<c r="B2" t="inlineStr"><is><t>P(B|A)</t></is></c></row>'
        '</sheetData></worksheet>'
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", rels)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return buffer.getvalue()


def test_docx_upload_uses_headings_and_tables(client):
    cid = _course(client)
    response = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "linear.docx",
                _docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resource"]["kind"] == "docx"
    assert body["evidences"] >= 4
    concepts = client.get(f"/courses/{cid}/concepts").json()["concepts"]
    assert {"矩阵与行列式", "向量空间"} <= {c["name"] for c in concepts}
    evidences = client.get(f"/courses/{cid}/evidences").json()["evidences"]
    assert evidences
    assert evidences[0]["page"] is None
    assert evidences[0]["locator"]["kind"] == "docx"
    assert any(e["locator"].get("table") for e in evidences)


def test_direct_text_material_uses_headings_and_evidence(client):
    cid = _course(client, subject="笔记测试")
    text = (
        "# 条件概率\n\n"
        "条件概率定义为 P(B|A)=P(A∩B)/P(A)，要求 P(A)>0。\n\n"
        "# 全概率\n\n"
        "全概率公式把互斥分支的概率相加。"
    )
    response = client.post(
        f"/courses/{cid}/resources/text",
        json={"title": "概率论手写笔记", "text": text},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resource"]["kind"] == "txt"
    assert body["evidences"] >= 2
    concepts = client.get(f"/courses/{cid}/concepts").json()["concepts"]
    assert [item["name"] for item in concepts] == ["条件概率", "全概率"]
    evidences = client.get(f"/courses/{cid}/evidences").json()["evidences"]
    assert all(item["locator"]["kind"] == "text" for item in evidences)
    assert all(item["page"] is None for item in evidences)
    assert any(item["locator"].get("section") == 2 for item in evidences)

    repeated = client.post(
        f"/courses/{cid}/resources/text",
        json={"title": "概率论手写笔记", "text": text},
    )
    assert repeated.status_code == 200
    assert repeated.json()["deduplicated"] is True


def test_parse_plain_text_chapter_headings():
    from pathlib import Path
    import tempfile

    text = (
        "第1章 矩阵与行列式\n\n矩阵是数表。\n\n"
        "第2章 向量空间\n\n向量空间对加法和数乘封闭。"
    )
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "notes.txt"
        path.write_text(text, encoding="utf-8")
        blocks, meta, parser = documents.parse_text(path, display_name="课堂笔记")
    assert parser == "text"
    titles = [block["text"] for block in blocks if block["role"] == "title"]
    assert titles == ["第1章 矩阵与行列式", "第2章 向量空间"]
    assert meta["sections"] == 2
    assert meta["headings"] == 2


def test_markdown_txt_html_csv_upload(client):
    cases = [
        (
            "notes.md",
            "# 条件概率\n\n条件概率的定义。\n\n## 全概率\n\n全概率公式。\n".encode("utf-8"),
            "md",
            "条件概率",
            "markdown",
        ),
        # 文件名不能作为知识点/关卡名；无标题的 txt/csv 回退到科目名。
        ("notes.txt", "第一段正文。\n\n第二段正文。".encode("utf-8"), "txt", "线性代数", "text"),
        (
            "page.html",
            "<html><body><h1>标题一</h1><p>正文一</p></body></html>".encode("utf-8"),
            "html",
            "标题一",
            "html",
        ),
        ("sheet.csv", b"name,formula\ncond,P(B|A)\n", "csv", "线性代数", "csv"),
    ]
    for filename, payload, kind, concept_name, locator_kind in cases:
        cid = _course(client, subject="线性代数")
        response = client.post(
            f"/courses/{cid}/resources/upload",
            files={"file": (filename, payload, "application/octet-stream")},
        )
        assert response.status_code == 200, (filename, response.text)
        body = response.json()
        assert body["resource"]["kind"] == kind
        assert body["evidences"] >= 1
        concepts = client.get(f"/courses/{cid}/concepts").json()["concepts"]
        assert concept_name in {c["name"] for c in concepts}
        evidences = client.get(f"/courses/{cid}/evidences").json()["evidences"]
        assert evidences[0]["page"] is None
        assert evidences[0]["locator"]["kind"] == locator_kind


def test_xlsx_upload(client):
    cid = _course(client)
    response = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "formulas.xlsx",
                _xlsx_bytes(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resource"]["kind"] == "xlsx"
    assert body["evidences"] >= 2
    concepts = client.get(f"/courses/{cid}/concepts").json()["concepts"]
    assert "公式表" in {c["name"] for c in concepts}
    evidences = client.get(f"/courses/{cid}/evidences").json()["evidences"]
    assert evidences[0]["locator"]["kind"] == "xlsx"


def test_new_material_adds_stages_and_keeps_progress(client):
    cid = _course(client)
    first = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "part1.md",
                "# 矩阵\n\n矩阵是数表。\n".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert first.status_code == 200, first.text
    assert [c["name"] for c in client.get(f"/courses/{cid}/concepts").json()["concepts"]] == [
        "矩阵"
    ]
    client.post(f"/courses/{cid}/events", json={"type": "skip"})
    cursor = client.get(f"/courses/{cid}/stages").json()["cursor"]
    assert cursor >= 1

    second = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "part2.md",
                "# 向量空间\n\n向量空间对加法和数乘封闭。\n".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert second.status_code == 200, second.text
    assert second.json()["concepts_created"] == 1
    concepts = client.get(f"/courses/{cid}/concepts").json()["concepts"]
    assert {"矩阵", "向量空间"} <= {c["name"] for c in concepts}
    stages = client.get(f"/courses/{cid}/stages").json()
    assert len(stages["stages"]) == 2
    assert stages["cursor"] == cursor


def test_stage_order_follows_prerequisites_not_input_order():
    from app.services import material

    concepts = [
        {"code": "m1", "name": "后续知识", "slides": [1], "prereq_names": ["前置知识"]},
        {"code": "m2", "name": "前置知识", "slides": [2]},
    ]
    ordered, edges = material._order_concepts(
        concepts, {"前置知识": "m2", "后续知识": "m1"}
    )
    assert [c["name"] for c in ordered] == ["前置知识", "后续知识"]
    assert edges["m1"] == ["m2"]


def test_scheduler_uses_bkt_mastery_and_prerequisites(client):
    from app.core.db import SessionLocal
    from app.models.entities import Attempt, Concept, ConceptEdge, Question

    cid = _course(client, subject="路径测试")
    response = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "path.md",
                (
                    "# 前置知识\n\n"
                    "前置知识是后续学习的基础，需要先掌握核心概念、判断条件和基本步骤。\n\n"
                    "前置知识还包括概念之间的关系和适用条件。\n\n"
                    "# 后续知识\n\n"
                    "后续知识建立在前置知识之上，使用前置知识的定义和步骤解决更复杂的问题。\n"
                ).encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert response.status_code == 200, response.text
    stages = client.get(f"/courses/{cid}/stages").json()["stages"]
    assert len(stages) == 2
    db = SessionLocal()
    try:
        first = db.query(Concept).filter_by(course_id=cid, code=stages[0]["concept_code"]).first()
        second = db.query(Concept).filter_by(course_id=cid, code=stages[1]["concept_code"]).first()
        assert first and second
        questions = (
            db.query(Question)
            .filter_by(course_id=cid, concept_code=first.code)
            .limit(2)
            .all()
        )
        assert len(questions) >= 2
        db.add(ConceptEdge(course_id=cid, src=first.code, dst=second.code))
        for question in questions:
            db.add(
                Attempt(
                    course_id=cid,
                    question_id=question.id,
                    selected="a",
                    correct=True,
                    error_cause=None,
                    help_level=0,
                    independent=True,
                )
            )
        db.commit()
    finally:
        db.close()

    from app.services import knowledge_tracing

    with SessionLocal() as db:
        first_state = knowledge_tracing.concept_state(db, cid, first.code)
    assert knowledge_tracing.mastered(first_state)

    chosen = client.post(f"/courses/{cid}/next-stage/select").json()
    assert chosen["stage_id"] == stages[1]["stage_id"]
    assert chosen["reordered"] is True
    assert chosen["mastery_evidence"] == 0
    assert chosen["reason"]


def test_scheduler_respects_prerequisites_and_retest(client):
    from app.core.db import SessionLocal
    from app.models.entities import ConceptEdge, Stage, StudyState

    cid = _course(client)
    response = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "two.md",
                "# 前置知识\n\n先学这个。\n\n# 后续知识\n\n再学这个。\n".encode(
                    "utf-8"
                ),
                "text/markdown",
            )
        },
    )
    assert response.status_code == 200, response.text
    stages = client.get(f"/courses/{cid}/stages").json()["stages"]
    assert len(stages) == 2

    # 删除线性先修边，模拟两个独立关卡；把后一个标为待复测。
    db = SessionLocal()
    db.query(ConceptEdge).filter_by(course_id=cid).delete()
    second_stage = db.get(Stage, stages[1]["stage_id"])
    second_stage.status = "needs_retest"
    state = db.get(StudyState, cid)
    state.cursor = 0
    db.commit()
    db.close()

    selected = client.post(f"/courses/{cid}/next-stage/select").json()
    assert selected["stage_id"] == stages[1]["stage_id"]
    assert selected["reordered"] is True
    current = client.get(f"/courses/{cid}/current").json()
    assert current["stage_id"] == stages[1]["stage_id"]


def test_legacy_ppt_pipeline_uses_pure_python_converter(client, monkeypatch):
    def fake_convert(path, target_dir, digest):
        target = target_dir / f"{digest[:16]}.converted.pptx"
        target.write_bytes(_pptx_bytes())
        return target, "已用纯 Python ppt2pptx 转换后解析", "ppt2pptx"

    monkeypatch.setattr(documents, "convert_legacy", fake_convert)
    cid = _course(client, subject="逆向分析")
    response = client.post(
        f"/courses/{cid}/resources/upload",
        files={"file": ("legacy.ppt", b"legacy-ppt-binary", "application/vnd.ms-powerpoint")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resource"]["kind"] == "ppt"
    assert body["resource"]["parser"] == "ppt2pptx+python-pptx"
    assert body["evidences"] >= 2
    assert "逆向基础" in {
        c["name"] for c in client.get(f"/courses/{cid}/concepts").json()["concepts"]
    }
    assert body["resource"]["note"]


def test_delete_course_removes_related_data_and_upload_cache(client):
    from app.core.db import SessionLocal
    from app.models.entities import Course, Evidence, Stage, StudyState
    from app.services.uploads import UPLOAD_DIR

    cid = _course(client, subject="待删除主题")
    response = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "delete-me.md",
                "# 临时知识点\n\n删除主题时应清理这段内容。\n".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert response.status_code == 200, response.text
    assert client.post(f"/courses/{cid}/events", json={"type": "skip"}).status_code == 200
    assert (UPLOAD_DIR / str(cid)).exists()

    deleted = client.delete(f"/courses/{cid}")
    assert deleted.status_code == 200, deleted.text
    body = deleted.json()
    assert body["deleted"] is True
    assert body["course_id"] == cid
    assert body["files_deleted"] is True
    assert client.get(f"/courses/{cid}").status_code == 404
    assert cid not in {c["id"] for c in client.get("/courses").json()}
    assert not (UPLOAD_DIR / str(cid)).exists()

    db = SessionLocal()
    try:
        assert db.get(Course, cid) is None
        assert db.query(Evidence).filter_by(course_id=cid).count() == 0
        assert db.query(Stage).filter_by(course_id=cid).count() == 0
        assert db.get(StudyState, cid) is None
    finally:
        db.close()
