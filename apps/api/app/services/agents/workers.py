from __future__ import annotations

from typing import Any
import re

from .. import debate as debate_service
from .. import generation, llm, search
from ..debate import quote_hit
from .contracts import Agent, AgentResult


class RequirementAnalyst(Agent):
    agent_type = "RequirementAnalyst"
    artifact_type = "requirement_spec"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        days = max(1, int(payload.get("deadline_days") or 7))
        daily = max(1, int(payload.get("daily_minutes") or 30))
        mode = str(payload.get("mode") or "steady")
        minimum = {"fast": 1, "steady": 2, "deep": 3}.get(mode, 2)
        spec = {
            "subject": str(payload.get("subject") or "我的主题"),
            "goal_type": str(payload.get("goal_type") or "系统学习"),
            "mode": mode,
            "deadline_days": days,
            "daily_minutes": daily,
            "budget_minutes": days * daily,
            "acceptance": {
                "minimum_independent_questions_per_stage": minimum,
                "citations_required": True,
                "prerequisites_required": True,
            },
        }
        return AgentResult(
            self.artifact_type,
            spec,
            message=f"明确目标与 {days * daily} 分钟学习预算",
        )


class SourceScout(Agent):
    agent_type = "SourceScout"
    artifact_type = "source_candidates"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        provider = search.get_provider()
        queries, sources = search.search_outline(str(payload["subject"]), provider)
        return AgentResult(
            self.artifact_type,
            {"queries": queries, "sources": sources, "provider": provider.name},
            confidence=1.0 if sources else 0.0,
            message=f"{len(queries)} 条查询得到 {len(sources)} 份候选来源",
            metrics={"queries": len(queries), "sources": len(sources)},
        )


class SourceAnalyst(Agent):
    agent_type = "SourceAnalyst"
    artifact_type = "source_analysis"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        source = payload["source"]
        sections = source.get("sections") or []
        names = [str(section.get("name") or "").strip() for section in sections]
        names = [name for name in names if name]
        analysis: dict[str, Any] = {
            "title": source.get("title") or "未命名来源",
            "url": source.get("url") or "",
            "section_names": names,
            "section_count": len(sections),
            "authority": "outline",
            "warnings": [] if sections else ["empty_sections"],
        }
        # Agent 有独立上下文；模型不可用时保持确定性降级，不伪造分析。
        if llm.enabled() and sections:
            excerpt = "\n".join(
                f"- {s.get('name', '')}: {str(s.get('body') or '')[:120]}"
                for s in sections[:16]
            )
            data = llm.chat_json(
                "你是资料分析 Agent。只输出 JSON，字段为 summary、key_topics、warnings。"
                "只根据输入章节判断，不补充外部知识。",
                excerpt,
            )
            if isinstance(data, dict):
                analysis["semantic"] = data
        return AgentResult(
            self.artifact_type,
            analysis,
            confidence=0.9 if sections else 0.2,
            message=f"分析《{analysis['title']}》的 {len(sections)} 个章节",
            metrics={"sections": len(sections)},
        )


class KnowledgeArchitect(Agent):
    agent_type = "KnowledgeArchitect"
    artifact_type = "concept_graph_proposal"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        sources = payload.get("sources") or []
        concepts, diffs = search.reconcile(sources)
        raw_total = len(concepts)
        concepts = concepts[:12]
        kept = {c["name"] for c in concepts}
        diffs = [d for d in diffs if d["concept"] in kept]
        if llm.enabled() and concepts:
            sections = [
                {"name": c["name"], "body": " ".join(c["bodies"])} for c in concepts
            ]
            smarter = generation.generate_concepts(
                sections, subject=str(payload.get("subject") or "") or None
            )
            if smarter:
                by_name = {c["name"]: c for c in concepts}
                merged = []
                for item in smarter:
                    bodies: list[str] = []
                    source_names: list[str] = []
                    for source_name in item["source_names"]:
                        origin = by_name.get(source_name)
                        if origin:
                            source_names.append(source_name)
                            bodies.extend(origin["bodies"])
                    if source_names:
                        merged.append(
                            {
                                "name": item["name"],
                                "aliases": item.get("aliases", []),
                                "bodies": bodies,
                                "source_names": source_names,
                                "prereq_names": item.get("prereq", []),
                            }
                        )
                if merged:
                    concepts = merged
        normalized = []
        for concept in concepts:
            normalized.append(
                {
                    **concept,
                    "source_names": concept.get("source_names") or [concept["name"]],
                    "prereq_names": concept.get("prereq_names") or [],
                }
            )
        return AgentResult(
            self.artifact_type,
            {"concepts": normalized, "diffs": diffs, "raw_total": raw_total},
            confidence=0.85 if normalized else 0.0,
            message=f"合并为 {len(normalized)} 个知识点、{len(diffs)} 条来源差异",
            metrics={"concepts": len(normalized), "diffs": len(diffs)},
        )


class CurriculumPlanner(Agent):
    agent_type = "CurriculumPlanner"
    artifact_type = "curriculum_plan"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        requirements = payload["requirements"]
        concepts = payload.get("concepts") or []
        budget = int(requirements["budget_minutes"])
        count = max(1, len(concepts))
        per_stage = max(6, min(12, budget // count if concepts else 6))
        stages = [
            {
                "concept": concept["name"],
                "order": index,
                "priority": 100 if index == 0 else max(20, 90 - index * 5),
                "minutes": per_stage,
                "prerequisites": concept.get("prereq_names") or [],
            }
            for index, concept in enumerate(concepts)
        ]
        return AgentResult(
            self.artifact_type,
            {"budget_minutes": budget, "stages": stages, "first_stage": stages[:1]},
            confidence=0.9 if stages else 0.0,
            message=f"规划 {len(stages)} 关，首关进入最高优先级",
            metrics={"stages": len(stages), "budget_minutes": budget},
        )


class EvidenceCurator(Agent):
    agent_type = "EvidenceCurator"
    artifact_type = "evidence_pack"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        rows = [row for row in (payload.get("evidence") or []) if str(row.get("text") or "").strip()]
        seen: set[str] = set()
        selected = []
        for row in rows:
            normalized = "".join(str(row.get("text") or "").lower().split())
            key = normalized[:240]
            if not key or key in seen:
                continue
            seen.add(key)
            selected.append(row)
            if len(selected) >= 12:
                break
        return AgentResult(
            self.artifact_type,
            {
                "concept_code": payload.get("concept_code") or "",
                "concept_name": payload.get("concept_name") or "",
                "evidence": selected,
                "coverage": {
                    "explanation": bool(selected),
                    "example": len(selected) >= 1,
                    "assessment": len(selected) >= 1,
                },
            },
            confidence=min(1.0, len(selected) / 3) if selected else 0.0,
            message=f"整理 {len(selected)} 条去重证据形成证据包",
            metrics={"input": len(rows), "selected": len(selected)},
        )


class LessonComposer(Agent):
    agent_type = "LessonComposer"
    artifact_type = "lesson_draft"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        content = generation.generate_stage_content(
            str(payload.get("concept_name") or ""), payload.get("evidence") or []
        )
        if not content:
            content = {}
        # 例题由独立 Agent 负责，避免两个 Agent 相互看到推理。
        content.pop("example", None)
        return AgentResult(
            self.artifact_type,
            {"content": content},
            confidence=0.9 if content else 0.0,
            message="讲解草稿生成完成" if content else "讲解 Agent 无可靠产物，保留规则讲义",
        )


class ExampleDesigner(Agent):
    agent_type = "ExampleDesigner"
    artifact_type = "example_draft"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        evidence = payload.get("evidence") or []
        concept_name = str(payload.get("concept_name") or "")
        if (
            not llm.enabled()
            or not evidence
            or generation.is_admin_concept_name(concept_name)
        ):
            return AgentResult(self.artifact_type, {"example": "", "citations": []}, 0.0, "例题 Agent 降级")
        lines = "\n".join(
            f"[{row.get('evidence_id')}] {str(row.get('text') or '')[:420]}" for row in evidence[:10]
        )
        data = llm.chat_json(
            "你是独立例题设计 Agent。只根据证据输出 JSON："
            '{"example":"分步例题与思路","citations":[{"evidence_id":1,"quote":"原文"}]}。'
            "quote 必须逐字来自对应证据；不要复述其他 Agent 的内容。"
            "例题必须是学科知识例题，不得包含主讲人、联系方式、课程主题、教材出处等课程管理信息。",
            f"知识点：{payload.get('concept_name')}\n证据：\n{lines}",
        )
        by_id = {}
        for row in evidence:
            try:
                by_id[int(row.get("evidence_id"))] = row
            except (TypeError, ValueError):
                continue
        citations = []
        if isinstance(data, dict):
            for item in data.get("citations") or []:
                try:
                    evidence_id = int(item.get("evidence_id"))
                except (TypeError, ValueError):
                    continue
                quote = str(item.get("quote") or "").strip()
                row = by_id.get(evidence_id)
                if row and quote_hit(quote, [str(row.get("text") or "")]):
                    citations.append(
                        {
                            "evidence_id": evidence_id,
                            "page": row.get("page"),
                            "bbox": row.get("bbox"),
                            "locator": row.get("locator") or {},
                            "quote": quote,
                        }
                    )
        example = str(data.get("example") or "").strip() if isinstance(data, dict) else ""
        if generation.is_admin_content_text(example) or generation.is_low_information_text(example):
            example = ""
            citations = []
        if not citations:
            example = ""
        return AgentResult(
            self.artifact_type,
            {"example": example, "citations": citations},
            confidence=0.9 if example else 0.0,
            message="独立例题草稿生成完成" if example else "例题引用未通过，拒绝产物",
        )


class AssessmentDesigner(Agent):
    agent_type = "AssessmentDesigner"
    artifact_type = "assessment_draft"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        questions = generation.generate_questions(
            str(payload.get("concept_name") or ""),
            payload.get("evidence") or [],
            int(payload.get("count") or 2),
            dimensions=payload.get("dimensions") or None,
            run_solver=False,
        )
        return AgentResult(
            self.artifact_type,
            {"questions": questions},
            confidence=min(1.0, len(questions) / max(1, int(payload.get("count") or 2))),
            message=f"独立生成并规则校验 {len(questions)} 道题",
            metrics={"questions": len(questions)},
        )


class ReviewPanel(Agent):
    agent_type = "ReviewPanel"
    artifact_type = "review_report"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        lesson = payload.get("lesson") or {}
        example = payload.get("example") or {}
        questions = payload.get("questions") or []
        defects = []
        for report in payload.get("critic_reports") or []:
            defects.extend(report.get("defects") or [])
        solver_reports = payload.get("solver_reports") or []
        debate_by_index = {
            int(item.get("index")): item.get("verdict") or {}
            for item in (payload.get("debate_reports") or [])
            if item.get("index") is not None
        }
        if len(solver_reports) >= 2:
            left = solver_reports[0].get("answers") or []
            right = solver_reports[1].get("answers") or []
            for index, question in enumerate(questions):
                gold = next(
                    (str(option.get("id")) for option in question.get("options") or [] if option.get("correct")),
                    None,
                )
                a = left[index].get("answer") if index < len(left) else None
                b = right[index].get("answer") if index < len(right) else None
                if a and b and (a != b or a != gold):
                    debate_verdict = debate_by_index.get(index) or {}
                    if debate_verdict.get("decision") == "pass" and debate_verdict.get("swap_consistent"):
                        continue
                    defects.append(
                        {"type": "solver_conflict", "index": index, "gold": gold, "solver_a": a, "solver_b": b}
                    )
        repairable = {"solver_conflict", "question_citation_missing", "assessment_ambiguity"}
        if not defects:
            decision = "pass"
        elif all(item.get("type") in repairable for item in defects):
            decision = "repair"
        else:
            decision = "reject"
        return AgentResult(
            self.artifact_type,
            {"decision": decision, "defects": defects},
            confidence=1.0 if decision == "pass" else 0.2,
            message=f"审查面板结论：{decision}（{len(defects)} 个缺陷）",
            metrics={"defects": len(defects), "questions": len(questions)},
        )


class SolverAgent(Agent):
    artifact_type = "solver_report"

    def __init__(self, perspective: str):
        self.perspective = perspective
        self.agent_type = "SolverA" if perspective == "standard" else "SolverB"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        answers = []
        for index, question in enumerate(payload.get("questions") or []):
            answer = generation._solver_answer(question, perspective=self.perspective)
            answers.append({"index": index, "answer": answer})
        return AgentResult(
            self.artifact_type,
            {"perspective": self.perspective, "answers": answers},
            confidence=1.0 if answers and all(item["answer"] for item in answers) else 0.5,
            message=f"{self.agent_type} 独立完成 {len(answers)} 道题",
            metrics={"answers": len(answers)},
        )


class DebateAgent(Agent):
    agent_type = "DebateAgent"
    artifact_type = "debate_report"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        questions = payload.get("questions") or []
        solver_reports = payload.get("solver_reports") or []
        evidence = payload.get("evidence") or []
        answers = [report.get("answers") or [] for report in solver_reports]
        reports = []
        for index, question in enumerate(questions):
            gold = next(
                (str(option.get("id")) for option in question.get("options") or [] if option.get("correct")),
                "",
            )
            candidates = [
                rows[index].get("answer") for rows in answers if index < len(rows) and rows[index].get("answer")
            ]
            conflicting = next((answer for answer in candidates if answer != gold), None)
            if not conflicting and len(set(candidates)) <= 1:
                continue
            result = debate_service.evaluate_payload(question, evidence, solver_answer=conflicting)
            reports.append({"index": index, "rounds": result["rounds"], "verdict": result["verdict"]})
        return AgentResult(
            self.artifact_type,
            {"reports": reports},
            1.0 if all(item["verdict"].get("decision") == "pass" for item in reports) else 0.4,
            f"对 {len(reports)} 道争议题执行规则裁判辩论",
            metrics={"debates": len(reports)},
        )


class CitationCritic(Agent):
    agent_type = "CitationCritic"
    artifact_type = "critic_report"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        evidence = payload.get("evidence") or []
        by_id = {str(row.get("evidence_id")): str(row.get("text") or "") for row in evidence}
        defects = []
        items = []
        lesson = payload.get("lesson") or {}
        items.extend((lesson.get("content") or {}).get("citations") or [])
        items.extend((payload.get("example") or {}).get("citations") or [])
        for question_index, question in enumerate(payload.get("questions") or []):
            citations = question.get("citations") or []
            if not citations:
                defects.append({"type": "question_citation_missing", "index": question_index})
            items.extend(citations)
        for citation in items:
            evidence_id = str(citation.get("evidence_id"))
            quote = str(citation.get("quote") or "")
            text = by_id.get(evidence_id)
            if not text or not quote_hit(quote, [text]):
                defects.append({"type": "citation_unverified", "evidence_id": citation.get("evidence_id")})
        return AgentResult(
            self.artifact_type,
            {"critic": self.agent_type, "defects": defects},
            1.0 if not defects else 0.2,
            f"引用审查发现 {len(defects)} 个问题",
        )


class FactualCritic(Agent):
    agent_type = "FactualCritic"
    artifact_type = "critic_report"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        if not llm.enabled():
            return AgentResult(self.artifact_type, {"critic": self.agent_type, "defects": []}, 0.5, "事实审查降级")
        evidence = "\n".join(str(row.get("text") or "")[:360] for row in (payload.get("evidence") or [])[:10])
        lesson = (payload.get("lesson") or {}).get("content") or {}
        claims = f"讲解：{lesson.get('lecture', '')}\n小结：{lesson.get('summary', '')}"
        data = llm.chat_json(
            "你是独立事实审查 Agent。只根据证据检查内容是否加入无依据结论。"
            '只输出 JSON：{"unsupported":["简短描述"]}。没有问题返回空数组。',
            f"证据：\n{evidence}\n待审查：\n{claims}",
        )
        unsupported = data.get("unsupported") if isinstance(data, dict) else []
        defects = [
            {"type": "unsupported_claim", "detail": str(item)[:240]}
            for item in (unsupported or [])[:6]
        ]
        return AgentResult(
            self.artifact_type,
            {"critic": self.agent_type, "defects": defects},
            1.0 if not defects else 0.2,
            f"事实审查发现 {len(defects)} 个问题",
        )


class PedagogyCritic(Agent):
    agent_type = "PedagogyCritic"
    artifact_type = "critic_report"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        lesson = (payload.get("lesson") or {}).get("content") or {}
        questions = payload.get("questions") or []
        defects = []
        if lesson and not lesson.get("lecture"):
            defects.append({"type": "lecture_missing"})
        if lesson and not lesson.get("goal"):
            defects.append({"type": "goal_missing"})
        if len(str(lesson.get("lecture") or "")) > 5000:
            defects.append({"type": "lesson_too_long"})
        return AgentResult(
            self.artifact_type,
            {"critic": self.agent_type, "defects": defects},
            1.0 if not defects else 0.3,
            f"教学审查发现 {len(defects)} 个阻断问题"
            + ("；本轮无题目，保留规则题或稍后补建" if not questions else ""),
        )


class RepairAgent(Agent):
    agent_type = "RepairAgent"
    artifact_type = "repair_draft"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        count = max(1, int(payload.get("count") or 1))
        questions = generation.generate_questions(
            str(payload.get("concept_name") or ""),
            payload.get("evidence") or [],
            count,
            dimensions=payload.get("dimensions") or None,
            run_solver=False,
        )
        return AgentResult(
            self.artifact_type,
            {"questions": questions, "repaired_from": payload.get("defects") or []},
            min(1.0, len(questions) / count),
            f"针对审查缺陷重新生成 {len(questions)} 道题",
        )


class TutorAgent(Agent):
    agent_type = "TutorAgent"
    artifact_type = "tutor_response"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        citations = payload.get("citations") or []
        fallback = "；".join(
            f"依据{'第 %s 页' % item.get('page') if item.get('page') else '当前证据'}：{item.get('text', '')}"
            for item in citations
        )
        hint = payload.get("hint") or ""
        context = payload.get("learning_context") or ""
        answer = hint or fallback
        mode = "preset"
        if llm.enabled() and citations:
            evidence_text = "\n".join(f"[{number + 1}] {item.get('text', '')}" for number, item in enumerate(citations))
            level = payload.get("help_level") or 0
            diagnostics = payload.get("diagnostics") or {}
            diagnosis_text = ""
            if isinstance(diagnostics, dict) and diagnostics:
                parts = []
                if diagnostics.get("mastery_label"):
                    parts.append(
                        f"当前知识点掌握状态：{diagnostics['mastery_label']}"
                        + (
                            f"（BKT 概率 {float(diagnostics['mastery_probability']):.0%}）"
                            if isinstance(diagnostics.get("mastery_probability"), (int, float))
                            else ""
                        )
                    )
                if diagnostics.get("last_error_label"):
                    parts.append(f"该知识点最近一次错因：{diagnostics['last_error_label']}")
                if parts:
                    diagnosis_text = "学生诊断（只用于调整讲解侧重点，不可作为额外事实来源）：" + "；".join(parts) + "\n"
            guidance = {1: "只给一条针对疑问的提示，不直接给出选项或最终答案。", 2: "给分步引导，但让学生完成最后一步。", 3: "可以完整讲解解题过程。"}.get(level, "直接针对问题清晰讲解。")
            data = llm.chat_json(
                "你是课堂助教。根据给定原始证据和题目提示回答学生当前问题。"
                "先用一两句话直接回答问题或给出定义，再给必要的解释、步骤或例子；"
                "不要只罗列原文、引用或参考文献，也不要用“依据当前资料：[1]...”代替回答。"
                "课件内容和对话用于定位问题，不可作为额外事实来源。" + guidance +
                '输出 JSON：{"answer":"含 [1] 等引用编号的回答","declined":false,"references":[{"index":1,"quote":"对应原文"}]}。'
                "证据不足时 declined=true；引用原句必须逐字来自对应证据。",
                f"当前卡片：\n{context or '（无）'}\n最近对话：\n{payload.get('dialogue') or '（无）'}\n"
                f"{diagnosis_text}"
                f"题目提示：{hint or '（无）'}\n学生问题：{payload.get('question')}\n原始证据：\n{evidence_text}",
                timeout=25,
            )
            if isinstance(data, dict) and data.get("declined") is True and not hint:
                answer, mode = "证据不足，无法确认这个问题。", "model"
            elif isinstance(data, dict) and not data.get("declined") and isinstance(data.get("answer"), str):
                verified = set()
                references = data.get("references")
                for ref in references if isinstance(references, list) else []:
                    if not isinstance(ref, dict):
                        continue
                    number = ref.get("index")
                    if isinstance(number, int) and 1 <= number <= len(citations) and quote_hit(str(ref.get("quote") or ""), [citations[number - 1]["text"]]):
                        verified.add(number)
                mentioned = {int(number) for number in re.findall(r"\[(\d+)\]", data["answer"])}
                if mentioned and mentioned <= verified:
                    answer, mode = data["answer"], "model"
        strong = ("不能据此回答", "无法据此回答", "证据不足，无法", "无法回答")
        prefixes = ("无法确认", "无法回答", "无法判断", "证据不足", "没有找到能", "没有相关资料")
        refused = mode == "model" and (
            answer.lstrip().startswith(prefixes) or any(marker in answer for marker in strong)
        )
        return AgentResult(
            self.artifact_type,
            {"answer": answer, "mode": mode, "refused": refused},
            0.9 if citations and not refused else 0.2,
            "Tutor 完成证据约束回答" if not refused else "Tutor 主动拒答并提交缺口",
            metrics={"citations": len(citations), "refused": refused},
        )


class GapScoutAgent(Agent):
    agent_type = "GapScoutAgent"
    artifact_type = "gap_search_plan"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        concept = str(payload.get("concept_code") or "").strip()
        question = str(payload.get("question") or "").strip()
        return AgentResult(
            self.artifact_type,
            {
                "concept_code": concept,
                "query": question[:300],
                "strategies": ["local_candidate_pool", "configured_search", "keyless_fallback"],
                "reason": payload.get("reason") or "evidence_missing",
            },
            1.0,
            "GapScout 制定本地候选→在线检索→免 Key 的补源计划",
        )


class CoachAgent(Agent):
    agent_type = "CoachAgent"
    artifact_type = "coaching_decision"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        correct = bool(payload.get("correct"))
        wrong_rounds = int(payload.get("wrong_rounds") or 0)
        if correct:
            action = "advance"
            reason = "本次作答正确"
        elif wrong_rounds >= 2 and payload.get("has_prerequisite"):
            action = "prerequisite_descent"
            reason = "同一知识点连续失误，回到更小前置点"
        else:
            action = "remedy_then_retest"
            reason = "先针对错因补救，再用独立题复测"
        return AgentResult(
            self.artifact_type,
            {
                "action": action,
                "reason": reason,
                "question_id": payload.get("question_id"),
                "concept_code": payload.get("concept_code"),
                "wrong_rounds": wrong_rounds,
                "help_level": int(payload.get("help_level") or 0),
                "remedy_title": (payload.get("remedy") or {}).get("title"),
            },
            1.0,
            f"Coach 决策：{action}",
        )
