"""范围与预算规划：纯函数，便于参数化测试。"""

import graphlib
import math

from .policy import get_policy


def _topo(concepts: list[dict], edges: list[tuple[str, str]]) -> list[dict]:
    by_code = {c["code"]: c for c in concepts}
    sorter = graphlib.TopologicalSorter()
    for c in concepts:
        sorter.add(c["code"])
    for src, dst in edges:
        if src in by_code and dst in by_code:
            sorter.add(dst, src)
    order = list(sorter.static_order())
    return [by_code[code] for code in order if code in by_code]


def build_plan(db, course, concepts: list[dict], edges: list[tuple[str, str]]) -> dict:
    policy = get_policy(db, course.mode)
    budget = course.deadline_days * course.daily_minutes
    usable = int(budget * 0.75)

    ordered = _topo(concepts, edges)
    prereq_of: dict[str, set[str]] = {c["code"]: set() for c in concepts}
    for src, dst in edges:
        prereq_of.setdefault(dst, set()).add(src)

    if policy["coverage"] == "high_freq":
        wanted = [c["code"] for c in ordered if c["weight"] >= policy["weight_floor"]]
        wanted = wanted or [c["code"] for c in ordered[:2]]
    else:
        wanted = [c["code"] for c in ordered]

    selected: list[str] = []
    queue = list(wanted)
    while queue:
        code = queue.pop()
        if code in selected:
            continue
        selected.append(code)
        queue.extend(prereq_of.get(code, set()))

    selected_set = set(selected)
    # 不同模式题量不同，练习时长跟着变：速成 0.8 倍，稳扎 1.0，厚积 1.2
    practice_factor = {"fast": 0.8, "steady": 1.0, "deep": 1.2}.get(course.mode, 1.0)
    base_minutes = sum(c["minutes"] for c in concepts if c["code"] in selected_set)
    planned = int(round(base_minutes * practice_factor))
    gaps = [c["code"] for c in ordered if c["code"] not in selected_set]
    # 预计天数按用户自己给的每日时长算，而不是按模式的建议负载算
    est_days = max(1, math.ceil(planned / max(1, course.daily_minutes)))

    reasons = [
        f"模式 {policy['name']}：覆盖策略 {policy['coverage']}",
        f"预算 {budget} 分钟，其中 {usable} 分钟用于新内容（预留 25% 复习与补救）",
        f"按先修闭包选中 {len(selected)}/{len(concepts)} 个知识点",
    ]
    if gaps:
        reasons.append("缺口：" + "、".join(gaps) + "（时间或考频不足，已显式标出）")
    if planned > usable:
        reasons.append("警告：计划时长超预算，需延长周期或降级模式")

    if planned <= usable:
        budget_note = (
            f"内容至少需要 {est_days} 天，"
            f"你给了 {course.deadline_days} 天预算，余量用于复习与补救"
        )
    else:
        budget_note = (
            f"内容至少需要 {est_days} 天，"
            f"超出 {course.deadline_days} 天预算，建议延长周期或改用速成模式"
        )

    return {
        "course_id": course.id,
        "mode": course.mode,
        "budget_minutes": budget,
        "usable_minutes": usable,
        "planned_minutes": planned,
        "est_days": est_days,
        "daily_load": policy["daily_load"],
        "budget_note": budget_note,
        "concepts": [
            {
                "code": c["code"],
                "name": c["name"],
                "weight": c["weight"],
                "minutes": c["minutes"],
                "selected": c["code"] in selected_set,
                "prereq": sorted(prereq_of.get(c["code"], set())),
            }
            for c in ordered
        ],
        "gaps": gaps,
        "reasons": reasons,
    }
