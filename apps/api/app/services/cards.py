"""卡片渲染：把题目数据合并进卡片 payload，前端一次拿全。"""
import math

from sqlalchemy.orm import Session

from ..models.entities import Card, Concept, Course, Question, Stage


def question_help(question: Question, level: int) -> str:
    hint = (question.hints or {}).get(str(level))
    if isinstance(hint, list):
        return "\n".join(f"{i + 1}. {step}" for i, step in enumerate(hint))
    if isinstance(hint, str) and hint.strip():
        return hint
    return (
        "先回到题干，圈出已知条件与要求的目标；再对照本关讲义里的定义和步骤，"
        "逐条检查自己卡在哪一步，不要直接猜结论。"
    )


def estimate_stage_minutes(cards: list[Card]) -> int:
    """按实际卡片内容估算关卡时长；不能用原始 PPT 页数直接乘 3 分钟。"""
    total = 0.0
    for card in cards:
        payload = card.payload or {}
        if card.type == "lecture":
            chars = len(str(payload.get("text") or ""))
            total += max(2, min(15, math.ceil(chars / 260)))
        elif card.type == "example":
            chars = len(str(payload.get("text") or ""))
            total += max(1, min(8, math.ceil(chars / 300)))
        elif card.type == "question":
            total += 2
        else:
            total += 1
    # 设计稿要求一关控制在 6–12 分钟；过长内容应拆分知识点，而不是继续拉长单关。
    return max(6, min(12, round(total)))


def refresh_stage_estimate(db: Session, stage: Stage, concept: Concept | None = None) -> int:
    db.flush()
    cards = (
        db.query(Card)
        .filter_by(course_id=stage.course_id, stage_id=stage.id)
        .all()
    )
    minutes = estimate_stage_minutes(cards)
    stage.est_minutes = minutes
    if concept is not None:
        concept.minutes = minutes
    return minutes


def refresh_custom_estimates(db: Session) -> None:
    """启动时修正历史自定义课的时长：旧算法按原始页数×3，可能得到几小时。"""
    for course in db.query(Course).filter(Course.pack_id == "custom").all():
        concepts = {
            concept.id: concept
            for concept in db.query(Concept).filter_by(course_id=course.id).all()
        }
        for stage in db.query(Stage).filter_by(course_id=course.id).all():
            refresh_stage_estimate(db, stage, concepts.get(stage.concept_id))
    db.commit()


def card_to_dict(db: Session, card: Card) -> dict:
    payload = dict(card.payload or {})
    if card.type == "question":
        q = (
            db.query(Question)
            .filter_by(course_id=card.course_id, code=payload.get("question_code"))
            .first()
        )
        if q:
            # 发到学生端只保留选项 id 与文本；对错/错因/补救必须等交卷后由服务端返回。
            safe_options = [
                {"id": option.get("id"), "text": option.get("text", "")}
                for option in (q.options or [])
                if isinstance(option, dict)
            ]
            payload.update(
                {
                    "question_id": q.id,
                    "stem": q.stem,
                    "options": safe_options,
                    "dimension": q.dimension,
                    "concept_code": q.concept_code,
                    "citations": q.citations or [],
                }
            )
    return {
        "id": card.id,
        "stage_id": card.stage_id,
        "order_index": card.order_index,
        "type": card.type,
        "payload": payload,
    }
