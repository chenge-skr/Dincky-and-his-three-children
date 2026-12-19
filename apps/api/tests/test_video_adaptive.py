"""Budget, true PTS, multi-modal evidence and progressive retrieval regressions."""
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.models.entities import Card, Concept, Course, Evidence, Resource, SubtitleCue
from app.services import video_index, video_jobs, video_retrieval
from app.services.video_models import unit


def test_budgeted_selection_retains_short_event():
    candidates = []
    features = []
    for index in range(90):
        special = index == 28
        candidates.append({"t": index * 1000, "visual": 0.0, "local": float(special)})
        features.append(np.full(16, float(special), dtype=np.float32))
    video_index.score_candidates(candidates, [{"start": 28000, "end": 29000, "text": "关键公式，因此必须使用条件概率"}], 1000)
    picked = video_index.choose_frames(candidates, features, 5, 90000)
    assert 28 in picked
    assert len(picked) == 5 and len(set(picked)) == 5
    assert min(picked) < 30 and max(picked) >= 60


def test_anchor_graph_has_bounded_links_and_time_sensitive_state():
    frames = [{"id": i, "t": i * 65000, "lines": [{"text": "条件概率与联合概率"}], "local": 0.3,
               "visual_embedding": unit([1, i % 2]).tolist(), "dynamic_embedding": unit([1, 1]).tolist()} for i in range(12)]
    signals = [{"t": row["t"], "visual": 0.8} for row in frames]
    segments = video_index.build_anchors(frames, [], 12 * 65000, signals)
    assert len(segments) == 12
    assert all(len(segment["links"]) <= 6 for segment in segments)
    assert all(abs(sum(segment["gates"].values()) - 1) < 1e-6 for segment in segments)
    assert segments[1]["state"] != segments[1]["visual_anchor"]
    anchors = video_index.knowledge_anchors(segments)
    assert sorted(i for anchor in anchors for i in anchor["segment_ids"]) == list(range(12))
    assert all(len(anchor["segment_ids"]) <= 8 for anchor in anchors)


def test_learned_checkpoint_and_rule_switch(monkeypatch):
    from app.services import knowledge_gain

    candidates = [{"t": i * 1000, "visual": 0.1, "local": 0.2} for i in range(5)]
    layouts = [np.linspace(0, i / 5, 16, dtype=np.float32) for i in range(5)]
    video_index.score_candidates(candidates, [], 1000)
    monkeypatch.setenv("VIDEO_GAIN_MODE", "learned")
    values = knowledge_gain.predict(candidates, layouts)
    assert values is not None and values.shape == (5,) and np.all((values >= 0) & (values <= 1))
    assert video_index.apply_learned_scores(candidates, layouts)
    assert len(video_index.choose_frames(candidates, layouts, 3, 5000, learned=True)) == 3
    monkeypatch.setenv("VIDEO_GAIN_MODE", "rules")
    assert knowledge_gain.predict(candidates, layouts) is None


def test_video_curriculum_omits_repeated_header_and_runs_agent_team(monkeypatch):
    from app.models.entities import AgentTask
    from app.services import llm, video_curriculum

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    # Execute the actual Agent DAG with deterministic model responses, without a paid network call.
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "chat_json", lambda *args, **kwargs: {})
    with sessions() as db:
        course = Course(subject="概率论", goal_type="系统学习", pack_id="custom", learning_mode="assist")
        db.add(course)
        db.flush()
        resource = Resource(course_id=course.id, kind="video", title="概率课堂", url="", license="user-upload")
        db.add(resource)
        db.flush()
        frames, segments = [], []
        for i, topic in enumerate(("条件概率表示事件发生的条件概率。", "全概率公式将互斥路径的概率相加。", "贝叶斯公式利用已知条件反推概率。")):
            lines = []
            for j, text in enumerate(("概率论课程第三讲", topic)):
                box = [0.1, 0.1 + j * 0.2, 0.9, 0.25 + j * 0.2]
                row = Evidence(course_id=course.id, resource_id=resource.id, text=text, t_start=i * 5000, t_end=i * 5000 + 1, bbox=box, locator={"kind": "video_frame"})
                db.add(row)
                db.flush()
                lines.append({"text": text, "bbox": box, "evidence_id": row.id})
            frames.append({"id": i, "lines": lines})
            segments.append({"id": i, "start": i * 5000, "end": (i + 1) * 5000, "frame_ids": [i]})
        db.commit()
        result = video_curriculum.compile_index(db, resource, {"frames": frames, "segments": segments, "cues": [], "knowledge_anchors": []})
        assert result["status"] == "ready" and result["stages"] == 3
        assert all("概率论课程第三讲" not in row["text"] for row in result["sections"])
        tasks = db.query(AgentTask).filter_by(course_id=course.id).all()
        source = next(task for task in tasks if task.agent_type == "SourceAnalyst")
        packs = [task for task in tasks if task.agent_type == "EvidenceCurator"]
        assert len(packs) == 3 and all(source.task_key in task.dependencies for task in packs)
        assert any(task.agent_type == "AssessmentDesigner" for task in tasks)


def test_video_sentence_title_does_not_blank_whole_question():
    from app.services import generation

    sentence = "这一次我们把条件概率画成树状图来了解不同路径。"
    questions = generation.generate_rule_questions(sentence, [{"evidence_id": 1, "text": sentence}],
                                                   other_concepts=["联合概率", "全概率公式"], keywords=[sentence, "条件概率"])
    assert questions and questions[0]["stem"].endswith("这一次我们把____画成树状图来了解不同路径。")


def _video(root: Path) -> Path:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg / ffprobe 未安装")
    colors = [(25, 50, 160), (160, 45, 30), (15, 125, 70)]
    labels = ["CONDITIONAL PROBABILITY", "BAYES FORMULA", "TOTAL PROBABILITY"]
    for index, (color, label) in enumerate(zip(colors, labels)):
        image = Image.new("RGB", (640, 360), color)
        ImageDraw.Draw(image).text((70, 100), label, fill="white", font_size=32)
        image.save(root / f"slide{index}.png")
    subtitles = root / "subtitles.srt"
    subtitles.write_text("1\n00:00:00,000 --> 00:00:04,500\n条件概率定义为联合概率除以已知事件概率。\n\n2\n00:00:05,000 --> 00:00:06,800\n贝叶斯公式使用全概率计算分母。\n\n3\n00:00:07,000 --> 00:00:13,500\n全概率将互斥路径的概率相加。\n", encoding="utf-8")
    path = root / "lecture.mp4"
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
    for index, length in enumerate((5, 2, 7)):
        command.extend(["-loop", "1", "-framerate", "5", "-t", str(length), "-i", str(root / f"slide{index}.png")])
    command.extend(["-i", str(subtitles), "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[out]", "-map", "[out]", "-map", "3:s", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:s", "mov_text", str(path)])
    subprocess.run(command, capture_output=True, check=True, timeout=45)
    return path


def test_real_video_decode_index_and_progressive_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFLINE_MODE", "1")
    monkeypatch.setenv("VIDEO_CLIP_MODEL", "")
    monkeypatch.setenv("VIDEO_VIDEOMAE_MODEL", "")
    monkeypatch.setenv("VIDEO_FRAME_BUDGET", "7")
    monkeypatch.setenv("OCR_ENGINE", "none")
    # OCR behavior isolated from optional platform binaries; the original
    # pixels and real embedded subtitle/PTS are produced by FFmpeg.
    def recognize(image):
        rgb = np.asarray(image).mean(axis=(0, 1))
        text = ("贝叶斯公式" if np.argmax(rgb) == 0 else "全概率公式" if np.argmax(rgb) == 1 else "条件概率定义")
        return [{"text": text, "bbox": [0.1, 0.2, 0.7, 0.35], "confidence": 0.99}]
    monkeypatch.setattr(video_index, "_recognize", recognize)
    root = tmp_path / "uploads"
    monkeypatch.setattr(video_jobs, "UPLOADS", root)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as db:
        course = Course(subject="概率论", goal_type="系统学习")
        db.add(course)
        db.flush()
        cid = course.id
        db.add(Concept(course_id=cid, code="bayes", name="贝叶斯公式", keywords=["贝叶斯"]))
        db.commit()
        directory = root / str(cid)
        directory.mkdir(parents=True)
        path = _video(directory)
        resource = Resource(course_id=cid, kind="video", title="课堂", url=str(path), license="user-upload", meta={"content_hash": "abc"})
        db.add(resource)
        db.commit()
        rid = resource.id
    index = video_jobs.process_resource(rid, sessions)
    assert 0 < len(index["frames"]) <= 7
    assert all(0 <= row["t"] < index["duration_ms"] for row in index["frames"])
    assert index["metrics"]["audio_mode"] == "embedded_subtitles"
    assert index["metrics"]["cues"] == 3
    assert any(5000 <= row["t"] < 7000 for row in index["frames"])
    with sessions() as db:
        resource = db.get(Resource, rid)
        assert video_jobs.load_index(resource)
        assert db.query(SubtitleCue).filter_by(resource_id=rid).count() == 3
        assert db.query(Evidence).filter_by(resource_id=rid, concept_code="bayes").count() > 0
        result = video_retrieval.ask_indexed(db, resource, index, 5500, "这个公式为什么需要全概率？", [0.1, 0.2, 0.7, 0.35])
        assert not result["declined"]
        assert {"frame", "cue"} <= {row["kind"] for row in result["citations"]}
        assert len([row for row in result["citations"] if row["kind"] == "frame" and row["text"] == "贝叶斯公式"]) == 1
        assert any(item["stage"] == "focused_decode" for item in result["trace"])
        assert all(db.get(Evidence, citation["evidence_id"]) is not None for citation in result["citations"])
        assert any(row["image_url"] and row["bbox"] for row in result["citations"] if row["kind"] == "frame")
        rejected = video_retrieval.ask_indexed(db, resource, index, 11000, "量子纠缠如何产生？")
        assert rejected["declined"]
        assert any(item["stage"] == "sparse_anchor_graph" for item in rejected["trace"])
        assert video_retrieval.ask_indexed(db, resource, index, 30000, "这里讲什么？")["declined"]
        with pytest.raises(ValueError):
            video_retrieval.valid_bbox([0.7, 0.5, 0.2, 0.3])


def test_upload_api_to_indexed_video_question(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setenv("OFFLINE_MODE", "1")
    monkeypatch.setenv("VIDEO_CLIP_MODEL", "")
    monkeypatch.setenv("VIDEO_VIDEOMAE_MODEL", "")
    monkeypatch.setenv("VIDEO_FRAME_BUDGET", "4")
    monkeypatch.setenv("OCR_ENGINE", "none")
    monkeypatch.setattr(video_jobs, "UPLOADS", tmp_path / "uploads")
    monkeypatch.setattr(video_index, "_recognize", lambda image: [{"text": "贝叶斯公式", "bbox": [0.1, 0.2, 0.7, 0.35], "confidence": 0.99}])
    path = _video(tmp_path)
    with TestClient(app) as client:
        created = client.post("/courses", json={"subject": "视频检验课", "force_custom": True, "async_build": False})
        assert created.status_code == 200, created.text
        cid = created.json()["id"]
        with path.open("rb") as handle:
            uploaded = client.post(f"/courses/{cid}/resources/upload", files={"file": ("lecture.mp4", handle, "video/mp4")})
        assert uploaded.status_code == 200, uploaded.text
        rid = uploaded.json()["resource"]["id"]
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            item = next(row for row in client.get(f"/courses/{cid}/videos").json()["videos"] if row["resource_id"] == rid)
            if item["index_status"] in {"ready", "partial", "failed"}:
                break
            time.sleep(0.1)
        assert item["index_status"] == "ready", item
        assert item["index_metrics"]["selected_frames"] <= 4
        media = client.get(item["src"].removeprefix("/api"), headers={"Range": "bytes=0-63"})
        assert media.status_code == 206 and len(media.content) == 64
        result = client.post(f"/courses/{cid}/videos/ask", json={"resource_id": rid, "t_ms": 5500, "question": "这个公式是什么？", "bbox": [0.1, 0.2, 0.7, 0.35]})
        assert result.status_code == 200, result.text
        assert not result.json()["declined"]
        frame = next(citation for citation in result.json()["citations"] if citation["kind"] == "frame")
        image = client.get(frame["image_url"].removeprefix("/api"))
        assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
        timeline = client.get(f"/courses/{cid}/videos/{rid}/timeline")
        assert timeline.status_code == 200 and timeline.json()["segments"]


def test_video_only_material_build_completes_course_and_preserves_on_reindex(tmp_path, monkeypatch):
    import time
    from fastapi.testclient import TestClient
    from app.core.db import SessionLocal
    from app.main import app
    from app.services import uploads

    for key in ("VIDEO_CLIP_MODEL", "VIDEO_VIDEOMAE_MODEL", "VIDEO_ASR_MODEL"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("OFFLINE_MODE", "1")
    monkeypatch.setenv("OCR_ENGINE", "none")
    monkeypatch.setenv("VIDEO_FRAME_BUDGET", "7")
    monkeypatch.setattr(video_jobs, "UPLOADS", tmp_path / "uploads")
    monkeypatch.setattr(uploads, "UPLOAD_DIR", tmp_path / "uploads")

    def recognize(image):
        text = ["贝叶斯公式", "全概率公式", "条件概率"] [int(np.argmax(np.asarray(image).mean(axis=(0, 1))))]
        return [{"text": text, "bbox": [0.1, 0.2, 0.7, 0.35], "confidence": 0.99}]

    monkeypatch.setattr(video_index, "_recognize", recognize)
    path = _video(tmp_path)
    with TestClient(app) as client:
        cid = client.post("/courses", json={"subject": "视频概率课", "await_materials": True}).json()["id"]
        with path.open("rb") as handle:
            response = client.post(f"/courses/{cid}/resources/compile", files={"files": ("lecture.mp4", handle, "video/mp4")})
        assert response.status_code == 202, response.text
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            state = client.get(f"/courses/{cid}/build").json()
            if state.get("job_status") in ("done", "failed"):
                break
            time.sleep(0.1)
        assert state["ready"] and state["first_stage_ready"], state
        videos = client.get(f"/courses/{cid}/videos").json()["videos"]
        assert videos[0]["index_metrics"]["curriculum_status"] == "ready"
        assert videos[0]["index_metrics"]["curriculum_stages"] >= 2
        assert videos[0]["index_metrics"]["curriculum_questions"] > 0
        current = client.get(f"/courses/{cid}/current").json()
        assert current["card"] and not current["finished"]
        with SessionLocal() as db:
            cards = db.query(Card).filter_by(course_id=cid).all()
            clips = [card for card in cards if card.type == "video"]
            assert clips and all(card.payload["start_ms"] < card.payload["end_ms"] for card in clips)
            assert any(card.type == "question" for card in cards)
            before = len(cards)
        rid = videos[0]["resource_id"]
        assert client.post(f"/courses/{cid}/videos/{rid}/index").status_code == 200
        deadline = time.monotonic() + 20
        while video_jobs.is_active(cid) and time.monotonic() < deadline:
            time.sleep(0.1)
        with SessionLocal() as db:
            assert db.query(Card).filter_by(course_id=cid).count() == before
