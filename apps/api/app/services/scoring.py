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


def _first_evidence_per_question(rows: list[LedgerEntry]) -> list[LedgerEntry]:
    """同一题版本只认第一条有效独立证据；重复提交不重复计分。"""
    ordered = sorted(rows, key=lambda row: row.id)
    seen: set[int] = set()
    picked: list[LedgerEntry] = []
    for row in ordered:
        if row.question_id in seen:
            continue
        seen.add(row.question_id)
        picked.append(row)
    return picked


def mastery_for(db, course_id: int, dims: list[str]) -> dict:
    out: dict[str, dict] = {}
    for dim in dims:
        rows = (
            db.query(LedgerEntry)
            .filter(LedgerEntry.course_id == course_id, LedgerEntry.dimension == dim)
            .order_by(LedgerEntry.id)
            .all()
        )
        picked = _first_evidence_per_question(rows)[-3:]
        evidence = []
        for row in picked:
            question = db.get(Question, row.question_id)
            evidence.append(
                {
                    "question_id": row.question_id,
                    "stem": question.stem if question else "",
                    "score": row.score,
                    "created_at": row.created_at.isoformat(),
                    "attempt_id": row.attempt_id,
                }
            )
        out[dim] = {
            "score": round(sum(r.score for r in picked) / len(picked), 1) if picked else None,
            "samples": len(picked),
            "tested": bool(picked),
            "provisional": len(picked) == 1,
            "evidence": evidence,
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
    picked = _first_evidence_per_question(rows)
    if not picked:
        return None
    return round(sum(r.score for r in picked) / len(picked), 1)


def concept_evidence_count(db, course_id: int, concept_code: str) -> int:
    rows = (
        db.query(LedgerEntry)
        .filter(
            LedgerEntry.course_id == course_id,
            LedgerEntry.concept_code == concept_code,
        )
        .all()
    )
    return len({row.question_id for row in rows})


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
