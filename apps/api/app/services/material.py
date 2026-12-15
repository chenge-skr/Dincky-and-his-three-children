"""从用户资料生成知识结构（无模型时的降级版：标题即概念）。"""

from sqlalchemy.orm import Session

from ..models.entities import Card, Concept, ConceptEdge, Stage


def _ngrams(name: str, n: int = 2) -> set[str]:
    return {name[i : i + n] for i in range(max(0, len(name) - n + 1))}


def derive_concepts(blocks: list[dict]) -> list[dict]:
    """每页取标题当概念；同标题合并；页数上限 12。"""
    slides = sorted({b["page"] for b in blocks if b.get("page") is not None})
    concepts: list[dict] = []
    known: dict[str, dict] = {}
    for slide in slides:
        page_blocks = [b for b in blocks if b.get("page") == slide]
        title_block = next((b for b in page_blocks if b.get("role") == "title"), None)
        name = ""
        if title_block:
            name = title_block["text"].splitlines()[0].strip()
        if not name:
            first = page_blocks[0]["text"].splitlines()[0].strip() if page_blocks else ""
            name = first if 0 < len(first) <= 22 else f"第 {slide} 节"
        name = name[:30]
        if name in known:
            known[name]["slides"].append(slide)
            continue
        if len(concepts) >= 12:
            known[name] = concepts[-1]
            concepts[-1]["slides"].append(slide)
            continue
        item = {"code": f"m{len(concepts) + 1}", "name": name, "slides": [slide]}
        concepts.append(item)
        known[name] = item
    if not concepts and blocks:
        concepts = [{"code": "m1", "name": "课程资料", "slides": slides}]
    assigned = {s for c in concepts for s in c["slides"]}
    for slide in slides:
        if slide in assigned:
            continue
        prior = [c for c in concepts if min(c["slides"]) < slide]
        target = prior[-1] if prior else concepts[0]
        target["slides"].append(slide)
        assigned.add(slide)
    for c in concepts:
        c["slides"] = sorted(set(c["slides"]))
    return concepts


def create_structure(db: Session, course, blocks: list[dict], concepts: list[dict]) -> int:
    """写概念、线性先修、关卡与卡片（goal / lecture / summary）。返回关卡数。"""
    total = max(1, len(concepts))
    name_to_code = {c["name"]: c["code"] for c in concepts}
    for i, c in enumerate(concepts):
        aliases = c.get("aliases") or []
        keywords = [c["name"], *aliases, *sorted(_ngrams(c["name"]))]
        db.add(
            Concept(
                course_id=course.id,
                code=c["code"],
                name=c["name"],
                weight=round(1 / total, 3),
                minutes=max(8, len(c["slides"]) * 3),
                keywords=keywords,
            )
        )
        prereq_names = c.get("prereq_names") or []
        edges = [
            name_to_code[p]
            for p in prereq_names
            if name_to_code.get(p) and name_to_code[p] != c["code"]
        ]
        if not edges and i > 0:
            edges = [concepts[i - 1]["code"]]
        for src in edges:
            db.add(ConceptEdge(course_id=course.id, src=src, dst=c["code"]))
    db.flush()

    order = 0
    for index, c in enumerate(concepts):
        concept = db.query(Concept).filter_by(course_id=course.id, code=c["code"]).one()
        stage = Stage(
            course_id=course.id,
            concept_id=concept.id,
            order_index=index,
            est_minutes=concept.minutes,
        )
        db.add(stage)
        db.flush()

        texts: list[str] = []
        for b in blocks:
            if b.get("page") in c["slides"] and b["text"] not in texts:
                texts.append(b["text"])
        lecture = "\n".join(texts)[:700] or "（这一节的内容见原资料）"

        cards = [
            ("goal", f"学完这一节，能说清「{c['name']}」的要点。"),
            ("lecture", lecture),
            ("summary", f"本关小结：{c['name']}。建议回到原文对应页再核对一遍。"),
        ]
        for card_type, text in cards:
            db.add(
                Card(
                    course_id=course.id,
                    stage_id=stage.id,
                    order_index=order,
                    type=card_type,
                    payload={"text": text, "concept": c["code"]},
                )
            )
            order += 1
        order += 1
    return len(concepts)
