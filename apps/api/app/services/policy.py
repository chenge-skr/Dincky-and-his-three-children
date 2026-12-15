"""三模式策略。参数进库，逻辑只读配置。"""

POLICIES = {
    "fast": {
        "name": "速成",
        "coverage": "high_freq",
        "weight_floor": 0.3,
        "questions_per_concept": 1,
        "max_remedy_rounds": 1,
        "reviews": 1,
        "pass_rule": "1 道独立题",
        "daily_load": 25,
        "review_gap_days": 3,
    },
    "steady": {
        "name": "稳扎稳打",
        "coverage": "all_required",
        "weight_floor": 0.0,
        "questions_per_concept": 2,
        "max_remedy_rounds": 2,
        "reviews": 3,
        "pass_rule": "2 道不同题",
        "daily_load": 40,
        "review_gap_days": 3,
    },
    "deep": {
        "name": "厚积薄发",
        "coverage": "all_plus",
        "weight_floor": 0.0,
        "questions_per_concept": 3,
        "max_remedy_rounds": 2,
        "reviews": 5,
        "pass_rule": "2 道 + 1 道迁移题",
        "daily_load": 60,
        "review_gap_days": 2,
    },
}


def ensure_policies(db) -> None:
    from ..models.entities import Policy

    existing = {p.mode for p in db.query(Policy).all()}
    for mode, cfg in POLICIES.items():
        if mode not in existing:
            db.add(Policy(mode=mode, name=cfg["name"], config=cfg))
    db.commit()


def get_policy(db, mode: str) -> dict:
    from ..models.entities import Policy

    row = db.get(Policy, mode)
    return dict(row.config) if row else dict(POLICIES["steady"])

