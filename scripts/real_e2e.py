# -*- coding: utf-8 -*-
"""真实 key 端到端验证：DeepSeek 连通性 + 上传 PPTX 真实出题 + 引用/辩论/问答。"""
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

BASE = "http://127.0.0.1:8000"
LINES: list[str] = []


def say(text: str = "") -> None:
    print(text)
    LINES.append(text)


def main() -> int:
    from app.services import llm

    say("① 配置与 DeepSeek 连通性")
    cfg = httpx.get(f"{BASE}/health/config", timeout=10).json()
    say(f"deepseek_enabled={cfg['deepseek_enabled']} search_provider={cfg['search_provider']}")
    started = time.time()
    ping = llm.chat("你是测试助手，只回复 OK", "请回复 OK", timeout=25)
    say(f"DeepSeek ping: {'OK -> ' + ping[:30] if ping else 'FAILED（检查 key/额度/网络）'} ({time.time() - started:.1f}s)")
    if not ping and llm.LAST_ERROR:
        say(f"错误详情: {llm.LAST_ERROR}")
    if not ping:
        return 1

    c = httpx.Client(base_url=BASE, timeout=900)
    say()
    say("② 建自定义科目并上传 sample-lecture.pptx")
    course = c.post(
        "/courses",
        json={
            "subject": "AI真实链路测试",
            "mode": "steady",
            "deadline_days": 7,
            "daily_minutes": 30,
        },
    ).json()
    cid = course["id"]
    started = time.time()
    with open(ROOT / "fixtures" / "uploads" / "sample-lecture.pptx", "rb") as fh:
        up = c.post(
            f"/courses/{cid}/resources/upload",
            files={
                "file": (
                    "sample-lecture.pptx",
                    fh,
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                )
            },
        ).json()
    say(
        f"上传解析完成 {time.time() - started:.1f}s：evidences={up['evidences']} "
        f"concepts_created={up['concepts_created']}"
    )
    concepts = c.get(f"/courses/{cid}/concepts").json()["concepts"]
    say("知识点: " + "、".join(x["name"] for x in concepts))

    say()
    say("③ 关卡与模型生成的题目")
    questions = 0
    for _ in range(30):
        cur = c.get(f"/courses/{cid}/current").json()
        card = cur.get("card")
        if not card:
            break
        if card["type"] == "question":
            questions += 1
            p = card["payload"]
            opts = p.get("options", [])
            correct = [o["id"] for o in opts if o.get("correct")]
            say(f"题{questions}: {p.get('stem', '')[:70]}")
            say(f"   选项 {len(opts)} 个，正确项 {correct}，引用 {len(p.get('citations') or [])} 条")
            for log in p.get("repair_log") or []:
                say(f"   修复/裁决记录: {str(log)[:200]}")
        c.post(f"/courses/{cid}/events", json={"type": "skip"})
    say(f"共生成题目数: {questions}")

    say()
    say("④ 证据定位与引用")
    evs = c.get(f"/courses/{cid}/evidences").json()["evidences"]
    if evs:
        first = evs[0]
        say(
            f"evidence={first['id']} page={first['page']} bbox={first['bbox']} "
            f"image_url={first['image_url']} locator={first.get('locator')}"
        )

    qs = c.get(f"/courses/{cid}/questions").json()["questions"]
    if qs:
        say()
        say("⑤ 质检辩论（真实规则裁判）")
        started = time.time()
        debate = c.post(f"/courses/{cid}/debates", json={"question_id": qs[0]["id"]}).json()
        say(f"辩论裁决: {debate['verdict']['decision']} | {debate['verdict'].get('reason')} ({time.time() - started:.1f}s)")
        for arg in debate["rounds"][0]["arguments"]:
            say(f"  {arg['side']} cites={arg['cites']} quotes={[q[:60] for q in arg['quotes']]}")

    say()
    say("⑥ 课内问答")
    for q in ["矩阵是什么？", "矩阵的特征值怎么求？"]:
        started = time.time()
        r = c.post(f"/courses/{cid}/messages", json={"question": q}).json()
        say(
            f"问「{q}」→ declined={r['declined']} mode={r['mode']} "
            f"citations={len(r['citations'])} ({time.time() - started:.1f}s)"
        )
        say(f"  回答: {r['answer'][:160]}")

    say()
    say("⑦ 构建轨迹")
    for e in c.get(f"/courses/{cid}/traces").json()["events"]:
        say(f"  {e['agent']}: {e['message']}")

    report = ROOT / "data" / "real_e2e_report.txt"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(LINES), encoding="utf-8")
    say()
    say(f"报告已写入 {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
