# -*- coding: utf-8 -*-
"""一键演示动线（约 3 分钟）：按顺序调用真实接口，边跑边输出人话报告。

用法：先起前后端，再运行
    py scripts/demo_flow.py
报告写到 data/demo_report.txt（UTF-8）。
"""
import sys
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "demo_report.txt"
LINES: list[str] = []
FAILS = 0


def say(text: str = "") -> None:
    LINES.append(text)


def check(label: str, ok: bool, detail: str = "") -> None:
    global FAILS
    if not ok:
        FAILS += 1
    say(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))


def walk_to(c, cid: int, card_type: str, limit: int = 40):
    cur = None
    for _ in range(limit):
        cur = c.get(f"/courses/{cid}/current").json()
        if cur["finished"] or cur["card"]["type"] == card_type:
            return cur
        c.post(f"/courses/{cid}/events", json={"type": "skip"})
    return cur


def main() -> int:
    c = httpx.Client(base_url=BASE, timeout=30)
    say("=" * 72)
    say("3 分钟演示动线（全真实接口）")
    say("=" * 72)

    r = c.get("/health").json()
    check("服务在线", r.get("status") == "ok")

    say()
    say("① 建课：7 天 · 30 分钟 · 稳扎稳打")
    course = c.post(
        "/courses",
        json={"mode": "steady", "deadline_days": 7, "daily_minutes": 30},
    ).json()
    cid = course["id"]
    build = c.get(f"/courses/{cid}/build").json()
    check("三步编课完成", build["ready"] and len(build["steps"]) == 3)
    plan = c.get(f"/courses/{cid}/plan").json()
    check("预算 210 分钟、留 25% 复习", plan["budget_minutes"] == 210 and plan["usable_minutes"] == 157)
    say(f"   选中 {sum(1 for x in plan['concepts'] if x['selected'])}/4 个知识点；{plan['budget_note']}")

    say()
    say("② 关卡与覆盖")
    stages = c.get(f"/courses/{cid}/stages").json()["stages"]
    check("4 关，第 1 关可学", len(stages) == 4 and stages[0]["status"] == "current")
    cov = c.get(f"/courses/{cid}/coverage").json()
    check("覆盖矩阵有 1 个缺口", cov["gap_count"] == 1)

    say()
    say("③ 视频暂停提问：01:41 问「为什么这两项要加？」")
    cur = walk_to(c, cid, "video")
    if cur["card"]["type"] == "video":
        payload = cur["card"]["payload"]
        ask = c.post(
            f"/courses/{cid}/videos/ask",
            json={"resource_id": payload["resource_id"], "t_ms": 101000, "question": "为什么这两项要加？"},
        ).json()
        check("视频提问有回答且带引用", not ask["declined"] and len(ask["citations"]) >= 2)
        say(f"   回答：{ask['answer'][:48]}…")
        check("视频地址已配置", bool(payload.get("src")))
    else:
        check("找到视频卡", False)

    say()
    say("④ 答错 → 错因 → 补救 → 换题复测")
    cur = walk_to(c, cid, "question")
    payload = cur["card"]["payload"]
    wrong = next(o["id"] for o in payload["options"] if not o.get("correct"))
    res = c.post(
        f"/courses/{cid}/events",
        json={"type": "answer", "question_id": payload["question_id"], "selected": wrong},
    ).json()
    check("答错有错因与补救", res["correct"] is False and bool(res["error_cause"]) and res["remedy"] is not None)
    check("插入补救 + 复测两张卡", len(res["inserted"]) == 2)
    check("θ 与题目难度都更新", res["ability"]["theta_after"] != res["ability"]["theta_before"])
    say(f"   错因：{res['error_cause']}；补救：{res['remedy']['title']}")
    nxt = c.get(f"/courses/{cid}/current").json()
    check("下一张是补救卡", nxt["card"]["type"] == "remedy")
    c.post(f"/courses/{cid}/events", json={"type": "skip"})
    retest = c.get(f"/courses/{cid}/current").json()
    check("补救后是复测新题", retest["card"]["type"] == "question" and bool(retest["card"]["payload"].get("retest_of")))
    rp = retest["card"]["payload"]
    right = next(o["id"] for o in rp["options"] if o.get("correct"))
    ok = c.post(
        f"/courses/{cid}/events",
        json={"type": "answer", "question_id": rp["question_id"], "selected": right},
    ).json()
    check("复测答对", ok["correct"] is True)

    say()
    say("⑤ 能力雷达（只有独立作答才进）")
    mastery = c.get(f"/courses/{cid}/mastery").json()["dimensions"]
    tested = [k for k, v in mastery.items() if v["tested"]]
    check("有维度被记录，其余未测", len(tested) >= 1 and any(not v["tested"] for v in mastery.values()))

    say()
    say("⑥ 五创新点")
    debate = c.post(f"/courses/{cid}/debates", json={}).json()
    check("规则裁判辩论", debate["verdict"]["decision"] == "pass" and debate["verdict"]["swap_consistent"] is True)
    check(
        "规则层给出明确裁决与真实引证",
        bool(debate["verdict"].get("reason"))
        and all(
            arg["side"] != "pro" or bool(arg["quotes"]) or bool(arg["cites"])
            for r in debate["rounds"]
            for arg in r["arguments"]
        ),
    )

    questions = c.get(f"/courses/{cid}/questions").json()["questions"]
    dq = next(q for q in questions if q["has_derivation"] and "0.40" in q["stem"])
    deriv = c.post(
        f"/courses/{cid}/derivations",
        json={"question_id": dq["id"], "steps": ["P(A∩B)=P(B|A)", "P(A∩B)=0.40*0.30", "P(A∩B)=0.12"]},
    ).json()
    check("推导批改定位第 1 步", deriv["verdict"] == "repair" and deriv["first_bad_index"] == 0)
    check("反事实：只差这一步", deriv["counterfactual"]["still_ok"] is True)

    cal = c.get(f"/courses/{cid}/calibration").json()
    check("自校准有 θ 与下一关建议", cal["theta"] > 0 and cal["recommendation"] is not None)

    ev = next(e for e in c.get(f"/courses/{cid}/evidences").json()["evidences"] if e["page"] == 2)
    check("区域级引用：页图 + bbox", bool(ev["image_url"]) and len(ev["bbox"]) == 4)

    qa_ok = c.post(f"/courses/{cid}/messages", json={"question": "条件概率的定义是什么？"}).json()
    check("课内问答带引用", not qa_ok["declined"] and len(qa_ok["citations"]) >= 1)
    qa_gap = c.post(f"/courses/{cid}/messages", json={"question": "独立性怎么判断？"}).json()
    check("无证据会拒答", qa_gap["declined"] is True)
    check("拒答后自动换源", "自动换源" in qa_gap.get("answer", ""))
    cov2 = c.get(f"/courses/{cid}/coverage").json()
    indep = next(r for r in cov2["rows"] if r["code"] == "independence")
    check("拒答写入缺口信号", indep["gap_signals"] >= 1)
    qa_gap2 = c.post(f"/courses/{cid}/messages", json={"question": "独立性怎么判断？"}).json()
    check("换源后再次提问可答", qa_gap2["declined"] is False)

    say()
    say("⑦ 换源、上传、分享、接力、术语")
    cov3 = c.get(f"/courses/{cid}/coverage").json()
    check("缺口数归零", cov3["gap_count"] == 0)

    sample = ROOT / "fixtures" / "uploads" / "sample-syllabus.pdf"
    with open(sample, "rb") as fh:
        up = c.post(f"/courses/{cid}/resources/upload", files={"file": ("sample-syllabus.pdf", fh, "application/pdf")}).json()
    check("上传 PDF 被解析", up["evidences"] >= 1)

    share = c.post(f"/courses/{cid}/shares").json()
    doc = c.get(f"/shares/{share['token']}").json()
    check("只读分享", doc["subject"] == "概率论" and len(doc["stages"]) == 4)

    hand = c.post(f"/courses/{cid}/handoff").json()
    state = c.get(f"/handoff/{hand['token']}").json()
    check("接力码可接回", state["course_id"] == cid and state["stage_id"] is not None)

    terms = c.get(f"/courses/{cid}/terms").json()["terms"]
    check("双语术语本", len(terms) >= 5)

    say()
    say("=" * 72)
    say(f"演示动线完成：失败 {FAILS} 项")
    say("=" * 72)

    text = "\n".join(LINES)
    OUT.write_text(text, encoding="utf-8")
    print(text)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
