from __future__ import annotations

from sqlalchemy.orm import Session

from ...models.entities import BuildJob, Concept, Course, Stage
from .. import generation
from ..catalog import course_dimensions
from .runtime import AgentRuntime
from .workers import (
    AssessmentDesigner,
    CitationCritic,
    DebateAgent,
    EvidenceCurator,
    ExampleDesigner,
    FactualCritic,
    LessonComposer,
    PedagogyCritic,
    RepairAgent,
    ReviewPanel,
    SolverAgent,
)


def run_concept_team(
    db: Session,
    job: BuildJob,
    course: Course,
    stage: Stage,
    concept: Concept,
    evidence: list[dict],
    question_count: int = 2,
    *,
    root_dependencies: list[str] | None = None,
    root_artifacts: list[str] | None = None,
) -> dict:
    """证据冻结后，讲解/例题/测评并行；审查通过后由单写入器发布。"""
    runtime = AgentRuntime(db, job, course.id, max_workers=3)
    prefix = f"concept-{concept.code}"
    curator = runtime.run(
        f"{prefix}-evidence-pack",
        EvidenceCurator(),
        {
            "concept_code": concept.code,
            "concept_name": concept.name,
            "evidence": evidence,
        },
        dependencies=root_dependencies or [],
        input_artifacts=root_artifacts or [],
        scope=f"concept:{concept.code}",
        priority=100 if stage.order_index == 0 else 70,
    )
    pack = curator.result.payload.get("evidence") or []
    common = {"concept_name": concept.name, "evidence": pack}
    drafts = runtime.run_parallel(
        [
            {
                "task_key": f"{prefix}-lesson",
                "agent": LessonComposer(),
                "payload": common,
                "dependencies": [curator.task.task_key],
                "input_artifacts": [curator.artifact.artifact_key],
                "scope": f"concept:{concept.code}",
                "priority": 98 if stage.order_index == 0 else 65,
            },
            {
                "task_key": f"{prefix}-example",
                "agent": ExampleDesigner(),
                "payload": common,
                "dependencies": [curator.task.task_key],
                "input_artifacts": [curator.artifact.artifact_key],
                "scope": f"concept:{concept.code}",
                "priority": 97 if stage.order_index == 0 else 64,
            },
            {
                "task_key": f"{prefix}-assessment",
                "agent": AssessmentDesigner(),
                "payload": {
                    **common,
                    "count": question_count,
                    "dimensions": course_dimensions(db, course),
                },
                "dependencies": [curator.task.task_key],
                "input_artifacts": [curator.artifact.artifact_key],
                "scope": f"concept:{concept.code}",
                "priority": 96 if stage.order_index == 0 else 63,
            },
        ]
    )
    by_type = {item.result.artifact_type: item for item in drafts}
    lesson = by_type.get("lesson_draft")
    example = by_type.get("example_draft")
    assessment = by_type.get("assessment_draft")
    lesson_payload = lesson.result.payload if lesson else {}
    example_payload = example.result.payload if example else {}
    questions = (assessment.result.payload.get("questions") if assessment else []) or []
    review_input = {
        "lesson": lesson_payload,
        "example": example_payload,
        "questions": questions,
        "evidence": pack,
    }
    independent_reviews = runtime.run_parallel(
        [
            {
                "task_key": f"{prefix}-solver-a",
                "agent": SolverAgent("standard"),
                "payload": {"questions": questions},
                "dependencies": [assessment.task.task_key] if assessment else [],
                "scope": f"concept:{concept.code}",
                "priority": 59,
            },
            {
                "task_key": f"{prefix}-solver-b",
                "agent": SolverAgent("adversarial"),
                "payload": {"questions": questions},
                "dependencies": [assessment.task.task_key] if assessment else [],
                "scope": f"concept:{concept.code}",
                "priority": 59,
            },
            {
                "task_key": f"{prefix}-citation-critic",
                "agent": CitationCritic(),
                "payload": review_input,
                "dependencies": [item.task.task_key for item in drafts],
                "scope": f"concept:{concept.code}",
                "priority": 58,
            },
            {
                "task_key": f"{prefix}-factual-critic",
                "agent": FactualCritic(),
                "payload": review_input,
                "dependencies": [item.task.task_key for item in drafts],
                "scope": f"concept:{concept.code}",
                "priority": 58,
            },
            {
                "task_key": f"{prefix}-pedagogy-critic",
                "agent": PedagogyCritic(),
                "payload": review_input,
                "dependencies": [item.task.task_key for item in drafts],
                "scope": f"concept:{concept.code}",
                "priority": 58,
            },
        ]
    )
    solver_reports = [
        item.result.payload for item in independent_reviews if item.result.artifact_type == "solver_report"
    ]
    critic_reports = [
        item.result.payload for item in independent_reviews if item.result.artifact_type == "critic_report"
    ]
    debate = runtime.run(
        f"{prefix}-debate",
        DebateAgent(),
        {"questions": questions, "solver_reports": solver_reports, "evidence": pack},
        dependencies=[
            item.task.task_key
            for item in independent_reviews
            if item.result.artifact_type == "solver_report"
        ],
        input_artifacts=[
            item.artifact.artifact_key
            for item in independent_reviews
            if item.result.artifact_type == "solver_report"
        ],
        scope=f"concept:{concept.code}",
        priority=57,
    )
    for report in debate.result.payload.get("reports") or []:
        index = int(report.get("index", -1))
        if 0 <= index < len(questions):
            log = list(questions[index].get("repair_log") or [])
            log.append(
                {
                    "debate": {
                        "decision": (report.get("verdict") or {}).get("decision"),
                        "swap_consistent": (report.get("verdict") or {}).get("swap_consistent"),
                        "defects": [
                            item.get("type") for item in (report.get("verdict") or {}).get("defects", [])
                        ],
                    }
                }
            )
            questions[index]["repair_log"] = log
    review = runtime.run(
        f"{prefix}-review",
        ReviewPanel(),
        {
            **review_input,
            "solver_reports": solver_reports,
            "critic_reports": critic_reports,
            "debate_reports": debate.result.payload.get("reports") or [],
        },
        dependencies=[item.task.task_key for item in independent_reviews] + [debate.task.task_key],
        input_artifacts=[item.artifact.artifact_key for item in independent_reviews]
        + [debate.artifact.artifact_key],
        scope=f"concept:{concept.code}",
        priority=95 if stage.order_index == 0 else 60,
    )
    final_review = review
    if review.result.payload.get("decision") == "repair":
        repair = runtime.run(
            f"{prefix}-repair",
            RepairAgent(),
            {
                "concept_name": concept.name,
                "evidence": pack,
                "count": question_count,
                "dimensions": course_dimensions(db, course),
                "defects": review.result.payload.get("defects") or [],
            },
            dependencies=[review.task.task_key],
            input_artifacts=[review.artifact.artifact_key],
            scope=f"concept:{concept.code}",
            priority=57,
        )
        repaired_questions = repair.result.payload.get("questions") or []
        repaired_input = {**review_input, "questions": repaired_questions}
        reruns = runtime.run_parallel(
            [
                {
                    "task_key": f"{prefix}-repair-solver-a",
                    "agent": SolverAgent("standard"),
                    "payload": {"questions": repaired_questions},
                    "dependencies": [repair.task.task_key],
                    "scope": f"concept:{concept.code}",
                },
                {
                    "task_key": f"{prefix}-repair-solver-b",
                    "agent": SolverAgent("adversarial"),
                    "payload": {"questions": repaired_questions},
                    "dependencies": [repair.task.task_key],
                    "scope": f"concept:{concept.code}",
                },
                {
                    "task_key": f"{prefix}-repair-citation-critic",
                    "agent": CitationCritic(),
                    "payload": repaired_input,
                    "dependencies": [repair.task.task_key],
                    "scope": f"concept:{concept.code}",
                },
            ]
        )
        repaired_solvers = [
            item.result.payload for item in reruns if item.result.artifact_type == "solver_report"
        ]
        repaired_critics = [
            item.result.payload for item in reruns if item.result.artifact_type == "critic_report"
        ]
        # 讲解事实/教学审查仍然有效，题目引用与双 Solver 使用修复后的新结果。
        repaired_critics.extend(
            report for report in critic_reports if report.get("critic") != "CitationCritic"
        )
        final_review = runtime.run(
            f"{prefix}-repair-review",
            ReviewPanel(),
            {
                **repaired_input,
                "solver_reports": repaired_solvers,
                "critic_reports": repaired_critics,
            },
            dependencies=[item.task.task_key for item in reruns],
            input_artifacts=[item.artifact.artifact_key for item in reruns],
            scope=f"concept:{concept.code}",
            priority=56,
        )
        questions = repaired_questions
    if final_review.result.payload.get("decision") != "pass":
        return {"authored": False, "questions": 0, "review": final_review.result.payload}

    # Publisher：唯一允许写正式 Card/Question 的位置，避免并行 Agent 写库。
    content = dict((lesson.result.payload.get("content") if lesson else {}) or {})
    example_payload = example_payload or {}
    if example_payload.get("example"):
        content["example"] = example_payload["example"]
        if not content.get("citations"):
            content["citations"] = example_payload.get("citations") or []
    authored = bool(content and generation.apply_stage_content(db, stage, content))
    created = generation.add_questions_to_stage(db, course, stage, concept, questions)
    return {
        "authored": authored,
        "questions": created,
        "review": final_review.result.payload,
    }
