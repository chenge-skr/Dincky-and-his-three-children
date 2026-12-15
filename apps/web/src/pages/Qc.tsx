import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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
  const queryClient = useQueryClient();
  const [questionId, setQuestionId] = useState<number | null>(null);
  const [reviewMsg, setReviewMsg] = useState<string | null>(null);

  const questions = useQuery({ queryKey: ["questions", id], queryFn: () => api.questions(id) });
  const course = useQuery({ queryKey: ["course", id], queryFn: () => api.course(id) });
  const drafts = useQuery({ queryKey: ["drafts", id], queryFn: () => api.drafts(id) });
  const cleanup = useQuery({
    queryKey: ["cleanup", id],
    queryFn: () => api.cleanupPreview(id),
  });
  const cleanupApply = useMutation({
    mutationFn: () => api.cleanupApply(id),
    onSuccess: (res) => {
      setReviewMsg(`已合并 ${res.merged_groups} 组、${res.merged_stages} 个近似关卡`);
      queryClient.invalidateQueries({ queryKey: ["cleanup", id] });
      queryClient.invalidateQueries({ queryKey: ["stages", id] });
      queryClient.invalidateQueries({ queryKey: ["current", id] });
      queryClient.invalidateQueries({ queryKey: ["coverage", id] });
      queryClient.invalidateQueries({ queryKey: ["plan", id] });
    },
  });
  const freeze = useMutation({
    mutationFn: () => api.freezeContent(id),
    onSuccess: (res) => {
      setReviewMsg(`当前内容已冻结为版本 ${res.content_version}`);
      queryClient.invalidateQueries({ queryKey: ["course", id] });
      queryClient.invalidateQueries({ queryKey: ["drafts", id] });
    },
  });
  const approve = useMutation({
    mutationFn: (qid: number) => api.approveDraft(id, qid),
    onSuccess: (res) => {
      setReviewMsg(`已通过，内容版本 ${res.content_version}`);
      queryClient.invalidateQueries({ queryKey: ["drafts", id] });
      queryClient.invalidateQueries({ queryKey: ["current", id] });
      queryClient.invalidateQueries({ queryKey: ["course", id] });
    },
  });
  const reject = useMutation({
    mutationFn: (qid: number) => api.rejectDraft(id, qid),
    onSuccess: () => {
      setReviewMsg("已驳回该草稿");
      queryClient.invalidateQueries({ queryKey: ["drafts", id] });
    },
  });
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

      <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-sm font-medium text-slate-800">
              内容版本 v{course.data?.content_version ?? 1}
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              {course.data?.content_frozen_at
                ? "已冻结；冻结后模型新编题目进入草稿，不会直接发给学生。"
                : "未冻结；模型新编题目会自动发布。建议演示前冻结当前版本。"}
            </p>
          </div>
          {!course.data?.content_frozen_at && (
            <button
              onClick={() => freeze.mutate()}
              disabled={freeze.isPending}
              className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] text-white disabled:opacity-40"
            >
              {freeze.isPending ? "冻结中…" : "冻结当前内容"}
            </button>
          )}
        </div>
        {reviewMsg && <p className="mt-2 text-[11px] text-blue-700">{reviewMsg}</p>}
        {!!drafts.data?.drafts.length && (
          <div className="mt-4 space-y-2">
            <p className="text-xs font-medium text-slate-600">
              待审核草稿 {drafts.data.drafts.length} 道
            </p>
            {drafts.data.drafts.map((draft) => (
              <div key={draft.id} className="rounded-xl bg-slate-50 p-3">
                <p className="text-[11px] text-slate-400">
                  {draft.concept_name} · v{draft.version} · {draft.dimension}
                </p>
                <p className="mt-1 text-xs leading-5 text-slate-700">{draft.stem}</p>
                <div className="mt-2 flex gap-2">
                  <button
                    onClick={() => approve.mutate(draft.id)}
                    disabled={approve.isPending}
                    className="rounded-md bg-emerald-600 px-2 py-1 text-[10px] text-white disabled:opacity-40"
                  >
                    通过
                  </button>
                  <button
                    onClick={() => reject.mutate(draft.id)}
                    disabled={reject.isPending}
                    className="rounded-md bg-slate-200 px-2 py-1 text-[10px] text-slate-600 disabled:opacity-40"
                  >
                    驳回
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {!!cleanup.data?.groups.length && (
        <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-sm font-medium text-slate-800">知识结构整理</p>
              <p className="mt-1 text-[11px] text-slate-400">
                只合并当前关卡之后的近似知识点，保留证据、题目和卡片；先预览再应用。
              </p>
            </div>
            <button
              onClick={() => cleanupApply.mutate()}
              disabled={cleanupApply.isPending}
              className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] text-white disabled:opacity-40"
            >
              {cleanupApply.isPending ? "整理中…" : "合并这些关卡"}
            </button>
          </div>
          <div className="mt-3 space-y-2">
            {cleanup.data.groups.map((group) => (
              <div key={group.key} className="rounded-xl bg-slate-50 p-3">
                <p className="text-xs font-medium text-slate-700">
                  保留：{group.keep.name}
                </p>
                <p className="mt-1 text-[11px] leading-5 text-slate-500">
                  合并：{group.merge.map((item) => item.name).join("、")}
                </p>
              </div>
            ))}
          </div>
        </section>
      )}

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
