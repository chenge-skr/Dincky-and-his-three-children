"""创新点 3：自校准题库。

- Elo 更新：学生能力 θ 与题目难度 b 同时更新；
- 信息量选题：I = a²·P·(1−P)，P 接近 0.5 的题信息量最大；
- 回炉：难度偏离先验 ≥ 20 分的题标 needs_rework。
"""

from sqlalchemy.orm import Session

from ..models.entities import Ability, ConceptEdge, ItemParam, Question

SCALE = 400.0
K = 12.0
REWORK_THRESHOLD = 20.0


def prior_b(difficulty_prior: float) -> float:
    return 20.0 + (max(1.0, float(difficulty_prior)) - 1.0) * 20.0


def expected(theta: float, b: float) -> float:
    return 1.0 / (1.0 + 10 ** ((b - theta) / SCALE))


def information(a: float, theta: float, b: float) -> float:
    p = expected(theta, b)
    return a * a * p * (1.0 - p)


def ensure_ability(db: Session, course_id: int) -> Ability:
    row = db.get(Ability, course_id)
    if not row:
        row = Ability(course_id=course_id, theta=50.0)
        db.add(row)
        db.flush()
    return row


def ensure_item(db: Session, course_id: int, question: Question) -> ItemParam:
    row = (
        db.query(ItemParam)
        .filter_by(course_id=course_id, question_id=question.id)
        .first()
    )
    if not row:
        p = prior_b(question.difficulty_prior)
        row = ItemParam(
            course_id=course_id,
            question_id=question.id,
            a=1.0,
            b=p,
            prior_b=p,
        )
        db.add(row)
        db.flush()
    return row


def update(db: Session, course_id: int, question: Question, correct: bool) -> dict:
    ability = ensure_ability(db, course_id)
    item = ensure_item(db, course_id, question)
    theta_before = ability.theta
    b_before = item.b
    p = expected(ability.theta, item.b)
    s = 1.0 if correct else 0.0
    delta = K * (s - p)
    ability.theta = round(ability.theta + delta, 2)
    item.b = round(item.b - delta, 2)
    item.attempts += 1
    if correct:
        item.correct_count += 1
    item.needs_rework = item.needs_rework or abs(item.b - item.prior_b) >= REWORK_THRESHOLD
    db.flush()
    return {
        "theta_before": round(theta_before, 2),
        "theta_after": ability.theta,
        "difficulty_before": round(b_before, 2),
        "difficulty_after": item.b,
        "expected": round(p, 3),
        "needs_rework": item.needs_rework,
    }


def pick_question(
    db: Session,
    course_id: int,
    concept_code: str,
    exclude_id: int,
    theta: float,
    *,
    cause: str | None = None,
) -> Question | None:
    """在同学科的替补题里选信息量最大的一道；优先覆盖同一错因。"""
    candidates = (
        db.query(Question)
        .filter(
            Question.course_id == course_id,
            Question.concept_code == concept_code,
            Question.id != exclude_id,
        )
        .all()
    )
    if not candidates:
        return None
    items = {
        i.question_id: i
        for i in db.query(ItemParam).filter_by(course_id=course_id).all()
    }

    def score(q: Question) -> float:
        item = items.get(q.id)
        if not item:
            value = information(1.0, theta, prior_b(q.difficulty_prior))
        else:
            value = information(item.a, theta, item.b)
        if cause and any(
            isinstance(option, dict) and option.get("error_cause") == cause
            for option in (q.options or [])
        ):
            value += 0.12
        return value

    return max(candidates, key=score)


def recommend_next_stage(db: Session, course, current_stage) -> dict | None:
    """在当前能力下，给未完成关卡按信息量排序，返回最值得先学的一关。"""
    from ..models.entities import Stage
    from . import knowledge_tracing

    states = knowledge_tracing.course_states(db, course.id)
    theta = ensure_ability(db, course.id).theta
    stages = db.query(Stage).filter_by(course_id=course.id).all()
    items = {
        i.question_id: i
        for i in db.query(ItemParam).filter_by(course_id=course.id).all()
    }
    edges = db.query(ConceptEdge).filter_by(course_id=course.id).all()
    prereq: dict[str, set[str]] = {}
    for e in edges:
        prereq.setdefault(e.dst, set()).add(e.src)
    concepts = {}
    from ..models.entities import Concept

    for c in db.query(Concept).filter_by(course_id=course.id).all():
        concepts[c.id] = c

    best = None
    for stage in stages:
        concept = concepts.get(stage.concept_id)
        if not concept:
            continue
        if knowledge_tracing.mastered(states.get(concept.code) or {}):
            continue
        if any(
            not knowledge_tracing.prerequisite_ready(states.get(code) or {})
            for code in prereq.get(concept.code, set())
        ):
            continue
        qs = (
            db.query(Question)
            .filter_by(course_id=course.id, concept_code=concept.code)
            .all()
        )
        infos = []
        for q in qs:
            item = items.get(q.id)
            if item:
                infos.append(information(item.a, theta, item.b))
            else:
                infos.append(information(1.0, theta, prior_b(q.difficulty_prior)))
        avg = sum(infos) / len(infos) if infos else 0.0
        if best is None or avg > best["info"]:
            best = {
                "stage_id": stage.id,
                "concept_code": concept.code,
                "concept_name": concept.name,
                "info": round(avg, 3),
            }
    if best:
        best["reason"] = (
            f"当前能力 θ={theta}，这一关的题目信息量最大（{best['info']}），最值得先学"
        )
    return best
