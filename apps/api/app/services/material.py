"""从用户资料生成知识结构（无模型时的降级版：标题即概念）。"""
import graphlib
import re

from sqlalchemy.orm import Session

from ..models.entities import Card, Concept, ConceptEdge, Stage


def _ngrams(name: str, n: int = 2) -> set[str]:
    return {name[i : i + n] for i in range(max(0, len(name) - n + 1))}


def concept_keywords(name: str, aliases: list[str] | None = None) -> list[str]:
    """标题/别名 + 二元词，供无模型时的证据匹配。"""
    return [name, *(aliases or []), *sorted(_ngrams(name))]


def normalize_title(raw: str) -> str:
    """去掉标题编号与“续/上/下/Part N”等后缀，便于跨页合并。"""
    text = re.sub(r"\s+", " ", raw or "").strip()
    text = re.sub(
        r"^(?:第\s*[一二三四五六七八九十百0-9]+\s*[章节讲部分]|chapter\s*\d+|lecture\s*\d+|part\s*\d+|"
        r"[一二三四五六七八九十]+\s*[、.．)]\s*|[（(][一二三四五六七八九十0-9]+[）)]\s*|"
        r"\d+(?:\.\d+)+\s*|\d+\s*[、.．)]\s*)\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\s*(?:[（(](?:续|上|下|中|[一二三四五六七八九十0-9]+|\d+/\d+)[）)]|"
        r"[-—]\s*part\s*\d+|\bpart\s*\d+)\s*$",
        "",
        text,
        flags=re.I,
    )
    return text.strip()[:40]


def derive_concepts(blocks: list[dict]) -> list[dict]:
    """每页取标题当概念；同标题/续页合并；页数上限 12。"""
    slides = sorted({b["page"] for b in blocks if b.get("page") is not None})
    concepts: list[dict] = []
    known: dict[str, dict] = {}
    for slide in slides:
        page_blocks = [b for b in blocks if b.get("page") == slide]
        title_blocks = [
            b
            for b in page_blocks
            if b.get("role") == "title" and (b.get("text") or "").strip()
        ]
        name = ""
        if title_blocks:
            titles: list[str] = []
            for block in title_blocks:
                first_line = block["text"].splitlines()[0].strip()
                if first_line and first_line not in titles:
                    titles.append(first_line)
            name = " ".join(titles)
        if not name:
            first = page_blocks[0]["text"].splitlines()[0].strip() if page_blocks else ""
            name = first if 0 < len(first) <= 30 else f"第 {slide} 节"
        name = normalize_title(name) or f"第 {slide} 节"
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


def _order_concepts(
    concepts: list[dict], name_to_code: dict[str, str]
) -> tuple[list[dict], dict[str, list[str]]]:
    """按先修图拓扑排序；先修不在本批或成环时保守回退到文档内顺序。"""
    by_code = {c["code"]: c for c in concepts}
    edges_by_code: dict[str, list[str]] = {c["code"]: [] for c in concepts}
    edge_pairs: list[tuple[str, str]] = []

    def reaches(start: str, target: str) -> bool:
        stack = [start]
        seen: set[str] = set()
        while stack:
            node = stack.pop()
            if node == target:
                return True
            if node in seen:
                continue
            seen.add(node)
            for nxt in edges_by_code.get(node, []):
                stack.append(nxt)
        return False

    def add_edge(src: str, dst: str) -> bool:
        if src == dst or src not in by_code or dst not in by_code:
            return False
        if src in edges_by_code[dst] or reaches(src, dst):
            return False
        edges_by_code[dst].append(src)
        edge_pairs.append((src, dst))
        return True

    for index, c in enumerate(concepts):
        prereq_names = c.get("prereq_names") or []
        explicit = [
            name_to_code[name]
            for name in prereq_names
            if name_to_code.get(name) and name_to_code[name] != c["code"]
        ]
        for src in explicit:
            add_edge(src, c["code"])
        # 离线资料没有语义先修时，只把同批文档内的上一节作为保守顺序；
        # 如果会和显式先修成环，就不加这条兜底边。
        if not explicit and index > 0:
            add_edge(concepts[index - 1]["code"], c["code"])
    try:
        sorter = graphlib.TopologicalSorter()
        for concept in concepts:
            sorter.add(concept["code"])
        for src, dst in edge_pairs:
            sorter.add(dst, src)
        order = list(sorter.static_order())
    except graphlib.CycleError:
        order = [c["code"] for c in concepts]
    ordered = [by_code[code] for code in order if code in by_code]
    for concept in concepts:
        if concept not in ordered:
            ordered.append(concept)
    return ordered, edges_by_code


def create_structure(
    db: Session,
    course,
    blocks: list[dict],
    concepts: list[dict],
    *,
    existing_name_to_code: dict[str, str] | None = None,
    stage_order_start: int = 0,
    card_order_start: int = 0,
) -> int:
    """写概念、先修、关卡与卡片；关卡顺序由先修图拓扑排序决定。"""
    total = max(1, len(concepts))
    name_to_code = dict(existing_name_to_code or {})
    name_to_code.update({c["name"]: c["code"] for c in concepts})
    ordered, edges_by_code = _order_concepts(concepts, name_to_code)
    for c in concepts:
        aliases = c.get("aliases") or []
        keywords = concept_keywords(c["name"], aliases)
        db.add(
            Concept(
                course_id=course.id,
                code=c["code"],
                name=c["name"],
                weight=round(1 / total, 3),
                minutes=8,
                keywords=keywords,
            )
        )
        for src in edges_by_code.get(c["code"], []):
            db.add(ConceptEdge(course_id=course.id, src=src, dst=c["code"]))
    db.flush()

    order = card_order_start
    for stage_index, c in enumerate(ordered):
        concept = db.query(Concept).filter_by(course_id=course.id, code=c["code"]).one()
        stage = Stage(
            course_id=course.id,
            concept_id=concept.id,
            order_index=stage_order_start + stage_index,
            est_minutes=concept.minutes,
        )
        db.add(stage)
        db.flush()

        texts: list[str] = []
        for block in blocks:
            if block.get("page") in c["slides"] and block["text"] not in texts:
                texts.append(block["text"])
        from .generation import strip_admin_lines

        cleaned = "\n".join(strip_admin_lines(text) for text in texts).strip()
        lecture = cleaned[:700] or "（这一节的内容见原资料）"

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
                    payload={
                        "text": text,
                        "concept": c["code"],
                        "authored_by": "rules",
                    },
                )
            )
            order += 1
        order += 1
    return len(concepts)
