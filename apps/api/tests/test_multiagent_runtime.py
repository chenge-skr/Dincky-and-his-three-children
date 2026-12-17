"""多 Agent DAG、并行产物与争议修复的纯服务测试（不依赖 TestClient）。"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.models import entities  # noqa: F401
from app.models.entities import (
    AgentArtifact,
    AgentTask,
    BuildJob,
    Concept,
    Course,
    Stage,
)
from app.services import generation
from app.services.agents import workers
from app.services.agents.build_pipeline import build_from_search
from app.services.agents.concept_team import run_concept_team


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_discovery_dag_runs_source_analysts_in_parallel(monkeypatch):
    monkeypatch.setenv("OFFLINE_MODE", "1")
    monkeypatch.setenv("KEYLESS_SEARCH", "0")
    with _session() as db:
        course = Course(
            subject="数据结构",
            goal_type="期末备考",
            mode="steady",
            deadline_days=7,
            daily_minutes=30,
            pack_id="custom",
            status="building",
            build_steps=[],
        )
        db.add(course)
        db.flush()
        db.add(BuildJob(course_id=course.id, status="running", phase="bootstrap"))
        db.commit()

        result = build_from_search(db, course)
        tasks = db.query(AgentTask).order_by(AgentTask.id).all()
        assert result["status"] == "built"
        assert result["concepts"] == 7
        assert sum(task.agent_type == "SourceAnalyst" for task in tasks) == 2
        architect = next(task for task in tasks if task.agent_type == "KnowledgeArchitect")
        assert set(architect.dependencies) == {"source-analysis-1", "source-analysis-2"}
        assert all(task.status == "done" for task in tasks)
        assert db.query(AgentArtifact).count() == len(tasks)
        assert db.query(Stage).count() == 7


def test_solver_conflict_runs_debate_then_repair(monkeypatch):
    monkeypatch.setattr(workers.llm, "enabled", lambda: True)
    monkeypatch.setattr(
        workers.llm,
        "chat_json",
        lambda system, *args, **kwargs: (
            {"unsupported": []}
            if "事实审查" in system
            else {"example": "例题", "citations": [{"evidence_id": 1, "quote": "原文"}]}
        ),
    )
    monkeypatch.setattr(
        generation,
        "generate_stage_content",
        lambda name, evidence: {
            "goal": "目标",
            "lecture": "讲解",
            "summary": "小结",
            "citations": [{"evidence_id": 1, "quote": "原文"}],
        },
    )
    calls = {"questions": 0}

    def fake_questions(*args, **kwargs):
        calls["questions"] += 1
        stem = "有争议" if calls["questions"] == 1 else "已修复"
        return [
            {
                "stem": stem,
                "options": [
                    {"id": "a", "text": "正确项", "correct": True},
                    {"id": "b", "text": "干扰项", "correct": False, "error_cause": "x"},
                ],
                "citations": [{"evidence_id": 1, "quote": "原文"}],
            }
        ]

    monkeypatch.setattr(generation, "generate_questions", fake_questions)
    monkeypatch.setattr(
        generation,
        "_solver_answer",
        lambda question, perspective="standard": "b" if question["stem"] == "有争议" else "a",
    )
    monkeypatch.setattr(
        "app.services.agents.workers.debate_service.evaluate_payload",
        lambda *args, **kwargs: {
            "rounds": [],
            "verdict": {"decision": "reject", "swap_consistent": True, "defects": []},
        },
    )
    monkeypatch.setattr(generation, "apply_stage_content", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        generation, "add_questions_to_stage", lambda db, course, stage, concept, questions: len(questions)
    )

    with _session() as db:
        course = Course(subject="测试", goal_type="系统学习", mode="steady")
        db.add(course)
        db.flush()
        job = BuildJob(course_id=course.id, status="running")
        concept = Concept(course_id=course.id, code="c1", name="测试概念")
        db.add_all([job, concept])
        db.flush()
        stage = Stage(course_id=course.id, concept_id=concept.id, order_index=0)
        db.add(stage)
        db.commit()

        result = run_concept_team(
            db,
            job,
            course,
            stage,
            concept,
            [{"evidence_id": 1, "text": "原文", "page": 1, "bbox": None, "locator": {}}],
            1,
        )
        agent_types = [row.agent_type for row in db.query(AgentTask).all()]
        assert result["authored"] is True
        assert result["questions"] == 1
        assert "DebateAgent" in agent_types
        assert "RepairAgent" in agent_types
        assert agent_types.count("SolverA") == 2
        assert agent_types.count("ReviewPanel") == 2


def test_runtime_tutor_gap_scout_and_coach_are_structured(monkeypatch):
    monkeypatch.setattr(workers.llm, "enabled", lambda: False)
    tutor = workers.TutorAgent().execute(
        {
            "question": "定义是什么？",
            "concept_name": "测试概念",
            "dialogue": "",
            "citations": [{"evidence_id": 1, "page": 2, "text": "这是证据原文。"}],
        }
    )
    assert tutor.payload["mode"] == "preset"
    assert tutor.payload["refused"] is False
    assert "证据原文" in tutor.payload["answer"]

    gap = workers.GapScoutAgent().execute(
        {"concept_code": "c1", "question": "缺少什么？", "reason": "evidence_missing"}
    )
    assert gap.payload["strategies"] == [
        "local_candidate_pool",
        "configured_search",
        "keyless_fallback",
    ]

    coach = workers.CoachAgent().execute(
        {
            "correct": False,
            "wrong_rounds": 2,
            "has_prerequisite": True,
            "question_id": 1,
            "concept_code": "c1",
        }
    )
    assert coach.payload["action"] == "prerequisite_descent"
