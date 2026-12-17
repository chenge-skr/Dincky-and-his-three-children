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
from app.models.entities import Concept, Course, Evidence, Resource, SubtitleCue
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
