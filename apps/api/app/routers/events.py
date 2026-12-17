import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import (
    Card,
    BuildJob,
    Concept,
    ConceptEdge,
    Course,
    EventReceipt,
    MasterySnapshot,
    Message,
    Question,
    Stage,
    StudyState,
)
from ..schemas import EventIn, EventOut
from ..services.cards import card_to_dict, question_help
from ..services.catalog import course_dimensions
from ..services import calibration
from ..services.progress import add_activity, payload as today_payload, today_row
from ..services.reviews import schedule_after_attempt
from ..services.scoring import consecutive_wrong, mastery_for, record_attempt

router = APIRouter()

REMEDIES = {
    "confuse_conditional_with_joint": {
        "title": "先分清条件概率与联合概率",
        "text": "P(B|A) 是“在 A 已发生的前提下 B 发生”，P(A∩B) 是“两者同时发生”。前者是比值，后者是乘积的结果。",
        "target": "cond_prob",
    },
    "add_instead_of_multiply": {
        "title": "沿分支相乘，而不是相加",
        "text": "在树状图上，从根走到某个叶子要经过若干分支，概率是各分支条件概率相乘；只有互斥分支合并时才相加。",
        "target": "cond_prob",
    },
    "only_one_branch": {
        "title": "漏掉一条到达 B 的路径",
        "text": "全概率要把所有互斥且覆盖的路径都算上。先数清有几条分支能到 B，再逐条相乘后相加。",
        "target": "total_prob",
    },
    "numerator_only": {
        "title": "贝叶斯要除以分母",
        "text": "P(A|B) = P(B|A)P(A) / P(B)。分子只是一条路径，分母是全部路径之和。",
        "target": "bayes",
    },
}

HELP_TITLES = {1: "一点提示", 2: "分步引导", 3: "完整讲解"}


def _help_content(question: Question, level: int) -> str:
    return question_help(question, level)


def _remember_event(db: Session, course_id: int, body: EventIn) -> None:
    if body.event_id:
        db.add(
            EventReceipt(
                event_id=body.event_id,
                course_id=course_id,
                kind=body.type,
            )
        )


@router.post("/courses/{course_id}/events", response_model=EventOut)
def post_event(course_id: int, body: EventIn, db: Session = Depends(get_db)):
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "课程不存在")

    if body.event_id and db.get(EventReceipt, body.event_id):
        day_row = today_row(db, course_id)
        return EventOut(
            deduplicated=True,
            today=today_payload(course, day_row),
            mastery=mastery_for(db, course_id, course_dimensions(db, course)),
        )

    state = db.get(StudyState, course_id)
    if not state:
        state = StudyState(course_id=course_id, cursor=0)
        db.add(state)
        db.flush()

    if body.type != "answer":
        if body.playback_ms is not None:
            state.playback_ms = body.playback_ms
        if body.type == "skip":
            nxt = (
                db.query(Card)
                .filter(Card.course_id == course_id, Card.order_index >= state.cursor)
                .order_by(Card.order_index)
                .first()
            )
            if nxt:
                state.cursor = nxt.order_index + 1
            state.pending_help_level = 0
            day_row = add_activity(db, course_id)
            _remember_event(db, course_id, body)
            db.commit()
            return EventOut(today=today_payload(course, day_row))

        # help：三级帮助梯度，级别取本次与历史的最大值
        if body.type == "help":
            if body.question_id is None:
                raise HTTPException(422, "缺少 question_id")
            question = db.get(Question, body.question_id)
            if not question or question.course_id != course_id:
                raise HTTPException(404, "题目不存在")
            level = max(1, min(3, body.help_level or 1))
            content = _help_content(question, level)
            state.pending_help_level = max(state.pending_help_level, level)
            db.add(
                Message(
                    course_id=course_id,
                    role="assistant",
                    content=content,
                    meta={
                        "kind": "help",
                        "level": level,
                        "question_id": question.id,
                    },
                )
            )
            _remember_event(db, course_id, body)
            db.commit()
            return EventOut(
                help={"level": level, "title": HELP_TITLES[level], "content": content},
                mastery=mastery_for(db, course_id, course_dimensions(db, course)),
            )

        _remember_event(db, course_id, body)
        db.commit()
        return EventOut()

    if body.question_id is None or body.selected is None:
        raise HTTPException(422, "缺少 question_id 或 selected")

    question = db.get(Question, body.question_id)
    if not question or question.course_id != course_id:
        raise HTTPException(404, "题目不存在")

    effective_help = max(body.help_level, state.pending_help_level)
    correct_option_id = next(
        (
            str(option.get("id"))
            for option in (question.options or [])
            if isinstance(option, dict) and option.get("correct")
        ),
        None,
    )
    _, correct, cause = record_attempt(
        db, course_id, question, body.selected, effective_help
    )
    ability_update = calibration.update(db, course_id, question, correct)
    schedule_after_attempt(db, course, question, correct)
    state.pending_help_level = 0

    if body.review:
        selected_option = next(
            (
                option
                for option in (question.options or [])
                if option.get("id") == body.selected
            ),
            None,
        )
        remedy = None
        if selected_option and not selected_option.get("correct"):
            remedy_text = str(selected_option.get("remedy") or "").strip()
            if remedy_text:
                remedy = {
                    "title": str(
                        selected_option.get("remedy_title") or "针对这道题的纠错"
                    ).strip()
                    or "针对这道题的纠错",
                    "text": remedy_text,
                    "target": question.concept_code,
                }
            else:
                remedy = REMEDIES.get(
                    cause or "",
                    {
                        "title": "再检查一遍",
                        "text": "对照题干和本关讲义，重新梳理已知条件、目标以及对应的关键步骤，再试一次。",
                        "target": question.concept_code,
                    },
                )
        day_row = add_activity(db, course_id)
        _remember_event(db, course_id, body)
        db.commit()
        mastery = mastery_for(db, course_id, course_dimensions(db, course))
        return EventOut(
            correct=correct,
            correct_option_id=correct_option_id,
            error_cause=cause,
            remedy=remedy,
            mastery=mastery,
            independent=effective_help == 0,
            today=today_payload(course, day_row),
        )
    current = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index >= state.cursor)
        .order_by(Card.order_index)
        .first()
    )

    inserted: list[Card] = []
    remedy = None
    descent = None
    prerequisite = None
    base = current.order_index if current else state.cursor
    selected_option = next(
        (
            option
            for option in (question.options or [])
            if option.get("id") == body.selected
        ),
        None,
    )
    generated_remedy = None
    if selected_option and not selected_option.get("correct"):
        remedy_text = str(selected_option.get("remedy") or "").strip()
        if remedy_text:
            generated_remedy = {
                "title": str(
                    selected_option.get("remedy_title") or "针对这道题的纠错"
                ).strip()
                or "针对这道题的纠错",
                "text": remedy_text,
                "target": question.concept_code,
            }

    if not correct:
        wrong_rounds = consecutive_wrong(db, course_id, question.concept_code)
        prereq_edge = (
            db.query(ConceptEdge)
            .filter_by(course_id=course_id, dst=question.concept_code)
            .first()
        )
        stage = db.get(Stage, current.stage_id) if current else None

        db.query(Card).filter(
            Card.course_id == course_id, Card.order_index > base
        ).update({Card.order_index: Card.order_index + 2}, synchronize_session=False)

        if wrong_rounds >= 2 and prereq_edge:
            # 连续两轮没过：退到更小的前置知识点，原关标“待复测”
            pre_concept = (
                db.query(Concept)
                .filter_by(course_id=course_id, code=prereq_edge.src)
                .first()
            )
            pre_stage = (
                db.query(Stage).filter_by(course_id=course_id, concept_id=pre_concept.id).first()
                if pre_concept
                else None
            )
            lecture_text = ""
            if pre_stage:
                lecture = (
                    db.query(Card)
                    .filter_by(course_id=course_id, stage_id=pre_stage.id, type="lecture")
                    .first()
                )
                if lecture:
                    lecture_text = (lecture.payload or {}).get("text", "")
            title = f"建议先补：{pre_concept.name if pre_concept else prereq_edge.src}"
            text = lecture_text or "先回到更小的知识点，把定义和最基础的用法过一遍，再回来做这道题。"
            c1 = Card(
                course_id=course_id,
                stage_id=current.stage_id if current else 1,
                order_index=base + 1,
                type="prereq",
                payload={
                    "title": title,
                    "text": text,
                    "concept": prereq_edge.src,
                    "target": prereq_edge.src,
                },
            )
            db.add(c1)
            inserted.append(c1)
            c2 = Card(
                course_id=course_id,
                stage_id=current.stage_id if current else 1,
                order_index=base + 2,
                type="question",
                payload={
                    "question_code": question.code,
                    "concept": question.concept_code,
                    "needs_retest": True,
                },
            )
            db.add(c2)
            inserted.append(c2)
            if stage:
                stage.status = "needs_retest"
            descent = {
                "from": question.concept_code,
                "to": prereq_edge.src,
                "title": title,
            }
        else:
            remedy = generated_remedy or REMEDIES.get(
                cause or "",
                {
                    "title": "再检查一遍",
                    "text": "对照题干和本关讲义，重新梳理已知条件、目标以及对应的关键步骤，再试一次。",
                    "target": question.concept_code,
                },
            )
            if wrong_rounds == 1:
                target = remedy.get("target") or question.concept_code
                if prereq_edge:
                    pre = (
                        db.query(Concept)
                        .filter_by(course_id=course_id, code=prereq_edge.src)
                        .first()
                    )
                    target = prereq_edge.src
                    title = f"建议先补：{pre.name if pre else prereq_edge.src}"
                else:
                    title = f"建议先补：{remedy['title']}"
                prerequisite = {
                    "title": title,
                    "text": remedy["text"],
                    "target": target,
                    "minutes": 2,
                }
            c1 = Card(
                course_id=course_id,
                stage_id=current.stage_id if current else 1,
                order_index=base + 1,
                type="remedy",
                payload={
                    "title": remedy["title"],
                    "text": remedy["text"],
                    "concept": remedy["target"],
                },
            )
            db.add(c1)
            inserted.append(c1)

            theta_now = calibration.ensure_ability(db, course_id).theta
            alt = calibration.pick_question(
                db, course_id, question.concept_code, question.id, theta_now
            )
            if alt:
                c2 = Card(
                    course_id=course_id,
                    stage_id=current.stage_id if current else 1,
                    order_index=base + 2,
                    type="question",
                    payload={
                        "question_code": alt.code,
                        "concept": alt.concept_code,
                        "retest_of": question.code,
                    },
                )
                db.add(c2)
                inserted.append(c2)
        state.cursor = base + 1
    else:
        wrong_rounds = 0
        prereq_edge = None
        if current:
            stage = db.get(Stage, current.stage_id)
            if stage and stage.status in {"needs_retest", "qa_focus"}:
                stage.status = "ready"
        state.cursor = base + 1

    # Coach 只提出学习动作；判分、账本和卡片写入仍由确定性服务掌控。
    job = (
        db.query(BuildJob)
        .filter_by(course_id=course_id)
        .order_by(BuildJob.id.desc())
        .first()
    )
    if job:
        from ..services.agents.runtime import AgentRuntime
        from ..services.agents.workers import CoachAgent

        AgentRuntime(
            db,
            job,
            course_id,
            max_workers=1,
            update_job_phase=False,
            commit_changes=False,
        ).run(
            f"coach-{uuid.uuid4().hex[:12]}",
            CoachAgent(),
            {
                "correct": correct,
                "wrong_rounds": wrong_rounds,
                "has_prerequisite": prereq_edge is not None,
                "question_id": question.id,
                "concept_code": question.concept_code,
                "help_level": effective_help,
                "remedy": remedy,
            },
            scope=f"concept:{question.concept_code}",
            priority=88,
        )

    day_row = add_activity(db, course_id)
    _remember_event(db, course_id, body)
    db.commit()

    mastery = mastery_for(db, course_id, course_dimensions(db, course))
    db.add(
        MasterySnapshot(
            course_id=course_id,
            payload={"dimensions": mastery, "cursor": state.cursor, "question_id": question.id},
        )
    )
    db.commit()

    nxt = (
        db.query(Card)
        .filter(Card.course_id == course_id, Card.order_index >= state.cursor)
        .order_by(Card.order_index)
        .first()
    )
    return EventOut(
        correct=correct,
        correct_option_id=correct_option_id,
        error_cause=cause,
        remedy=remedy,
        inserted=[card_to_dict(db, c) for c in inserted],
        next_card=card_to_dict(db, nxt) if nxt else None,
        mastery=mastery,
        independent=effective_help == 0,
        descent=descent,
        prerequisite=prerequisite,
        today=today_payload(course, day_row),
        ability=ability_update,
    )
