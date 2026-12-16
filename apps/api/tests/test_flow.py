"""S0 冒烟：建课 → 首卡 → 答错 → 补救 → 复测 → 雷达。"""

import pytest
from fastapi.testclient import TestClient
from pathlib import Path

from app.core.db import Base, SessionLocal, engine
from app.main import app
from app.models.entities import Question


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def _answer_options(question_id: int) -> tuple[str, str]:
    with SessionLocal() as db:
        question = db.get(Question, question_id)
        assert question is not None
        right = next(o["id"] for o in question.options if o.get("correct"))
        wrong = next(o["id"] for o in question.options if not o.get("correct"))
        return right, wrong


def _next_question(client, cid):
    for _ in range(30):
        cur = client.get(f"/courses/{cid}/current").json()
        if cur["finished"] or cur["card"]["type"] == "question":
            return cur
        client.post(f"/courses/{cid}/events", json={"type": "skip"})
    raise AssertionError("没有找到题目卡")


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_build_progress(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    body = client.get(f"/courses/{cid}/build").json()
    assert body["ready"] is True
    assert [s["key"] for s in body["steps"]] == ["scope", "match", "stage"]
    assert body["first_stage_id"] is not None


def test_retest_always_available(client):
    """速成模式每关只放 1 题，答错后仍必须有替补题可复测。"""
    cid = client.post(
        "/courses", json={"mode": "fast", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    cur = _next_question(client, cid)
    payload = cur["card"]["payload"]
    _, wrong = _answer_options(payload["question_id"])
    res = client.post(
        f"/courses/{cid}/events",
        json={"type": "answer", "question_id": payload["question_id"], "selected": wrong},
    ).json()
    inserted = res["inserted"]
    assert any(c["type"] == "remedy" for c in inserted)
    retest = [c for c in inserted if c["type"] == "question"]
    assert len(retest) == 1


def test_prereq_descent(client):
    """同一知识点连续两轮不过 → 退到前置概念，原关标待复测。"""
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]

    # 找到“全概率公式”这一关的题（它有前置：条件概率）
    payload = None
    for _ in range(80):
        cur = client.get(f"/courses/{cid}/current").json()
        if cur["finished"]:
            break
        p = cur["card"]["payload"]
        if cur["card"]["type"] == "question" and p.get("concept_code") == "total_prob":
            payload = p
            break
        client.post(f"/courses/{cid}/events", json={"type": "skip"})
    assert payload, "没走到全概率公式的题"

    qid = payload["question_id"]
    _, wrong = _answer_options(qid)

    first = client.post(
        f"/courses/{cid}/events",
        json={"type": "answer", "question_id": qid, "selected": wrong},
    ).json()
    assert first["descent"] is None
    assert any(c["type"] == "remedy" for c in first["inserted"])

    second = client.post(
        f"/courses/{cid}/events",
        json={"type": "answer", "question_id": qid, "selected": wrong},
    ).json()
    assert second["descent"] is not None
    assert any(c["type"] == "prereq" for c in second["inserted"])
    retest = [c for c in second["inserted"] if c["type"] == "question"]
    assert retest and retest[0]["payload"].get("needs_retest") is True

    stages = client.get(f"/courses/{cid}/stages").json()["stages"]
    target = next(s for s in stages if s["concept_code"] == "total_prob")
    assert target["needs_retest"] is True


def test_daily_budget(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 5}
    ).json()["id"]
    res = None
    for _ in range(3):
        res = client.post(f"/courses/{cid}/events", json={"type": "skip"}).json()
    assert res["today"]["used_minutes"] == 6
    assert res["today"]["exhausted"] is True

    today = client.get(f"/courses/{cid}/today").json()
    assert today["remaining_minutes"] == 0
    assert today["daily_minutes"] == 5


def test_rule_engine_numeric():
    from app.services.debate import arithmetic_defects

    assert arithmetic_defects("0.40×0.30=0.12") == []
    bad = arithmetic_defects("0.12/0.20=0.70")
    assert bad and bad[0]["type"] == "numeric_mismatch"


def test_duplicate_debate_rejected():
    from types import SimpleNamespace

    from app.services.debate import _judge, text_similarity

    assert text_similarity("答案是 0.12，因为条件概率定义", "答案是 0.12 因为条件概率定义") > 0.9

    evidence = SimpleNamespace(id=1, text="条件概率定义 P(B|A)=P(A∩B)/P(A)")
    rounds = [
        {
            "round": 1,
            "arguments": [
                {"side": "pro", "text": "答案是 0.12", "cites": [1], "quotes": []},
                {"side": "con", "text": "答案是 0.12", "cites": [1], "quotes": []},
            ],
        }
    ]
    verdict = _judge(SimpleNamespace(stem="q"), [evidence], rounds)
    assert "duplicate_arguments" in {d["type"] for d in verdict["defects"]}
    assert verdict["decision"] == "reject"


def test_derivation_check(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    questions = client.get(f"/courses/{cid}/questions").json()["questions"]
    q = next(
        x for x in questions if x["has_derivation"] and "P(A)=0.40" in x["stem"]
    )

    good = client.post(
        f"/courses/{cid}/derivations",
        json={
            "question_id": q["id"],
            "steps": [
                "P(A∩B)=P(A)*P(B|A)",
                "P(A∩B)=0.40*0.30",
                "P(A∩B)=0.12",
            ],
        },
    ).json()
    assert good["verdict"] == "pass"
    assert good["first_bad_index"] is None

    # 第一步写错：用条件概率代替乘法公式，后面步骤都对
    bad = client.post(
        f"/courses/{cid}/derivations",
        json={
            "question_id": q["id"],
            "steps": [
                "P(A∩B)=P(B|A)",
                "P(A∩B)=0.40*0.30",
                "P(A∩B)=0.12",
            ],
        },
    ).json()
    assert bad["verdict"] == "repair"
    assert bad["first_bad_index"] == 0
    assert bad["counterfactual"]["available"] is True
    assert bad["counterfactual"]["still_ok"] is True
    assert "P(A)*P(B|A)" in bad["counterfactual"]["fixed_step"]

    # 不是等式 / 用了未给出的量
    nope = client.post(
        f"/courses/{cid}/derivations",
        json={"question_id": q["id"], "steps": ["P(A∩B) 等于 0.12"]},
    ).json()
    assert nope["steps"][0]["status"] == "not_equation"
    unknown = client.post(
        f"/courses/{cid}/derivations",
        json={"question_id": q["id"], "steps": ["P(A∩B)=P(C)*P(D)"]},
    ).json()
    assert unknown["steps"][0]["status"] == "unknown_symbol"


def test_calibration_elo_and_rework(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    before = client.get(f"/courses/{cid}/calibration").json()
    theta0 = before["theta"]
    assert before["recommendation"] is not None

    cur = _next_question(client, cid)
    payload = cur["card"]["payload"]
    right, _ = _answer_options(payload["question_id"])

    res = client.post(
        f"/courses/{cid}/events",
        json={"type": "answer", "question_id": payload["question_id"], "selected": right},
    ).json()
    assert res["ability"]["theta_after"] > theta0
    assert res["ability"]["difficulty_after"] < res["ability"]["difficulty_before"]

    # 连续答对同一道题，题目难度被压低，偏离先验 ≥20 分 → 待回炉
    for _ in range(3):
        client.post(
            f"/courses/{cid}/events",
            json={"type": "answer", "question_id": payload["question_id"], "selected": right},
        )
    after = client.get(f"/courses/{cid}/calibration").json()
    assert after["theta"] > theta0
    item = next(i for i in after["items"] if i["question_id"] == payload["question_id"])
    assert item["attempts"] == 4
    assert item["needs_rework"] is True
    assert after["rework_count"] >= 1


def test_evidence_region(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    evidences = client.get(f"/courses/{cid}/evidences").json()["evidences"]
    assert evidences
    target = next(e for e in evidences if e["page"] == 2)
    assert len(target["bbox"]) == 4
    assert target["image_url"].endswith("lecture-p2.png")
    one = client.get(f"/courses/{cid}/evidences/{target['id']}").json()
    assert one["id"] == target["id"]
    assert one["text"] == target["text"]


def test_qa_cite_or_decline(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]

    answered = client.post(
        f"/courses/{cid}/messages", json={"question": "条件概率的定义是什么？"}
    ).json()
    assert answered["declined"] is False
    assert answered["citations"]
    assert answered["citations"][0]["page"] == 2

    # 独立性目前没有证据：拒答 + 记缺口（概念靠关键词识别）
    declined = client.post(
        f"/courses/{cid}/messages", json={"question": "独立性怎么判断？"}
    ).json()
    assert declined["declined"] is True
    assert declined["concept_code"] == "independence"

    coverage = client.get(f"/courses/{cid}/coverage").json()
    row = next(r for r in coverage["rows"] if r["code"] == "independence")
    assert row["gap_signals"] >= 1

    history = client.get(f"/courses/{cid}/messages").json()["messages"]
    assert len(history) >= 4

    # 拒答后已自动换源：再问一次应当能答
    answered_again = client.post(
        f"/courses/{cid}/messages", json={"question": "独立性怎么判断？"}
    ).json()
    assert answered_again["declined"] is False
    assert answered_again["citations"]


def test_second_course_share_handoff(client):
    packs = client.get("/packs").json()["packs"]
    ids = {p["id"] for p in packs}
    assert {"probability-v1", "assembly-v1"} <= ids

    asm = client.post(
        "/courses",
        json={
            "pack_id": "assembly-v1",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()
    assert asm["subject"] == "汇编语言"
    asm_plan = client.get(f"/courses/{asm['id']}/plan").json()
    assert len(asm_plan["concepts"]) == 2
    asm_stages = client.get(f"/courses/{asm['id']}/stages").json()["stages"]
    assert len(asm_stages) == 2

    prob = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()
    cur = _next_question(client, prob["id"])
    payload = cur["card"]["payload"]
    _, wrong = _answer_options(payload["question_id"])
    client.post(
        f"/courses/{prob['id']}/events",
        json={"type": "answer", "question_id": payload["question_id"], "selected": wrong},
    )

    # 课程隔离：概率论有了证据，汇编课仍然全部未测
    asm_mastery = client.get(f"/courses/{asm['id']}/mastery").json()["dimensions"]
    assert all(not v["tested"] for v in asm_mastery.values())
    prob_mastery = client.get(f"/courses/{prob['id']}/mastery").json()["dimensions"]
    assert any(v["tested"] for v in prob_mastery.values())

    share = client.post(f"/courses/{prob['id']}/shares").json()
    doc = client.get(f"/shares/{share['token']}").json()
    assert doc["subject"] == "概率论"
    assert len(doc["stages"]) == 4
    assert "计算推导" in doc["mastery"]

    handoff = client.post(f"/courses/{prob['id']}/handoff").json()
    state = client.get(f"/handoff/{handoff['token']}").json()
    assert state["course_id"] == prob["id"]
    assert state["stage_id"] is not None
    assert client.get("/handoff/not-a-token").status_code == 404


def test_terms_lists(client):
    prob = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()
    terms = client.get(f"/courses/{prob['id']}/terms").json()["terms"]
    assert len(terms) >= 5
    assert any(t["zh"] == "条件概率" and "conditional" in t["en"] for t in terms)

    asm = client.post(
        "/courses",
        json={"pack_id": "assembly-v1", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    asm_terms = client.get(f"/courses/{asm['id']}/terms").json()["terms"]
    assert any(t["zh"] == "寻址方式" for t in asm_terms)


def test_list_courses(client):
    client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    )
    rows = client.get("/courses").json()
    assert len(rows) >= 1
    assert {"id", "subject", "mode"} <= set(rows[0].keys())


def test_custom_course_and_pptx_video_upload(client):
    course = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    assert course["subject"] == "线性代数"
    assert course["pack_id"] == "custom"
    assert client.get(f"/courses/{course['id']}/stages").json()["stages"] == []
    assert client.get(f"/courses/{course['id']}/plan").json()["concepts"] == []

    from io import BytesIO

    from pptx import Presentation

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "矩阵与行列式"
    slide.placeholders[1].text = "行列式按行展开"
    buffer = BytesIO()
    prs.save(buffer)
    res = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "linear.pptx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["resource"]["kind"] == "pptx"
    assert body["evidences"] >= 1

    video = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={"file": ("lecture.mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64, "video/mp4")},
    )
    assert video.status_code == 200, video.text
    assert video.json()["resource"]["kind"] == "video"
    assert video.json()["evidences"] == 0


def test_custom_course_pptx_builds_structure(client):
    from io import BytesIO

    from pptx import Presentation

    course = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()

    prs = Presentation()
    for title, body in [("矩阵与行列式", "矩阵是数表，行列式是一个数。"), ("向量空间", "向量空间对加法和数乘封闭。")]:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    buffer = BytesIO()
    prs.save(buffer)

    res = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "linear.pptx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["concepts_created"] == 2

    concepts = client.get(f"/courses/{course['id']}/concepts").json()["concepts"]
    assert [c["name"] for c in concepts] == ["矩阵与行列式", "向量空间"]
    stages = client.get(f"/courses/{course['id']}/stages").json()["stages"]
    assert len(stages) == 2
    assert stages[0]["status"] == "current"

    evidences = client.get(f"/courses/{course['id']}/evidences").json()["evidences"]
    assert evidences
    target = evidences[0]
    assert len(target["bbox"]) == 4
    assert target["page_w"] and target["page_h"]
    assert "/pages/" in target["image_url"]
    image_url = target["image_url"].replace("/api", "", 1)
    assert client.get(image_url).status_code == 200

    traces = client.get(f"/courses/{course['id']}/traces").json()["events"]
    assert any(e["agent"] == "Miner" for e in traces)

    # 讲义卡带引用定位器（无 key 也要有，点开能定位）
    lecture_citations = None
    kinds = []
    for _ in range(3):
        cur = client.get(f"/courses/{course['id']}/current").json()
        if not cur["card"]:
            break
        kinds.append(cur["card"]["type"])
        if cur["card"]["type"] == "lecture":
            lecture_citations = cur["card"]["payload"].get("citations")
        client.post(f"/courses/{course['id']}/events", json={"type": "skip"})
    assert kinds[:2] == ["goal", "lecture"]
    assert lecture_citations and lecture_citations[0]["evidence_id"]


def test_question_parse_repairs_duplicate_correct():
    from app.services.generation import parse_questions

    parsed = parse_questions(
        {
            "questions": [
                {
                    "stem": "矩阵是什么？",
                    "options": [
                        {"id": "a", "text": "数表", "correct": True},
                        {"id": "b", "text": "一个数", "correct": True},
                        {"id": "c", "text": "方程", "correct": False, "error_cause": "other"},
                    ],
                }
            ]
        }
    )
    assert len(parsed) == 1
    assert sum(1 for o in parsed[0]["options"] if o["correct"]) == 1


def test_force_custom_skips_same_name_preset_pack(client):
    preset = client.post(
        "/courses",
        json={"subject": "汇编语言", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    assert preset["pack_id"] == "assembly-v1"

    custom = client.post(
        "/courses",
        json={
            "subject": "汇编语言",
            "force_custom": True,
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()
    assert custom["pack_id"] == "custom"
    resources = client.get(f"/courses/{custom['id']}/resources").json()["resources"]
    assert all(r["kind"] != "preset" for r in resources)


def test_terms_generate_from_uploaded_materials(client, monkeypatch):
    from app.services import llm

    cid = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()["id"]
    upload = client.post(
        f"/courses/{cid}/resources/upload",
        files={
            "file": (
                "linear.md",
                "# 矩阵\n\n矩阵是一个按行列排列的数表。\n\n# 行列式\n\n行列式是对应方阵的一个数。\n".encode(
                    "utf-8"
                ),
                "text/markdown",
            )
        },
    )
    assert upload.status_code == 200, upload.text

    calls = {"n": 0}
    monkeypatch.setattr(llm, "enabled", lambda: True)

    def fake(system, user, timeout=40.0, max_tokens=None):
        calls["n"] += 1
        assert "术语" in system
        assert "矩阵" in user
        return {
            "terms": [
                {"zh": "矩阵", "en": "matrix", "note": "按行列排列的数表，是线性代数的基本对象。"},
                {"zh": "行列式", "en": "determinant", "note": "对应方阵的一个数，用来判断可逆性等。"},
            ]
        }

    monkeypatch.setattr(llm, "chat_json", fake)
    first = client.get(f"/courses/{cid}/terms").json()
    assert first["source"] == "uploads"
    assert first["generated_by"] == "llm"
    assert first["cached"] is False
    assert {t["zh"] for t in first["terms"]} == {"矩阵", "行列式"}
    assert first["terms"][0]["note"]

    second = client.get(f"/courses/{cid}/terms").json()
    assert second["cached"] is True
    assert calls["n"] == 1


def test_terms_fallback_to_preset_materials(client):
    course = client.post(
        "/courses",
        json={"subject": "概率论", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    assert course["pack_id"] == "probability-v1"
    result = client.get(f"/courses/{course['id']}/terms").json()
    assert result["source"] == "preset"
    assert result["generated_by"] == "preset"
    assert result["terms"]


def test_terms_fallback_keeps_bilingual_preset_after_upload(client):
    """离线时给预置课传补充资料，不把双语术语退化成只有中文的知识点名。"""
    sample = Path(__file__).resolve().parents[3] / "fixtures" / "uploads" / "sample-syllabus.pdf"
    if not sample.exists():
        pytest.skip("缺少示例 PDF")
    cid = client.post(
        "/courses",
        json={"subject": "概率论", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()["id"]
    with open(sample, "rb") as fh:
        upload = client.post(
            f"/courses/{cid}/resources/upload",
            files={"file": ("sample-syllabus.pdf", fh, "application/pdf")},
        )
    assert upload.status_code == 200, upload.text
    result = client.get(f"/courses/{cid}/terms").json()
    assert result["terms"]
    assert any(
        term["zh"] == "条件概率" and "conditional" in term["en"]
        for term in result["terms"]
    )


def test_formal_derivation_subject_flag(client):
    assembly = client.post(
        "/courses",
        json={"subject": "汇编语言", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    assert assembly["supports_derivation"] is False

    math = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    assert math["supports_derivation"] is True

    probability = client.post(
        "/courses",
        json={"subject": "概率论", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    assert probability["supports_derivation"] is True


def test_admin_questions_are_filtered():
    from app.services.generation import is_admin_question
    from app.services.uploads import _is_generic_concept_name

    assert is_admin_question(
        {"stem": "根据课程信息，下列哪一项是主讲人？", "options": []}
    )
    assert is_admin_question(
        {"stem": "该课程的英文名称是什么？", "options": []}
    )
    assert is_admin_question(
        {"stem": "学习本课程的教学目的之一是？", "options": []}
    )
    assert not is_admin_question(
        {
            "stem": "关于“软件逆向分析”这一概念，下列说法最符合定义的是？",
            "options": [{"text": "从可执行程序出发分析结构和行为"}],
        }
    )
    assert _is_generic_concept_name("主讲人介绍")
    assert _is_generic_concept_name("课程名称：概率论")
    assert not _is_generic_concept_name("条件概率")


def test_llm_question_keeps_generated_remedy():
    from app.services.generation import parse_questions

    parsed = parse_questions(
        {
            "questions": [
                {
                    "stem": "矩阵是什么？",
                    "options": [
                        {"id": "a", "text": "数表", "correct": True},
                        {
                            "id": "b",
                            "text": "一个数",
                            "correct": False,
                            "error_cause": "confuse",
                            "remedy_title": "别把矩阵当成单个数",
                            "remedy": "矩阵是按行列排列的数表，要同时看它的行和列。",
                        },
                    ],
                }
            ]
        }
    )
    assert parsed[0]["options"][1]["remedy_title"] == "别把矩阵当成单个数"
    assert "行和列" in parsed[0]["options"][1]["remedy"]


def test_llm_stage_content_rejects_unverified_quotes(monkeypatch):
    from app.services import generation, llm

    monkeypatch.setattr(llm, "enabled", lambda: True)
    evidence = [
        {
            "evidence_id": 5,
            "text": "矩阵是一个数表，行列式是对应方阵的一个数。",
            "page": 1,
            "bbox": None,
            "locator": {},
        }
    ]
    valid = {
        "goal": "理解矩阵",
        "lecture": "矩阵是一个数表，行列式是对应方阵的一个数。",
        "summary": "记住矩阵与行列式。",
        "citations": [{"evidence_id": 5, "quote": "矩阵是一个数表"}],
    }
    monkeypatch.setattr(llm, "chat_json", lambda *args, **kwargs: valid)
    content = generation.generate_stage_content("矩阵", evidence)
    assert content is not None
    assert content["goal"] == "理解矩阵"
    assert content["citations"][0]["evidence_id"] == 5

    invalid = dict(valid)
    invalid["citations"] = [{"evidence_id": 5, "quote": "这句话不在资料里"}]
    monkeypatch.setattr(llm, "chat_json", lambda *args, **kwargs: invalid)
    assert generation.generate_stage_content("矩阵", evidence) is None


def test_llm_authors_stage_content_on_upload(client, monkeypatch):
    import re
    from io import BytesIO

    from app.services import llm
    from pptx import Presentation

    monkeypatch.setattr(llm, "enabled", lambda: True)

    def fake(system, user, timeout=40.0):
        if "课程设计" in system:
            return {"concepts": []}
        if "讲义编写" in system:
            match = re.search(r"\[(\d+)\][^\n]*矩阵是一个数表", user)
            return {
                "goal": "模型生成的学习目标",
                "lecture": "模型生成的讲义：矩阵是一个数表。",
                "summary": "模型生成的小结。",
                "citations": [
                    {
                        "evidence_id": int(match.group(1)),
                        "quote": "矩阵是一个数表",
                    }
                ],
            }
        if "出题" in system:
            return {"questions": []}
        return {"answer": "a"}

    monkeypatch.setattr(llm, "chat_json", fake)
    course = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "矩阵与行列式"
    slide.placeholders[1].text = "矩阵是一个数表；行列式是对应方阵的一个数。"
    buffer = BytesIO()
    prs.save(buffer)
    res = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "linear.pptx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert res.status_code == 200, res.text
    cur = client.get(f"/courses/{course['id']}/current").json()
    assert cur["card"]["type"] == "goal"
    assert cur["card"]["payload"]["text"] == "模型生成的学习目标"
    assert cur["card"]["payload"]["authored_by"] == "llm"
    client.post(f"/courses/{course['id']}/events", json={"type": "skip"})
    lecture = client.get(f"/courses/{course['id']}/current").json()["card"]
    assert lecture["type"] == "lecture"
    assert lecture["payload"]["text"].startswith("模型生成的讲义")
    assert lecture["payload"]["citations"][0]["quote"] == "矩阵是一个数表"


def test_selecting_stage_backfills_llm_content(client, monkeypatch):
    import re
    from io import BytesIO

    from app.services import llm
    from pptx import Presentation

    course = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "矩阵与行列式"
    slide.placeholders[1].text = "矩阵是一个数表。"
    buffer = BytesIO()
    prs.save(buffer)
    upload = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "offline-then-llm.pptx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert upload.status_code == 200, upload.text

    monkeypatch.setattr(llm, "enabled", lambda: True)

    def fake(system, user, timeout=40.0):
        if "讲义编写" in system:
            match = re.search(r"\[(\d+)\][^\n]*矩阵是一个数表", user)
            return {
                "goal": "补齐后的学习目标",
                "lecture": "补齐后的讲义。",
                "summary": "补齐后的小结。",
                "citations": [
                    {
                        "evidence_id": int(match.group(1)),
                        "quote": "矩阵是一个数表",
                    }
                ],
            }
        return {"questions": []}

    monkeypatch.setattr(llm, "chat_json", fake)
    chosen = client.post(f"/courses/{course['id']}/next-stage/select").json()
    assert chosen["stage_id"]
    cur = client.get(f"/courses/{course['id']}/current").json()
    assert cur["card"]["payload"]["text"] == "补齐后的学习目标"
    assert cur["card"]["payload"]["authored_by"] == "llm"


def test_llm_generation_creates_questions(client, monkeypatch):
    from io import BytesIO

    from app.services import llm
    from pptx import Presentation

    monkeypatch.setattr(llm, "enabled", lambda: True)

    def fake_chat_json(system, user, timeout=40.0):
        if "出题" in system:
            return {
                "questions": [
                    {
                        "stem": "矩阵是什么？",
                        "options": [
                            {"id": "a", "text": "一个数表", "correct": True},
                            {"id": "b", "text": "一个数", "correct": False, "error_cause": "confuse"},
                        ],
                "dimension": "概念辨析",
                "difficulty_prior": 2,
                "hints": {"1": "想一想矩阵长什么样"},
                "source_quote": "矩阵是一个数表",
                    },
                    {
                        "stem": "向量空间对什么封闭？",
                        "options": [
                            {"id": "a", "text": "加法与数乘", "correct": True},
                            {"id": "b", "text": "只有加法", "correct": False, "error_cause": "partial"},
                        ],
                "dimension": "概念辨析",
                "difficulty_prior": 2,
                "source_quote": "行列式是对应方阵的一个数",
                    },
                ]
            }
        return {"answer": "a"}

    monkeypatch.setattr(llm, "chat_json", fake_chat_json)

    course = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "矩阵与行列式"
    slide.placeholders[1].text = "矩阵是一个数表；行列式是对应方阵的一个数。"
    buffer = BytesIO()
    prs.save(buffer)
    upload = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "linear.pptx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert upload.status_code == 200, upload.text

    # 卡片顺序：目标 → 讲义 → 2 道题 → 小结
    kinds = []
    question_payloads = []
    for _ in range(5):
        cur = client.get(f"/courses/{course['id']}/current").json()
        kinds.append(cur["card"]["type"])
        if cur["card"]["type"] == "question":
            question_payloads.append(cur["card"]["payload"])
        client.post(f"/courses/{course['id']}/events", json={"type": "skip"})
    assert kinds == ["goal", "lecture", "question", "question", "summary"]
    assert question_payloads
    assert question_payloads[0]["citations"]
    assert question_payloads[0]["citations"][0]["evidence_id"]

    traces = client.get(f"/courses/{course['id']}/traces").json()["events"]
    assert any("2 道题" in e["message"] for e in traces)


def test_solver_conflict_triggers_rule_debate(client, monkeypatch):
    from io import BytesIO

    from app.services import debate, llm
    from pptx import Presentation

    monkeypatch.setattr(llm, "enabled", lambda: True)
    calls = {"debate": 0}
    original = debate.run

    def wrapped(db, question, solver_answer=None):
        calls["debate"] += 1
        return original(db, question, solver_answer=solver_answer)

    monkeypatch.setattr(debate, "run", wrapped)

    def fake(system, user, timeout=40.0):
        if "课程设计" in system:
            return {"concepts": []}
        if "出题" in system:
            return {
                "questions": [
                    {
                        "stem": "矩阵是什么？",
                        "options": [
                            {"id": "a", "text": "一个数表", "correct": True},
                            {"id": "b", "text": "一个数", "correct": False, "error_cause": "confuse"},
                        ],
                        "dimension": "概念辨析",
                        "difficulty_prior": 2,
                        "source_quote": "矩阵是一个数表",
                    }
                ]
            }
        return {"answer": "b"}  # 盲审与出题答案不一致

    monkeypatch.setattr(llm, "chat_json", fake)

    course = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "矩阵与行列式"
    slide.placeholders[1].text = "矩阵是一个数表；行列式是对应方阵的一个数。"
    buffer = BytesIO()
    prs.save(buffer)
    upload = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "linear.pptx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert upload.status_code == 200, upload.text
    assert calls["debate"] == 1
    payloads = []
    for _ in range(5):
        cur = client.get(f"/courses/{course['id']}/current").json()
        if not cur["card"]:
            break
        payloads.append(cur["card"])
        client.post(f"/courses/{course['id']}/events", json={"type": "skip"})
    question_cards = [c for c in payloads if c["type"] == "question"]
    assert question_cards
    question_id = question_cards[0]["payload"]["question_id"]
    with SessionLocal() as db:
        question = db.get(Question, question_id)
        assert any("debate" in log for log in (question.repair_log or []))


def test_search_build_from_offline_corpus(client):
    course = client.post(
        "/courses",
        json={"subject": "数据结构", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    assert course["pack_id"] == "custom"
    concepts = client.get(f"/courses/{course['id']}/concepts").json()["concepts"]
    names = {c["name"] for c in concepts}
    assert "线性表" in names
    assert "排序" in names
    assert "算法复杂度分析" in names  # 只出现在示例 B 中

    diffs = client.get(f"/courses/{course['id']}/diffs").json()["diffs"]
    assert any(d["concept_name"] == "算法复杂度分析" for d in diffs)

    stages = client.get(f"/courses/{course['id']}/stages").json()["stages"]
    assert len(stages) == len(concepts)
    evidences = client.get(f"/courses/{course['id']}/evidences").json()["evidences"]
    assert evidences
    assert evidences[0]["locator"]["kind"] == "web"
    assert evidences[0]["locator"]["quote"]
    assert evidences[0]["resource_url"].startswith("offline://")
    traces = client.get(f"/courses/{course['id']}/traces").json()["events"]
    assert any(e["agent"] == "Scout" and "大纲" in e["message"] for e in traces)

    # 不在离线语料里的科目：不编造，返回空
    other = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    assert client.get(f"/courses/{other['id']}/concepts").json()["concepts"] == []


def test_traces_and_build_steps(client):
    prob = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()
    traces = client.get(f"/courses/{prob['id']}/traces").json()["events"]
    agents = {e["agent"] for e in traces}
    assert {"Miner", "Scout", "Composer", "CrossChecker"} <= agents

    ds = client.post(
        "/courses",
        json={"subject": "数据结构", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    build = client.get(f"/courses/{ds['id']}/build").json()
    assert "大纲" in build["steps"][0]["detail"]
    assert "证据" in build["steps"][1]["detail"]


def test_llm_concepts_from_pptx(client, monkeypatch):
    from io import BytesIO

    from app.services import llm
    from pptx import Presentation

    monkeypatch.setattr(llm, "enabled", lambda: True)

    def fake(system, user, timeout=40.0):
        if "课程设计" in system:
            return {
                "concepts": [
                    {
                        "name": "矩阵基础",
                        "aliases": ["矩阵"],
                        "prereq": [],
                        "source_names": ["矩阵与行列式"],
                    },
                    {
                        "name": "向量空间基础",
                        "aliases": [],
                        "prereq": ["矩阵基础"],
                        "source_names": ["向量空间"],
                    },
                ]
            }
        if "出题" in system:
            return {"questions": []}
        return {"answer": "a"}

    monkeypatch.setattr(llm, "chat_json", fake)

    course = client.post(
        "/courses",
        json={"subject": "线性代数", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    prs = Presentation()
    for title, body in [("矩阵与行列式", "矩阵是一个数表。"), ("向量空间", "向量空间对加法和数乘封闭。")]:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    buffer = BytesIO()
    prs.save(buffer)
    res = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "linear.pptx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert res.status_code == 200, res.text
    concepts = client.get(f"/courses/{course['id']}/concepts").json()["concepts"]
    assert [c["name"] for c in concepts] == ["矩阵基础", "向量空间基础"]
    assert len(client.get(f"/courses/{course['id']}/stages").json()["stages"]) == 2


def test_llm_concepts_from_search(client, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "enabled", lambda: True)

    def fake(system, user, timeout=40.0):
        if "课程设计" in system:
            return {
                "concepts": [
                    {"name": "线性表与链表", "aliases": [], "prereq": [], "source_names": ["线性表"]},
                    {
                        "name": "栈与队列",
                        "aliases": [],
                        "prereq": ["线性表与链表"],
                        "source_names": ["栈与队列"],
                    },
                ]
            }
        if "出题" in system:
            return {"questions": []}
        return {"answer": "a"}

    monkeypatch.setattr(llm, "chat_json", fake)
    course = client.post(
        "/courses",
        json={"subject": "数据结构", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    concepts = client.get(f"/courses/{course['id']}/concepts").json()["concepts"]
    assert [c["name"] for c in concepts] == ["线性表与链表", "栈与队列"]


def test_debate_and_refusal(client):
    from app.services.debate import quote_hit

    assert quote_hit("条件概率定义", ["条件概率定义为 P(B|A)=P(A∩B)/P(A)"])
    assert not quote_hit("两条互补路径必须相加", ["条件概率定义为 P(B|A)=P(A∩B)/P(A)"])

    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]

    # 条件概率有证据：主张方引用命中、质疑方没有可核验反证、swap 一致
    res = client.post(f"/courses/{cid}/debates", json={}).json()
    assert res["verdict"]["decision"] == "pass"
    assert res["verdict"]["reason"]
    assert not any(d["type"] == "quote_unverified" for d in res["verdict"]["defects"])
    assert all(d["type"] != "cite_missing" for d in res["verdict"]["defects"])
    assert res["verdict"]["swap_consistent"] is True

    # 独立性目前没有证据：直接 reject
    questions = client.get(f"/courses/{cid}/questions").json()["questions"]
    indep = next(q for q in questions if q["concept_code"] == "independence")
    res2 = client.post(
        f"/courses/{cid}/debates", json={"question_id": indep["id"]}
    ).json()
    assert res2["verdict"]["decision"] == "reject"
    assert res2["verdict"]["defects"][0]["type"] == "no_evidence"


def test_full_flow(client):
    res = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    )
    assert res.status_code == 200, res.text
    cid = res.json()["id"]

    plan = client.get(f"/courses/{cid}/plan").json()
    assert plan["budget_minutes"] == 210
    assert plan["usable_minutes"] == 157
    assert len(plan["concepts"]) == 4
    assert "天" in plan["budget_note"]

    coverage = client.get(f"/courses/{cid}/coverage").json()
    assert coverage["gap_count"] >= 1  # 预置包故意留了一个缺口用于演示换源


def test_swap_source_fills_gap(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    before = client.get(f"/courses/{cid}/coverage").json()
    gap = next(r for r in before["rows"] if r["status"] == "gap")
    res = client.post(f"/courses/{cid}/coverage/{gap['code']}/swap").json()
    assert res["status"] == "swapped"
    assert res["title"]

    after = client.get(f"/courses/{cid}/coverage").json()
    row = next(r for r in after["rows"] if r["code"] == gap["code"])
    assert row["status"] == "ready"
    assert after["gap_count"] == before["gap_count"] - 1

    cur = _next_question(client, cid)
    payload = cur["card"]["payload"]
    _, wrong_option = _answer_options(payload["question_id"])

    res = client.post(
        f"/courses/{cid}/events",
        json={
            "type": "answer",
            "question_id": payload["question_id"],
            "selected": wrong_option,
            "help_level": 0,
        },
    ).json()
    assert res["correct"] is False
    assert res["error_cause"]
    assert res["remedy"]["title"]
    assert len(res["inserted"]) >= 1

    # 下一张卡应是补救卡
    nxt = client.get(f"/courses/{cid}/current").json()
    assert nxt["card"]["type"] == "remedy"

    # 雷达：答错也留下独立证据，未测维度显示 null
    m = client.get(f"/courses/{cid}/mastery").json()
    tested = {k: v for k, v in m["dimensions"].items() if v["tested"]}
    untested = {k: v for k, v in m["dimensions"].items() if not v["tested"]}
    assert len(tested) == 1
    assert list(tested.values())[0]["score"] == 0.0
    assert all(v["score"] is None for v in untested.values())


def test_stages_and_summary(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]

    stages = client.get(f"/courses/{cid}/stages").json()["stages"]
    assert len(stages) == 4
    assert stages[0]["status"] == "current"
    assert stages[0]["done_cards"] == 0
    assert all(s["status"] == "locked" for s in stages[1:])
    assert stages[0]["accuracy"] is None  # 没有证据就是 null，不是 0

    summary = client.get(f"/courses/{cid}/stages/{stages[0]['stage_id']}/summary").json()
    assert summary["concept_code"] == "cond_prob"
    assert summary["accuracy"] is None
    assert summary["evidence_count"] == 0
    assert summary["next_stage_id"] == stages[1]["stage_id"]


def test_stage_estimate_uses_actual_cards():
    from app.models.entities import Card
    from app.services.cards import estimate_stage_minutes

    cards = [
        Card(type="goal", payload={"text": "学完这一关"}),
        Card(type="lecture", payload={"text": "讲" * 780}),
        Card(type="question", payload={}),
        Card(type="question", payload={}),
        Card(type="summary", payload={"text": "小结"}),
    ]
    minutes = estimate_stage_minutes(cards)
    assert 8 <= minutes <= 20


def test_help_gradient(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    cur = _next_question(client, cid)
    qid = cur["card"]["payload"]["question_id"]

    h1 = client.post(
        f"/courses/{cid}/events", json={"type": "help", "question_id": qid, "help_level": 1}
    ).json()
    assert h1["help"]["level"] == 1
    assert h1["help"]["title"] == "一点提示"
    assert len(h1["help"]["content"]) > 10

    h3 = client.post(
        f"/courses/{cid}/events", json={"type": "help", "question_id": qid, "help_level": 3}
    ).json()
    assert h3["help"]["title"] == "完整讲解"

    # 用过帮助后再答对，服务端记辅助完成，不进雷达
    payload = cur["card"]["payload"]
    right, _ = _answer_options(payload["question_id"])
    res = client.post(
        f"/courses/{cid}/events",
        json={"type": "answer", "question_id": qid, "selected": right, "help_level": 0},
    ).json()
    assert res["correct"] is True
    assert res["independent"] is False
    m = client.get(f"/courses/{cid}/mastery").json()
    assert all(not v["tested"] for v in m["dimensions"].values())


def test_video_ask(client):
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]

    videos = client.get(f"/courses/{cid}/videos").json()["videos"]
    assert len(videos) == 1
    rid = videos[0]["resource_id"]
    assert videos[0]["cue_count"] >= 10

    cues = client.get(f"/videos/{rid}/cues").json()["cues"]
    assert cues[0]["t_start"] == 0
    assert any("0.12" in c["text"] for c in cues)

    # 暂停在 01:41，问“为什么这两项要加”
    res = client.post(
        f"/courses/{cid}/videos/ask",
        json={"resource_id": rid, "t_ms": 101000, "question": "为什么这两项要加？"},
    ).json()
    assert res["declined"] is False
    assert "0.20" in res["answer"]
    kinds = {c["kind"] for c in res["citations"]}
    assert "frame" in kinds and "cue" in kinds

    # 视频没有覆盖的位置：拒答
    far = client.post(
        f"/courses/{cid}/videos/ask",
        json={"resource_id": rid, "t_ms": 999000, "question": "这里讲了什么？"},
    ).json()
    assert far["declined"] is True
    assert far["citations"] == []


def test_upload_pdf(client):
    sample = Path(__file__).resolve().parents[3] / "fixtures" / "uploads" / "sample-syllabus.pdf"
    if not sample.exists():
        pytest.skip("缺少示例 PDF")
    pdf_bytes = sample.read_bytes()

    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]

    res = client.post(
        f"/courses/{cid}/resources/upload",
        files={"file": ("sample-syllabus.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["evidences"] >= 1
    assert body["matched"], "至少匹配到一个知识点"

    coverage = client.get(f"/courses/{cid}/coverage").json()
    materials = " ".join(m for row in coverage["rows"] for m in row["materials"])
    assert "sample-syllabus" in materials

    resources = client.get(f"/courses/{cid}/resources").json()["resources"]
    assert any(r["title"] == "sample-syllabus" for r in resources)


def test_modes_change_plan(client):
    fast = client.post(
        "/courses", json={"mode": "fast", "deadline_days": 7, "daily_minutes": 30}
    ).json()
    deep = client.post(
        "/courses", json={"mode": "deep", "deadline_days": 7, "daily_minutes": 30}
    ).json()

    fast_plan = client.get(f"/courses/{fast['id']}/plan").json()
    deep_plan = client.get(f"/courses/{deep['id']}/plan").json()

    fast_selected = {c["code"] for c in fast_plan["concepts"] if c["selected"]}
    deep_selected = {c["code"] for c in deep_plan["concepts"] if c["selected"]}
    assert fast_selected <= deep_selected
    assert fast_plan["daily_load"] < deep_plan["daily_load"]
    assert fast_plan["planned_minutes"] < deep_plan["planned_minutes"]
    assert fast_plan["est_days"] <= deep_plan["est_days"]


def test_counterfactual_repair_minimal_patch_and_recheck():
    from app.services.verify import counterfactual_repair

    evidence = [{"evidence_id": 1, "text": "矩阵是一个数表。", "page": 1, "bbox": None}]
    raw = {
        "stem": "矩阵是什么？",
        "options": [
            {"id": "a", "text": "数表", "correct": True},
            {"id": "b", "text": "一个数", "correct": True, "error_cause": "confuse"},
            {"id": "c", "text": "方程", "correct": False},
        ],
        "dimension": "不存在的维度",
        "source_quote": "矩阵是一个数表",
    }
    result = counterfactual_repair(raw, evidence)
    assert result["accepted"]
    first_round = result["log"][0]
    assert first_round["result"] == "rechecking"
    assert "downgrade_extra_correct:b" in first_round["patch"]
    assert "fill_error_cause:c" in first_round["patch"]
    assert "default_dimension" in first_round["patch"]
    assert result["log"][-1]["result"] == "all_gates_pass"
    assert sum(1 for o in result["question"]["options"] if o["correct"]) == 1
    assert result["question"]["citations"][0]["quote"] == "矩阵是一个数表"


def test_counterfactual_repair_rejects_unpatchable():
    from app.services.verify import counterfactual_repair

    evidence = [{"evidence_id": 1, "text": "矩阵是一个数表。", "page": 1, "bbox": None}]
    raw = {
        "stem": "矩阵是什么？",
        "options": [
            {"id": "a", "text": "数表", "correct": True},
            {"id": "b", "text": "一个数", "correct": False, "error_cause": "confuse"},
        ],
        "dimension": "概念辨析",
        "source_quote": "一句原文里没有的话",
    }
    result = counterfactual_repair(raw, evidence)
    assert not result["accepted"]
    assert any(d["type"] == "citation_unverified" for d in result["defects"])


def test_debate_real_evidence_two_sides():
    from types import SimpleNamespace

    from app.services.debate import _judge, _rounds_for

    question = SimpleNamespace(
        stem="向量空间对什么封闭？",
        options=[
            {"id": "a", "text": "加法与数乘封闭", "correct": True},
            {"id": "b", "text": "只对加法封闭", "correct": False, "error_cause": "incomplete"},
        ],
        answer_key="a",
    )
    evidences = [
        SimpleNamespace(id=1, text="向量空间对加法和数乘封闭。"),
        SimpleNamespace(id=2, text="只对加法封闭的集合不是向量空间。"),
    ]
    rounds = _rounds_for(question, evidences)
    con = next(a for a in rounds[0]["arguments"] if a["side"] == "con")
    assert con["quotes"] == ["只对加法封闭的集合不是向量空间。"]
    assert con["cites"] == [2]
    verdict = _judge(question, evidences, rounds)
    assert verdict["decision"] == "inconclusive"
    assert verdict["pro_verified"] and verdict["con_verified"]
    assert verdict["reason"]


def test_debate_requires_quotes_not_just_cites():
    from types import SimpleNamespace

    from app.services.debate import _judge

    evidence = SimpleNamespace(id=1, text="矩阵是一个数表。")
    rounds = [
        {
            "round": 1,
            "arguments": [
                {"side": "pro", "text": "答案成立", "cites": [1], "quotes": []},
                {"side": "con", "text": "质疑", "cites": [], "quotes": []},
            ],
        }
    ]
    verdict = _judge(SimpleNamespace(stem="q"), [evidence], rounds)
    assert verdict["decision"] == "reject"


def test_qa_model_self_decline_marks_declined(client, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(
        llm, "chat", lambda *args, **kwargs: "无法确认。给定证据不足，不能据此回答。"
    )
    cid = client.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    res = client.post(
        f"/courses/{cid}/messages", json={"question": "条件概率的定义是什么？"}
    ).json()
    assert res["declined"] is True
    assert "缺口" in res["answer"] or "自动换源" in res["answer"]


def test_keyless_search_parses_bing(monkeypatch):
    from app.services import search as search_service

    class FakeResponse:
        text = (
            '<h2><a href="https://example.edu/syllabus">数据结构 教学大纲</a></h2>'
            '<h2><a href="https://example.org/course">课程目录</a></h2>'
        )

        def raise_for_status(self):
            return None

    monkeypatch.setattr(search_service.httpx, "get", lambda *a, **k: FakeResponse())
    results = search_service.KeylessProvider().search("数据结构 教学大纲", 3)
    assert results[0]["url"] == "https://example.edu/syllabus"
    assert results[0]["title"] == "数据结构 教学大纲"
    assert len(results) == 2


def test_keyless_search_parses_so_fallback(monkeypatch):
    from app.services import search as search_service

    class EmptyResponse:
        text = ""

        def raise_for_status(self):
            return None

    class SoResponse:
        text = (
            '<h3 class="res-title"><a href="https://www.so.com/link?x" '
            'data-mdurl="https://example.com/so"><em>操作系统</em> 教学大纲</a></h3>'
        )

        def raise_for_status(self):
            return None

    calls = []

    def fake_get(url, *args, **kwargs):
        calls.append(url)
        return SoResponse() if "so.com" in url else EmptyResponse()

    monkeypatch.setattr(search_service.httpx, "get", fake_get)
    results = search_service.KeylessProvider().search("操作系统 教学大纲", 3)
    assert results
    assert results[0]["url"] == "https://example.com/so"
    assert any("so.com" in url for url in calls)


def test_chain_falls_back_to_offline_then_keyless(monkeypatch):
    from app.services import search as search_service

    monkeypatch.setenv("OFFLINE_MODE", "0")
    monkeypatch.setenv("SEARCH_PROVIDER", "")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    monkeypatch.setenv("BOCHA_API_KEY", "")
    monkeypatch.setenv("SERPER_API_KEY", "")
    monkeypatch.setenv("KEYLESS_SEARCH", "1")
    provider = search_service.get_provider()
    names = [p.name for p in provider.providers]
    assert names == ["offline", "keyless"]
    # 离线语料里有的科目直接命中，不会走网络
    assert provider.search("数据结构 教学大纲", 3)

    monkeypatch.setenv("KEYLESS_SEARCH", "0")
    provider = search_service.get_provider()
    assert [p.name for p in provider.providers] == ["offline"]


def test_keyless_query_uses_subject_for_chinese():
    from app.services import search as search_service

    provider = search_service.KeylessProvider()
    calls: list[str] = []

    def fake_bing(query, count):
        calls.append(query)
        return [{"title": "x", "url": "https://example.com", "snippet": ""}]

    provider._bing = fake_bing  # type: ignore[method-assign]
    provider._so = lambda query, count: []  # type: ignore[method-assign]
    provider.search("操作系统 教学大纲", 3)
    provider.search("operating system", 3)
    assert calls == ["操作系统", "operating system"]


def test_intake_parse_rules(client):
    first = client.post(
        "/intake/parse", json={"text": "概率论期末冲刺，7 天"}
    ).json()
    assert first["subject"] == "概率论"
    assert first["goal_type"] == "期末备考"
    assert first["mode"] == "fast"
    assert first["deadline_days"] == 7
    assert first["matched_pack"]

    second = client.post(
        "/intake/parse", json={"text": "我想两周补一下线性代数的基础，每天半小时"}
    ).json()
    assert second["subject"] == "线性代数"
    assert second["goal_type"] == "补基础"
    assert second["deadline_days"] == 14
    assert second["daily_minutes"] == 30

    third = client.post(
        "/intake/parse", json={"text": "考研数学，每天45分钟，3个月"}
    ).json()
    assert third["subject"] == "数学"
    assert third["goal_type"] == "考研"
    assert third["deadline_days"] == 60  # 超过 60 天上限
    assert any("60 天" in note for note in third["notes"])

    vague = client.post(
        "/intake/parse", json={"text": "帮我准备下周的考试内容"}
    ).json()
    assert vague["subject"] == ""
    assert any("学什么" in note for note in vague["notes"])


def test_intake_parse_uses_llm_for_missing(client, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(
        llm,
        "chat_json",
        lambda *args, **kwargs: {
            "subject": "高等数学",
            "goal_type": "考研",
            "mode": "deep",
            "deadline_days": 14,
            "daily_minutes": 60,
        },
    )
    res = client.post(
        "/intake/parse", json={"text": "帮我安排一下复习"}
    ).json()
    assert res["subject"] == "高等数学"
    assert res["goal_type"] == "期末备考"  # 规则已识别，优先于模型
    assert res["mode"] == "deep"
    assert res["deadline_days"] == 14
    assert res["daily_minutes"] == 60
    assert res["source"] == "rules+model"


def test_auto_swap_searches_when_pool_empty(client, monkeypatch):
    from io import BytesIO

    from app.services import search as search_service
    from pptx import Presentation

    class FakeProvider:
        name = "fake"

        def search(self, query, count=5):
            return [
                {
                    "title": "排序资料",
                    "url": "https://example.test/sort",
                    "snippet": "快速排序",
                }
            ]

        def fetch(self, url):
            return "排序\n快速排序的平均时间复杂度是 O(n log n)，最坏情况是 O(n²)。"

    course = client.post(
        "/courses",
        json={"subject": "算法专题", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "排序"
    slide.placeholders[1].text = "冒泡排序通过相邻交换把大的元素往后移。"
    buffer = BytesIO()
    prs.save(buffer)
    upload = client.post(
        f"/courses/{course['id']}/resources/upload",
        files={
            "file": (
                "sort.pptx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert upload.status_code == 200, upload.text

    monkeypatch.setattr(search_service, "get_provider", lambda: FakeProvider())
    first = client.post(
        f"/courses/{course['id']}/messages",
        json={"question": "快速排序的时间复杂度是什么？"},
    ).json()
    assert first["declined"] is True
    assert "自动换源" in first["answer"]

    second = client.post(
        f"/courses/{course['id']}/messages",
        json={"question": "快速排序的时间复杂度是什么？"},
    ).json()
    assert second["declined"] is False
    assert second["citations"]
    assert second["citations"][0]["locator"]["kind"] == "web"
    assert second["citations"][0]["source_url"] == "https://example.test/sort"
