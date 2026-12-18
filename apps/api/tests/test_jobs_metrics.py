"""③ 后台任务/重试、搜索缓存限流、指标接口回归测试。"""
import time
import threading

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import search as search_service
from app.services import uploads, jobs


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _wait_build(client, cid: int, timeout: float = 12.0) -> dict:
    deadline = time.time() + timeout
    body = {}
    while time.time() < deadline:
        body = client.get(f"/courses/{cid}/build").json()
        if body.get("status") == "ready" and body.get("job_status") == "done":
            return body
        if body.get("status") == "failed" and body.get("job_status") == "failed":
            return body
        time.sleep(0.05)
    raise AssertionError(f"后台构建超时：{body}")


def test_async_build_progress_and_traces(client):
    created = client.post(
        "/courses",
        json={
            "subject": "数据结构",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
            "async_build": True,
        },
    )
    assert created.status_code == 200, created.text
    cid = created.json()["id"]
    assert created.json()["status"] == "building"

    build = _wait_build(client, cid)
    assert build["ready"] is True
    assert build["job_status"] == "done"
    assert build["job_phase"] == "published"
    assert build["first_stage_id"] is not None
    assert [step["key"] for step in build["steps"]] == ["scope", "match", "stage"]

    traces = client.get(f"/courses/{cid}/traces").json()["events"]
    assert any(e["agent"] == "Orchestrator" and e["phase"] == "queue" for e in traces)
    assert any(e["agent"] == "Scout" for e in traces)
    assert any(e["agent"] == "RequirementAnalyst" for e in traces)
    assert any(e["agent"] == "KnowledgeArchitect" for e in traces)
    graph = client.get(f"/courses/{cid}/agents")
    assert graph.status_code == 200, graph.text
    tasks = graph.json()["tasks"]
    assert tasks
    assert all(task["status"] == "done" for task in tasks)
    assert sum(task["agent_type"] == "SourceAnalyst" for task in tasks) == 2
    source_tasks = [task for task in tasks if task["agent_type"] == "SourceAnalyst"]
    assert all(task["dependencies"] == ["source-candidates"] for task in source_tasks)
    architect = next(task for task in tasks if task["agent_type"] == "KnowledgeArchitect")
    assert len(architect["dependencies"]) == 2
    assert architect["artifact_type"] == "concept_graph_proposal"
    concepts = client.get(f"/courses/{cid}/concepts").json()["concepts"]
    assert concepts


def test_failed_build_can_retry(client, monkeypatch):
    real = search_service.build_from_search
    calls = {"n": 0}

    def flaky(db, course):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("模拟检索提供方超时")
        return real(db, course)

    monkeypatch.setattr(search_service, "build_from_search", flaky)
    created = client.post(
        "/courses",
        json={
            "subject": "数据结构",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
            "async_build": True,
        },
    )
    cid = created.json()["id"]
    failed = _wait_build(client, cid)
    assert failed["status"] == "failed"
    assert failed["job_status"] == "failed"
    assert failed["retryable"] is True
    assert "模拟检索提供方超时" in (failed["job_error"] or "")

    # 等后台线程 finally 清理 active 标记。
    time.sleep(0.2)
    retried = client.post(f"/courses/{cid}/build/retry")
    assert retried.status_code == 200, retried.text
    done = _wait_build(client, cid)
    assert done["status"] == "ready"
    assert done["ready"] is True
    assert calls["n"] == 2
    assert client.get(f"/courses/{cid}/concepts").json()["concepts"]


def test_material_build_returns_before_parsing_and_reports_progress(client, monkeypatch, tmp_path):
    monkeypatch.setattr(uploads, "UPLOAD_DIR", tmp_path)
    entered, release = threading.Event(), threading.Event()
    real = uploads.ingest_file

    def slow(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(uploads, "ingest_file", slow)
    monkeypatch.setattr(search_service, "build_from_search", lambda *args, **kwargs: pytest.fail("上传资料时不应检索建课"))
    course = client.post("/courses", json={"subject": "光学", "await_materials": True}).json()
    cid = course["id"]
    assert not client.get(f"/courses/{cid}/concepts").json()["concepts"]
    try:
        response = client.post(f"/courses/{cid}/resources/compile", files=[("files", ("diffraction.txt", "光的衍射\n光通过狭缝时会发生衍射。".encode(), "text/plain"))])
        assert response.status_code == 202, response.text
        assert entered.wait(3)
        state = client.get(f"/courses/{cid}/build").json()
        assert state["status"] == "building" and state["job_phase"] == "parse_material"
        assert not state["first_stage_ready"]
        assert client.get(f"/courses/{cid}/traces").status_code == 200
    finally:
        release.set()
    finished = _wait_build(client, cid)
    assert finished["ready"] and finished["first_stage_ready"]
    assert client.get(f"/courses/{cid}/resources").json()["resources"][0]["evidences"] > 0


def test_material_build_retry_preserves_successful_files(client, monkeypatch, tmp_path):
    monkeypatch.setattr(uploads, "UPLOAD_DIR", tmp_path)
    real = uploads.ingest_file
    calls = []

    def flaky(db, cid, filename, payload, **kwargs):
        calls.append(filename)
        if filename == "second.txt" and calls.count(filename) == 1:
            raise RuntimeError("模拟解析失败")
        return real(db, cid, filename, payload, **kwargs)

    monkeypatch.setattr(uploads, "ingest_file", flaky)
    cid = client.post("/courses", json={"subject": "光学", "await_materials": True}).json()["id"]
    response = client.post(f"/courses/{cid}/resources/compile", files=[
        ("files", ("first.txt", "光的衍射\n光通过狭缝时发生衍射。".encode(), "text/plain")),
        ("files", ("second.txt", "光的干涉\n两束相干光叠加形成干涉条纹。".encode(), "text/plain")),
    ])
    assert response.status_code == 202
    failed = _wait_build(client, cid)
    assert failed["retryable"] and "模拟解析失败" in failed["job_error"]
    deadline = time.monotonic() + 3
    while jobs.is_active(cid) and time.monotonic() < deadline:
        time.sleep(0.05)
    retried = client.post(f"/courses/{cid}/build/retry")
    assert retried.status_code == 200, retried.text
    assert _wait_build(client, cid)["ready"]
    assert calls == ["first.txt", "second.txt", "second.txt"]
    assert len(client.get(f"/courses/{cid}/resources").json()["resources"]) == 2


def test_search_cache_and_url_guard(monkeypatch):
    monkeypatch.setenv("SEARCH_CACHE_TTL_SECONDS", "60")
    monkeypatch.setenv("SEARCH_MIN_INTERVAL_MS", "0")
    search_service.clear_cache()

    class FakeProvider:
        name = "fake"

        def __init__(self):
            self.search_calls = 0
            self.fetch_calls = 0

        def search(self, query, count=5):
            self.search_calls += 1
            return [{"title": "示例", "url": "https://example.com/a", "snippet": ""}]

        def fetch(self, url):
            self.fetch_calls += 1
            return "缓存正文"

    provider = FakeProvider()
    chain = search_service.ChainProvider([provider])
    first = chain.search("cache-query", 1)
    second = chain.search("cache-query", 1)
    assert first == second
    assert provider.search_calls == 1

    assert chain.fetch("https://example.com/a") == "缓存正文"
    assert chain.fetch("https://example.com/a") == "缓存正文"
    assert provider.fetch_calls == 1
    stats = search_service.cache_stats()
    assert stats["hits"] >= 2
    assert stats["stores"] >= 2

    assert search_service.is_public_url("https://example.com/page") is True
    assert search_service.is_public_url("http://127.0.0.1:8000/") is False
    assert search_service.is_public_url("http://localhost:8000/") is False
    assert search_service.is_public_url("http://169.254.169.254/latest") is False
    assert search_service.is_public_url("file:///etc/passwd") is False
    search_service.clear_cache()


def test_metrics_endpoint(client):
    response = client.get("/metrics")
    assert response.status_code == 200, response.text
    data = response.json()
    assert "build_jobs" in data
    assert "resources" in data
    assert "evidences" in data
    assert "questions" in data
    assert "qa" in data
    assert "search_cache" in data
    assert "agents" in data
    assert "tasks" in data["agents"]
    assert "artifacts" in data["agents"]
    assert "generated_at" in data
    assert "hits" in data["search_cache"]
    assert client.get("/health/metrics").status_code == 200


def test_migrations_are_idempotent():
    from sqlalchemy import create_engine, text

    from app.core.migrations import run_migrations

    from app.core.migrations import MIGRATIONS

    engine = create_engine("sqlite://")
    assert {
        "0001_baseline",
        "0002_content_review",
        "0003_multiagent_control_plane",
        "0004_learning_mode",
        "0005_user_feedback",
    } <= set(run_migrations(engine))
    assert run_migrations(engine) == []
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM schema_migrations")).scalar() == len(MIGRATIONS)
