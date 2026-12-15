"""① 文字解析：同义词、中英混合、多轮澄清与规则优先的回归测试。"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import intake as intake_service


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_intake_expanded_phrases():
    en = intake_service.parse("Learn linear algebra in two weeks, 30 minutes a day")
    assert en["subject"] == "线性代数"
    assert en["deadline_days"] == 14
    assert en["daily_minutes"] == 30
    assert en["goal_type"] == "期末备考"  # 未说目的，默认值必须写明
    assert any("学习目的" in note for note in en["notes"])

    os_course = intake_service.parse(
        "Prepare for the operating system final exam in 3 weeks, daily 45 minutes"
    )
    assert os_course["subject"] == "操作系统"
    assert os_course["goal_type"] == "期末备考"
    assert os_course["deadline_days"] == 21
    assert os_course["daily_minutes"] == 45

    crash = intake_service.parse(
        "Crash course on data structures for 10 days, 1.5h/day"
    )
    assert crash["subject"] == "数据结构"
    assert crash["mode"] == "fast"
    assert crash["deadline_days"] == 10
    assert crash["daily_minutes"] == 90

    chinese = intake_service.parse("高数，两周半，每天一个半小时")
    assert chinese["subject"] == "高等数学"
    assert chinese["deadline_days"] == 18
    assert chinese["daily_minutes"] == 90

    # “a day”只表示每天时长，不能被误解析成 1 天期限。
    no_deadline = intake_service.parse("Learn linear algebra, 30 minutes a day")
    assert no_deadline["subject"] == "线性代数"
    assert no_deadline["daily_minutes"] == 30
    assert no_deadline["deadline_days"] == 7
    assert any("期限" in note for note in no_deadline["notes"])


def test_intake_multi_turn_merge_and_override():
    merged = intake_service.parse("概率论", history=["帮我准备下周的考试内容"])
    assert merged["subject"] == "概率论"
    assert merged["goal_type"] == "期末备考"
    assert merged["deadline_days"] == 7
    assert any("2 轮对话" in note for note in merged["notes"])

    # 后来明确纠正的目标覆盖前面的规则识别结果。
    corrected = intake_service.parse("考研", history=["概率论期末冲刺"])
    assert corrected["subject"] == "概率论"
    assert corrected["goal_type"] == "考研"

    # 后续补充强度/时长，不应把已有科目覆盖成确认语。
    default_ok = intake_service.parse("就按默认", history=["我想学线性代数"])
    assert default_ok["subject"] == "线性代数"

    minutes = intake_service.parse("每天1小时", history=["概率论"])
    assert minutes["subject"] == "概率论"
    assert minutes["daily_minutes"] == 60


def test_intake_rule_fields_are_not_overridden_by_model(monkeypatch):
    monkeypatch.setattr(intake_service.llm, "enabled", lambda: True)
    monkeypatch.setattr(
        intake_service.llm,
        "chat_json",
        lambda *args, **kwargs: {
            "subject": "高等数学",
            "goal_type": "考研",
            "mode": "deep",
            "deadline_days": 30,
            "daily_minutes": 120,
        },
    )
    result = intake_service.parse("概率论期末冲刺，7 天，帮我准备一下")
    assert result["subject"] == "概率论"
    assert result["goal_type"] == "期末备考"
    assert result["mode"] == "fast"
    assert result["deadline_days"] == 7
    # 只有规则没识别出的每天时长由模型补。
    assert result["daily_minutes"] == 120
    assert result["source"] == "rules+model"
    assert any("模型辅助补全" in note for note in result["notes"])


def test_intake_defaults_and_clarification_flags():
    vague = intake_service.parse("帮我准备下周的考试内容")
    assert vague["subject"] == ""
    assert vague["needs_clarification"] is True
    assert vague["clarifying_questions"]
    assert "subject" in vague["missing_fields"]
    assert any("学什么" in note for note in vague["notes"])

    no_questions = intake_service.parse("帮我准备下周的考试内容", clarify=False)
    assert no_questions["needs_clarification"] is False
    assert no_questions["clarifying_questions"] == []

    complete = intake_service.parse("概率论")
    assert complete["needs_clarification"] is False
    assert {"goal_type", "mode", "deadline_days", "daily_minutes"} <= set(
        complete["missing_fields"]
    )

    truncated = intake_service.parse("考研数学，每天45分钟，3个月")
    assert truncated["deadline_days"] == 60
    assert any("60 天" in note for note in truncated["notes"])


def test_intake_api_history_and_clarification(client):
    first = client.post("/intake/parse", json={"text": "帮我准备下周的考试内容"})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["needs_clarification"] is True
    assert body["subject"] == ""

    follow = client.post(
        "/intake/parse",
        json={"text": "概率论", "history": ["帮我准备下周的考试内容"]},
    )
    assert follow.status_code == 200, follow.text
    result = follow.json()
    assert result["subject"] == "概率论"
    assert result["needs_clarification"] is False
    assert "missing_fields" in result
    assert any("对话" in note for note in result["notes"])

    too_many = client.post(
        "/intake/parse", json={"text": "x", "history": ["a"] * 21}
    )
    assert too_many.status_code == 422
