# -*- coding: utf-8 -*-
"""接口联调脚本：把 8 条验收里能自动化的部分跑一遍，输出给人看的报告。

用法：先起服务（uvicorn app.main:app --port 8000），再运行
    py scripts/smoke.py
报告写到 data/smoke_report.txt（UTF-8），终端也会打印。
"""

import sys
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"
OUT = Path(__file__).resolve().parents[3] / "data" / "smoke_report.txt"
lines: list[str] = []


def say(text: str = "") -> None:
    lines.append(text)


def main() -> int:
    c = httpx.Client(base_url=BASE, timeout=20)

    say("=" * 72)
    say("1. 健康检查")
    say("=" * 72)
    r = c.get("/health").json()
    say(f"输入：GET /health")
    say(f"输出：{r}")

    say()
    say("=" * 72)
    say("2. 建课：同样 7 天 30 分钟，三种模式产出不同计划")
    say("=" * 72)
    plans = {}
    for mode in ("fast", "steady", "deep"):
        course = c.post(
            "/courses",
            json={"mode": mode, "deadline_days": 7, "daily_minutes": 30},
        ).json()
        plan = c.get(f"/courses/{course['id']}/plan").json()
        plans[mode] = (course, plan)
        picked = [x["name"] for x in plan["concepts"] if x["selected"]]
        gaps = [x["name"] for x in plan["concepts"] if not x["selected"]]
        say(f"[{mode}] 课程 id={course['id']}")
        say(f"  预算 {plan['budget_minutes']} 分钟 / 可用 {plan['usable_minutes']} 分钟 / 内容 {plan['planned_minutes']} 分钟")
        say(f"  选中知识点：{'、'.join(picked)}")
        say(f"  缺口：{'、'.join(gaps) if gaps else '无'}")
        say(f"  一句人话：{plan['budget_note']}")

    course, plan = plans["steady"]
    cid = course["id"]

    say()
    say("=" * 72)
    say("3. 关卡列表：每关状态与进度")
    say("=" * 72)
    stages = c.get(f"/courses/{cid}/stages").json()
    say("输入：GET /courses/%d/stages" % cid)
    for s in stages["stages"]:
        acc = "未测" if s["accuracy"] is None else f"{s['accuracy']} 分"
        say(
            f"  第 {s['order'] + 1} 关 {s['concept_name']}：{s['status']}，"
            f"卡片 {s['done_cards']}/{s['total_cards']}，正确率 {acc}"
        )

    say()
    say("=" * 72)
    say("4. 走到第一道题，先要三级帮助")
    say("=" * 72)
    cur = None
    for _ in range(15):
        cur = c.get(f"/courses/{cid}/current").json()
        if cur["card"]["type"] == "question":
            break
        c.post(f"/courses/{cid}/events", json={"type": "skip"})
    payload = cur["card"]["payload"]
    qid = payload["question_id"]
    say(f"输入：GET /courses/{cid}/current")
    say(f"输出：当前卡片类型 {cur['card']['type']}，题目「{payload['stem']}」")
    for level in (1, 2, 3):
        h = c.post(
            f"/courses/{cid}/events",
            json={"type": "help", "question_id": qid, "help_level": level},
        ).json()["help"]
        say(f"  输入 help_level={level} → 输出「{h['title']}」：{h['content'].splitlines()[0]}")

    say()
    say("=" * 72)
    say("5. 用过帮助再答对：记辅助完成，不进雷达")
    say("=" * 72)
    right = next(o["id"] for o in payload["options"] if o.get("correct"))
    r = c.post(
        f"/courses/{cid}/events",
        json={"type": "answer", "question_id": qid, "selected": right, "help_level": 0},
    ).json()
    say(f"输入：selected={right}（正确答案），help_level=0")
    say(f"输出：correct={r['correct']}，independent={r['independent']}（服务端读取了之前的帮助记录）")
    m = c.get(f"/courses/{cid}/mastery").json()["dimensions"]
    say(f"雷达：{ {k: v['score'] for k, v in m.items()} }（全为 null = 未测）")

    say()
    say("=" * 72)
    say("6. 新开一门课，故意答错：看错因、补救、复测、雷达")
    say("=" * 72)
    cid2 = c.post(
        "/courses", json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30}
    ).json()["id"]
    cur2 = None
    for _ in range(15):
        cur2 = c.get(f"/courses/{cid2}/current").json()
        if cur2["card"]["type"] == "question":
            break
        c.post(f"/courses/{cid2}/events", json={"type": "skip"})
    p2 = cur2["card"]["payload"]
    wrong = next(o["id"] for o in p2["options"] if not o.get("correct"))
    r = c.post(
        f"/courses/{cid2}/events",
        json={"type": "answer", "question_id": p2["question_id"], "selected": wrong, "help_level": 0},
    ).json()
    say(f"输入：selected={wrong}（错误选项）")
    say(f"输出：correct={r['correct']}，错因={r['error_cause']}")
    say(f"  补救卡：{r['remedy']['title']} —— {r['remedy']['text']}")
    say(f"  自动插入 {len(r['inserted'])} 张卡，下一张是「{r['next_card']['type']}」")
    m2 = c.get(f"/courses/{cid2}/mastery").json()["dimensions"]
    tested = {k: v for k, v in m2.items() if v["tested"]}
    say(f"  雷达：已测维度 {list(tested)}，得分 {[v['score'] for v in tested.values()]}")

    say()
    say("=" * 72)
    say("7. 覆盖矩阵与小节")
    say("=" * 72)
    cov = c.get(f"/courses/{cid2}/coverage").json()
    say(f"输入：GET /courses/{cid2}/coverage")
    for row in cov["rows"]:
        say(f"  {row['name']}：{row['status']}，材料 {row['materials'] or '无'}")
    stage_id = stages["stages"][0]["stage_id"]
    summary = c.get(f"/courses/{cid}/stages/{stage_id}/summary").json()
    acc = "未测" if summary["accuracy"] is None else summary["accuracy"]
    say(f"输入：GET /courses/{cid}/stages/{stage_id}/summary")
    say(f"输出：{summary['concept_name']}，正确率 {acc}，证据数 {summary['evidence_count']}")

    say()
    say("=" * 72)
    say("8. 视频暂停提问：画面 + 字幕 + 当前关")
    say("=" * 72)
    videos = c.get(f"/courses/{cid}/videos").json()["videos"]
    if videos:
        rid = videos[0]["resource_id"]
        say(f"输入：GET /courses/{cid}/videos")
        say(f"输出：{videos[0]['title']}，时长 {videos[0]['duration_ms']} ms，字幕 {videos[0]['cue_count']} 条")
        ask = c.post(
            f"/courses/{cid}/videos/ask",
            json={"resource_id": rid, "t_ms": 101000, "question": "为什么这两项要加？"},
        ).json()
        say("输入：POST /videos/ask  t_ms=101000（01:41）  question=为什么这两项要加？")
        say(f"输出：declined={ask['declined']}  mode={ask['mode']}")
        say(f"  回答：{ask['answer']}")
        say(f"  引用：{[(x['kind'], x['t_start']) for x in ask['citations']]}")
        far = c.post(
            f"/courses/{cid}/videos/ask",
            json={"resource_id": rid, "t_ms": 999000, "question": "这里讲了什么？"},
        ).json()
        say(f"输入：t_ms=999000（视频没有覆盖）→ 输出：declined={far['declined']}，{far['answer'][:30]}…")

    say()
    say("=" * 72)
    say("9. 上传自己的考纲 PDF：解析 + 匹配知识点 + 更新覆盖")
    say("=" * 72)
    sample = Path(__file__).resolve().parents[3] / "fixtures" / "uploads" / "sample-syllabus.pdf"
    if sample.exists():
        with open(sample, "rb") as fh:
            up = c.post(
                f"/courses/{cid}/resources/upload",
                files={"file": ("sample-syllabus.pdf", fh, "application/pdf")},
            ).json()
        say("输入：POST /courses/%d/resources/upload  file=sample-syllabus.pdf" % cid)
        say(f"输出：解析 {up['evidences']} 段，匹配 {up['matched']}，未匹配 {up['unmatched']} 段")
        cov2 = c.get(f"/courses/{cid}/coverage").json()
        say(f"  覆盖矩阵第一条：{cov2['rows'][0]['name']} → {cov2['rows'][0]['materials'][:2]}")
    else:
        say("（未找到示例 PDF，跳过）")

    say()
    say("=" * 72)
    say("10. 规则裁判辩论（创新点 1）")
    say("=" * 72)
    d = c.post(f"/courses/{cid}/debates", json={}).json()
    say(f"输入：POST /courses/{cid}/debates")
    say(
        f"输出：decision={d['verdict']['decision']} rule_score={d['verdict']['rule_score']} "
        f"swap_consistent={d['verdict']['swap_consistent']}"
    )
    for defect in d["verdict"]["defects"]:
        say(f"  缺陷：{defect['type']} side={defect.get('side')} quote={defect.get('quote') or ''}")

    say()
    say("=" * 72)
    say("11. 可验证推导批改（创新点 2）")
    say("=" * 72)
    questions = c.get(f"/courses/{cid}/questions").json()["questions"]
    dq = next(q for q in questions if q["has_derivation"] and "0.40" in q["stem"])
    deriv = c.post(
        f"/courses/{cid}/derivations",
        json={
            "question_id": dq["id"],
            "steps": ["P(A∩B)=P(B|A)", "P(A∩B)=0.40*0.30", "P(A∩B)=0.12"],
        },
    ).json()
    say(f"输入：POST /courses/{cid}/derivations（第 1 步故意写错）")
    say(f"输出：verdict={deriv['verdict']} first_bad={deriv['first_bad_index']}")
    cf = deriv["counterfactual"]
    say(f"  反事实修复：把第 1 步换成「{cf['fixed_step']}」→ 后续全部成立：{cf['still_ok']}")

    say()
    say("=" * 72)
    say("12. 自校准题库（创新点 3）")
    say("=" * 72)
    cal = c.get(f"/courses/{cid}/calibration").json()
    say("输入：GET /courses/%d/calibration" % cid)
    rec = cal.get("recommendation") or {}
    say(
        f"输出：θ={cal['theta']}，待回炉 {cal['rework_count']} 题；"
        f"下一关建议={rec.get('concept_name')}（信息量 {rec.get('info')}）"
    )
    cur = None
    for _ in range(20):
        cur = c.get(f"/courses/{cid}/current").json()
        if cur["finished"] or cur["card"]["type"] == "question":
            break
        c.post(f"/courses/{cid}/events", json={"type": "skip"})
    if cur and cur["card"]["type"] == "question":
        payload = cur["card"]["payload"]
        right = next(o["id"] for o in payload["options"] if o.get("correct"))
        res = c.post(
            f"/courses/{cid}/events",
            json={"type": "answer", "question_id": payload["question_id"], "selected": right},
        ).json()
        ability = res.get("ability") or {}
        say(
            f"  答对一题后：θ {ability.get('theta_before')} → {ability.get('theta_after')}；"
            f"题目难度 b {ability.get('difficulty_before')} → {ability.get('difficulty_after')}"
        )

    say()
    say("=" * 72)
    say("13. 区域级引用（创新点 4）")
    say("=" * 72)
    evs = c.get(f"/courses/{cid}/evidences").json()["evidences"]
    ev = next(e for e in evs if e["page"] == 2)
    say(f"输入：GET /courses/{cid}/evidences")
    say(f"输出：第 {ev['page']} 页，bbox={ev['bbox']}，页面图 {ev['image_url']}")

    say()
    say("=" * 72)
    say("14. 拒答优先的课内问答（创新点 5）")
    say("=" * 72)
    qa1 = c.post(f"/courses/{cid}/messages", json={"question": "条件概率的定义是什么？"}).json()
    say("输入：问「条件概率的定义是什么？」")
    say(f"输出：declined={qa1['declined']}，引用 {[(x['kind'], x['page']) for x in qa1['citations']]}")
    say("  回答：" + qa1["answer"][:60] + "…")
    qa2 = c.post(f"/courses/{cid}/messages", json={"question": "独立性怎么判断？"}).json()
    say("输入：问「独立性怎么判断？」（材料里没有）")
    say(f"输出：declined={qa2['declined']}，concept={qa2['concept_code']}")
    cov3 = c.get(f"/courses/{cid}/coverage").json()
    indep = next(r for r in cov3["rows"] if r["code"] == "independence")
    say(f"  覆盖矩阵：独立性 gap_signals={indep['gap_signals']}")

    say()
    say("=" * 72)
    say("15. 第二门课、只读分享、接力（Stage G）")
    say("=" * 72)
    packs = c.get("/packs").json()["packs"]
    say(f"输入：GET /packs → 输出：{[p['subject'] for p in packs]}")
    asm = c.post(
        "/courses",
        json={"pack_id": "assembly-v1", "mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    asm_plan = c.get(f"/courses/{asm['id']}/plan").json()
    say(f"建汇编课：subject={asm['subject']}，知识点 {len(asm_plan['concepts'])} 个")
    share = c.post(f"/courses/{cid}/shares").json()
    doc = c.get(f"/shares/{share['token']}").json()
    say(f"分享：POST /courses/{cid}/shares → /shares/{share['token']}（只读，subject={doc['subject']}）")
    hand = c.post(f"/courses/{cid}/handoff").json()
    state = c.get(f"/handoff/{hand['token']}").json()
    say(f"接力：/handoff/{hand['token']} → course={state['course_id']} stage={state['stage_id']}")

    say()
    say("=" * 72)
    say("16. 双语术语本（方向 4）")
    say("=" * 72)
    terms = c.get(f"/courses/{cid}/terms").json()["terms"]
    say(f"输入：GET /courses/{cid}/terms")
    say(f"输出：{len(terms)} 条术语，例如「{terms[0]['zh']} / {terms[0]['en']}」")

    say()
    say("=" * 72)
    say("全部调用成功。")
    say("=" * 72)

    text = "\n".join(lines)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
