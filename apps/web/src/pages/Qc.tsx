import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

const DECISION_LABEL: Record<string, string> = {
  pass: "通过（答案被支持）",
  repair: "需修补",
  reject: "驳回",
  inconclusive: "需人工复核（规则无法判断）",
};

const DEFECT_LABEL: Record<string, string> = {
  cite_missing: "引用的证据编号不存在",
  quote_unverified: "引用片段未命中原文",
  numeric_mismatch: "算式算错了",
  no_evidence: "该知识点没有可核验证据",
};

export default function Qc() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const [questionId, setQuestionId] = useState<number | null>(null);

  const questions = useQuery({ queryKey: ["questions", id], queryFn: () => api.questions(id) });
  const debate = useMutation({
    mutationFn: (qid: number | null) => api.runDebate(id, qid ?? undefined),
  });

  const selected = questionId ?? questions.data?.[0]?.id ?? null;
  const result = debate.data;

  return (
    <div className="mx-auto flex min-h-full max-w-[430px] flex-col bg-slate-50 px-5 pt-8 pb-12">
      <button onClick={() => navigate(`/courses/${id}`)} className="text-sm text-slate-400">
        ← 课程
      </button>
      <h1 className="mt-3 text-2xl font-semibold text-slate-900">课程质检</h1>
      <p className="mt-1 text-xs text-slate-500">
        两方各带引用辩论，规则层先判，模型只在规则判不了时补位。
      </p>

      <label className="mt-5 block rounded-2xl border border-slate-200 bg-white p-3">
        <span className="text-[11px] text-slate-400">选一道题</span>
        <select
          value={selected ?? ""}
          onChange={(e) => setQuestionId(Number(e.target.value))}
          className="mt-1 w-full bg-transparent text-sm outline-none"
        >
          {questions.data?.map((q) => (
            <option key={q.id} value={q.id}>
              {q.concept_name} · {q.stem.slice(0, 18)}…
            </option>
          ))}
        </select>
      </label>

      <button
        onClick={() => selected && debate.mutate(selected)}
        disabled={!selected || debate.isPending}
        className="mt-3 w-full rounded-xl bg-slate-900 py-3 text-sm font-medium text-white disabled:opacity-40"
      >
        {debate.isPending ? "规则裁判判定中…" : "开始质检"}
      </button>

      {result && (
        <div className="mt-4 space-y-3">
          <div
            className={`rounded-2xl border p-4 ${
              result.verdict.decision === "pass"
                ? "border-emerald-200 bg-emerald-50"
                : result.verdict.decision === "reject"
                  ? "border-red-200 bg-red-50"
                  : "border-amber-200 bg-amber-50"
            }`}
          >
            <p className="text-sm font-medium text-slate-900">
              {DECISION_LABEL[result.verdict.decision] ?? result.verdict.decision}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              规则得分 {result.verdict.rule_score} · swap 双向{" "}
              {result.verdict.swap_consistent ? "一致" : "不一致（已降级为驳回）"}
            </p>
            {result.verdict.reason && (
              <p className="mt-1 text-[11px] text-slate-600">裁决理由：{result.verdict.reason}</p>
            )}
            <p className="mt-1 text-[11px] text-slate-500">答案：{result.answer}</p>
          </div>

          {result.rounds.map((round) =>
            round.arguments.map((arg) => (
              <div key={`${round.round}-${arg.side}`} className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="flex items-center justify-between">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] ${
                      arg.side === "pro" ? "bg-blue-50 text-blue-700" : "bg-rose-50 text-rose-700"
                    }`}
                  >
                    {arg.side === "pro" ? "主张方" : "质疑方"}
                  </span>
                  <span className="text-[10px] text-slate-400">引用 {arg.cites.length} 条</span>
                </div>
                <p className="mt-2 text-[13px] leading-6 text-slate-700">{arg.text}</p>
                {arg.quotes.length > 0 && (
                  <div className="mt-2 space-y-1">
                    {arg.quotes.map((quote, i) => (
                      <p
                        key={i}
                        className="rounded-lg bg-slate-50 px-2 py-1 text-[11px] leading-5 text-slate-600"
                      >
                        原文锚点：「{quote}」
                      </p>
                    ))}
                  </div>
                )}
              </div>
            )),
          )}

          {result.verdict.defects.length > 0 && (
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-medium text-slate-700">规则层发现</p>
              <ul className="mt-2 space-y-1">
                {result.verdict.defects.map((d, i) => (
                  <li key={i} className="text-[11px] text-rose-600">
                    {d.side === "pro" ? "主张方" : d.side === "con" ? "质疑方" : ""}：
                    {DEFECT_LABEL[d.type] ?? d.type}
                    {d.quote ? `（「${d.quote}」）` : ""}
                    {d.detail ? ` ${d.detail}` : ""}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
