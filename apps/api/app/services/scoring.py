"""判分与证据账本。规则判分，确定性、可复现。"""

from sqlalchemy import func

from ..models.entities import Attempt, LedgerEntry, Question


def judge(question: Question, selected: str) -> tuple[bool, str | None]:
    for opt in question.options:
        if opt["id"] == selected:
            return bool(opt.get("correct")), opt.get("error_cause")
    return False, "invalid_option"


def record_attempt(
    db,
    course_id: int,
    question: Question,
    selected: str,
    help_level: int,
) -> tuple[Attempt, bool, str | None]:
    correct, cause = judge(question, selected)
    independent = help_level == 0
    attempt = Attempt(
        course_id=course_id,
        question_id=question.id,
        selected=selected,
        correct=correct,
        error_cause=cause,
        help_level=help_level,
        independent=independent,
    )
    db.add(attempt)
    db.flush()
    if independent:
        db.add(
            LedgerEntry(
                course_id=course_id,
                concept_code=question.concept_code,
                question_id=question.id,
                attempt_id=attempt.id,
                dimension=question.dimension,
                score=100.0 if correct else 0.0,
                independent=True,
            )
        )
    return attempt, correct, cause


def mastery_for(db, course_id: int, dims: list[str]) -> dict:
    out: dict[str, dict] = {}
    for dim in dims:
        rows = (
            db.query(LedgerEntry)
            .filter(LedgerEntry.course_id == course_id, LedgerEntry.dimension == dim)
            .order_by(LedgerEntry.id.desc())
            .all()
        )
        seen: set[int] = set()
        picked: list[float] = []
        for r in rows:
            if r.question_id in seen:
                continue
            seen.add(r.question_id)
            picked.append(r.score)
            if len(picked) == 3:
                break
        out[dim] = {
            "score": round(sum(picked) / len(picked), 1) if picked else None,
            "samples": len(picked),
            "tested": bool(picked),
        }
    return out


def evidence_count(db, course_id: int) -> int:
    return int(
        db.query(func.count(LedgerEntry.id)).filter(LedgerEntry.course_id == course_id).scalar() or 0
    )


def concept_accuracy(db, course_id: int, concept_code: str) -> float | None:
    """该知识点的独立作答正确率，0–100；没有证据返回 None（不画 0）。"""
    rows = (
        db.query(LedgerEntry)
        .filter(
            LedgerEntry.course_id == course_id,
            LedgerEntry.concept_code == concept_code,
        )
        .all()
    )
    if not rows:
        return None
    return round(sum(r.score for r in rows) / len(rows), 1)


def concept_evidence_count(db, course_id: int, concept_code: str) -> int:
    return int(
        db.query(func.count(LedgerEntry.id))
        .filter(
            LedgerEntry.course_id == course_id,
            LedgerEntry.concept_code == concept_code,
        )
        .scalar()
        or 0
    )


def consecutive_wrong(db, course_id: int, concept_code: str, limit: int = 10) -> int:
    """该知识点最近连续答错的次数（遇到一次答对就清零）。"""
    rows = (
        db.query(Attempt)
        .join(Question, Attempt.question_id == Question.id)
        .filter(Attempt.course_id == course_id, Question.concept_code == concept_code)
        .order_by(Attempt.id.desc())
        .limit(limit)
        .all()
    )
    count = 0
    for row in rows:
        if row.correct:
            break
        count += 1
    return count
