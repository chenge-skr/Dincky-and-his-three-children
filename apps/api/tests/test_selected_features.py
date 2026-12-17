"""本轮补齐项的行为测试：目标绑定、事件幂等、每日计划、问答信号、任务记录。"""
import json
import pytest
from fastapi.testclient import TestClient

from app.core.db import Base, SessionLocal, engine
from app.main import app
from app.models.entities import (
    Attempt,
    Card,
    Concept,
    Course,
    Question,
    SearchJob,
    Stage,
    StudyState,
)


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def _new_course(client, **overrides):
    payload = {"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    payload.update(overrides)
    return client.post("/courses", json=payload).json()["id"]


def _answer_options(question_id: int) -> tuple[str, str]:
    with SessionLocal() as db:
        question = db.get(Question, question_id)
        assert question is not None
        right = next(o["id"] for o in question.options if o.get("correct"))
        wrong = next(o["id"] for o in question.options if not o.get("correct"))
        return right, wrong


def _current_question(client, cid):
    for _ in range(80):
        current = client.get(f"/courses/{cid}/current").json()
        if current["finished"]:
            return None
        card = current["card"]
        if card["type"] == "question":
            return card["payload"]
        client.post(f"/courses/{cid}/events", json={"type": "skip"})
    return None


def test_goal_dimensions_and_acceptance(client):
    cid = _new_course(client, goal_type="考研")
    goal = client.get(f"/courses/{cid}/goal").json()
    assert goal["goal_type"] == "考研"
    assert "证明推理" in goal["dimensions"]
    assert goal["acceptance"]

    mastery = client.get(f"/courses/{cid}/mastery").json()["dimensions"]
    assert "证明推理" in mastery


def test_event_id_is_idempotent(client):
    cid = _new_course(client)
    payload = _current_question(client, cid)
    assert payload
    right, _ = _answer_options(payload["question_id"])
    body = {
        "type": "answer",
        "question_id": payload["question_id"],
        "selected": right,
        "event_id": f"pytest-{cid}-event-1",
    }
    first = client.post(f"/courses/{cid}/events", json=body).json()
    assert first["deduplicated"] is False
    second = client.post(f"/courses/{cid}/events", json=body).json()
    assert second["deduplicated"] is True

    with SessionLocal() as db:
        attempts = (
            db.query(Attempt)
            .filter_by(course_id=cid, question_id=payload["question_id"])
            .count()
        )
        assert attempts == 1


def test_daily_plan_present(client):
    cid = _new_course(client)
    today = client.get(f"/courses/{cid}/today").json()
    assert today["plan"]
    assert all(item["minutes"] >= 1 for item in today["plan"])


def test_two_distinct_qa_marks_stage_focus(client):
    cid = _new_course(client)
    for question in ("条件概率的定义是什么？", "条件概率和联合概率有什么区别？"):
        client.post(f"/courses/{cid}/messages", json={"question": question})
    with SessionLocal() as db:
        state = db.get(StudyState, cid)
        stage = db.query(Stage).filter_by(course_id=cid, order_index=0).first()
        assert state is not None
        assert stage is not None
        assert stage.status == "qa_focus"


def test_learning_tutor_context_stream_and_assisted_answer(client, monkeypatch):
    monkeypatch.setenv("OFFLINE_MODE", "1")
    cid = _new_course(client)
    current = client.get(f"/courses/{cid}/current").json()["card"]
    response = client.post(f"/courses/{cid}/messages/stream", json={"question": "这里没懂，请再解释一下", "card_id": current["id"]})
    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert events[0]["type"] == "status"
    reply = events[-1]["data"]
    assert reply["card_id"] == current["id"] and reply["help_level"] == 0
    assert not reply["declined"] and reply["citations"]

    payload = _current_question(client, cid)
    assert payload
    card = client.get(f"/courses/{cid}/current").json()["card"]
    response = client.post(f"/courses/{cid}/messages", json={"question": "请分步引导我", "card_id": card["id"], "help_level": 2})
    assert response.status_code == 200
    result = response.json()
    assert not result["declined"] and result["help_level"] == 2
    with SessionLocal() as db:
        assert db.get(StudyState, cid).pending_help_level == 2
    right, _ = _answer_options(payload["question_id"])
    attempt = client.post(f"/courses/{cid}/events", json={"type": "answer", "question_id": payload["question_id"], "selected": right}).json()
    assert attempt["correct"] and attempt["independent"] is False
    follow_up = client.post(f"/courses/{cid}/messages", json={"question": "为什么？", "card_id": card["id"]})
    assert follow_up.status_code == 200 and follow_up.json()["help_level"] == 0
    history = client.get(f"/courses/{cid}/messages").json()["messages"]
    assert any(row["role"] == "assistant" and row["meta"].get("card_id") == card["id"] and row["meta"].get("help_level") == 2 for row in history)

    other = _new_course(client)
    foreign = client.get(f"/courses/{other}/current").json()["card"]["id"]
    assert client.post(f"/courses/{cid}/messages", json={"question": "这里是什么", "card_id": foreign}).status_code == 409


def test_learning_tutor_validates_contextual_model_quote(monkeypatch):
    from app.services.agents import workers

    monkeypatch.setattr(workers.llm, "enabled", lambda: True)
    payload = {"question": "为什么要除以它？", "learning_context": "条件概率公式", "citations": [{"evidence_id": 1, "text": "条件概率缩小了样本空间。"}]}
    monkeypatch.setattr(workers.llm, "chat_json", lambda *args, **kwargs: {"answer": "因为样本空间缩小了。[1]", "declined": False, "references": [{"index": 1, "quote": "不存在的原文"}]})
    assert workers.TutorAgent().execute(payload).payload["mode"] == "preset"
    monkeypatch.setattr(workers.llm, "chat_json", lambda *args, **kwargs: {"answer": "因为样本空间缩小了。[1]", "declined": False, "references": [{"index": 1, "quote": "缩小了样本空间"}]})
    assert workers.TutorAgent().execute(payload).payload["mode"] == "model"


def test_mastery_uses_first_evidence_per_question(client):
    cid = _new_course(client)
    payload = _current_question(client, cid)
    assert payload
    right, wrong = _answer_options(payload["question_id"])
    for event_id, selected in (("repeat-1", wrong), ("repeat-2", right)):
        client.post(
            f"/courses/{cid}/events",
            json={
                "type": "answer",
                "question_id": payload["question_id"],
                "selected": selected,
                "event_id": f"pytest-{cid}-{event_id}",
            },
        )
    mastery = client.get(f"/courses/{cid}/mastery").json()["dimensions"]
    tested = [value for value in mastery.values() if value["tested"]]
    assert tested
    assert all(len(value["evidence"]) == 1 for value in tested)
    assert all(value["provisional"] for value in tested)


def test_resource_availability_gate():
    from app.models.entities import Resource
    from app.services.resources import resource_available

    assert not resource_available(Resource(license="web", url="", kind="web"))
    assert resource_available(Resource(license="preset-alt", url="", kind="web"))
    assert resource_available(Resource(license="web", url="offline://doc", kind="web"))


def test_answer_payload_hides_answer_key(client):
    cid = _new_course(client)
    payload = _current_question(client, cid)
    assert payload
    assert all(set(option) == {"id", "text"} for option in payload["options"])
    assert "correct" not in payload
    right, _ = _answer_options(payload["question_id"])
    result = client.post(
        f"/courses/{cid}/events",
        json={
            "type": "answer",
            "question_id": payload["question_id"],
            "selected": right,
        },
    ).json()
    assert result["correct"] is True
    assert result["correct_option_id"] == right


def test_wrong_answer_enters_review_queue_and_report(client):
    cid = _new_course(client)
    payload = _current_question(client, cid)
    assert payload
    _, wrong = _answer_options(payload["question_id"])
    client.post(
        f"/courses/{cid}/events",
        json={
            "type": "answer",
            "question_id": payload["question_id"],
            "selected": wrong,
        },
    )
    reviews = client.get(f"/courses/{cid}/reviews").json()
    assert any(item["question_id"] == payload["question_id"] for item in reviews["due"])
    report = client.get(f"/courses/{cid}/report").json()
    assert report["course_id"] == cid
    assert report["review_due"] >= 1
    assert report["dimensions"]
    assert report["attempt_count"] == 1
    assert report["attempted_questions"] == 1
    assert report["attempt_accuracy"] == 0
    assert report["first_attempt_accuracy"] == 0
    assert report["independent_accuracy"] == 0
    assert report["wrong_questions"] == 1
    assert report["mastered_questions"] == 0
    assert report["helped_attempt_count"] == 0
    assert report["active_days"] >= 1
    assert len(report["daily"]) == 7
    assert sum(day["attempts"] for day in report["daily"]) >= 1
    tested_concepts = [item for item in report["concepts"] if item["samples"] > 0]
    assert tested_concepts and tested_concepts[0]["accuracy"] == 0


def test_build_resume_fills_missing_stage(client):
    cid = _new_course(client, subject="数据结构")
    with SessionLocal() as db:
        stages = (
            db.query(Stage)
            .filter_by(course_id=cid)
            .order_by(Stage.order_index)
            .all()
        )
        assert len(stages) >= 2
        target = stages[-1]
        db.query(Card).filter_by(course_id=cid, stage_id=target.id).delete()
        db.delete(target)
        db.commit()
    from app.services import search as search_service

    with SessionLocal() as db:
        course = db.get(Course, cid)
        search_service.build_from_search(db, course)
        concepts = db.query(Concept).filter_by(course_id=cid).count()
        stage_concepts = {
            stage.concept_id for stage in db.query(Stage).filter_by(course_id=cid).all()
        }
        assert len(stage_concepts) == concepts


def test_search_build_records_per_concept_tasks(client):
    cid = _new_course(client, subject="数据结构")
    with SessionLocal() as db:
        tasks = db.query(SearchJob).filter_by(course_id=cid).all()
    assert tasks
    kinds = {task.task for task in tasks}
    assert {"concept", "example", "exercise", "video"} <= kinds
    assert all(task.course_id == cid for task in tasks)
