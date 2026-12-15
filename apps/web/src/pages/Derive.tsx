import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

export default function Derive() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const [questionId, setQuestionId] = useState<number | null>(null);
  const [text, setText] = useState("");

  const course = useQuery({ queryKey: ["course", id], queryFn: () => api.course(id) });
  const questions = useQuery({ queryKey: ["questions", id], queryFn: () => api.questions(id) });
  const derivable = questions.data?.filter((q) => q.has_derivation) ?? [];
  const selectedId = questionId ?? derivable[0]?.id ?? null;

  const check = useMutation({
    mutationFn: () =>
      api.checkDerivation(
        id,
        selectedId as number,
        text
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
      ),
  });

  const result = check.data;
  const selected = derivable.find((q) => q.id === selectedId);

  if (course.data && !course.data.supports_derivation) {
    return (
      <div className="mx-auto flex min-h-full max-w-[430px] flex-col bg-slate-50 px-5 pt-8 pb-12">
        <button onClick={() => navigate(`/courses/${id}`)} className="text-sm text-slate-400">
          ← 课程
        </button>
        <h1 className="mt-3 text-2xl font-semibold text-slate-900">推导批改</h1>
        <p className="mt-3 rounded-2xl border border-slate-200 bg-white p-4 text-sm leading-6 text-slate-500">
          当前主题不属于形式化推导学科。推导批改只在数学、概率统计、逻辑、离散数学等
          形式化学科中提供；其他主题不需要使用 SymPy 逐步推导。
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto flex min-h-full max-w-[430px] flex-col bg-slate-50 px-5 pt-8 pb-12">
      <button onClick={() => navigate(`/courses/${id}`)} className="text-sm text-slate-400">
        ← 课程
      </button>
      <h1 className="mt-3 text-2xl font-semibold text-slate-900">推导批改</h1>
      <p className="mt-1 text-xs text-slate-500">
        每行写一个等式。系统用符号计算逐步核对，定位最早出错的一步。
      </p>

      {!questions.isLoading && derivable.length === 0 && (
        <p className="mt-4 rounded-2xl border border-blue-100 bg-blue-50 p-4 text-xs leading-6 text-blue-800">
          当前主题暂时没有带参考推导的题。推导批改只适用于有形式化步骤的题目，
          其他选择题仍按选项判分和错因补救处理。
        </p>
      )}

      <label className="mt-5 block rounded-2xl border border-slate-200 bg-white p-3">
        <span className="text-[11px] text-slate-400">选一道有参考推导的题</span>
        <select
          value={selectedId ?? ""}
          onChange={(e) => {
            setQuestionId(Number(e.target.value));
            check.reset();
          }}
          className="mt-1 w-full bg-transparent text-sm outline-none"
        >
          {derivable.map((q) => (
            <option key={q.id} value={q.id}>
              {q.concept_name} · {q.stem.slice(0, 16)}…
            </option>
          ))}
        </select>
      </label>

      {selected && (
        <div className="mt-3 rounded-2xl border border-slate-200 bg-white p-4">
          <p className="text-[11px] text-slate-400">题目</p>
          <p className="mt-1 text-sm text-slate-800">{selected.stem}</p>
        </div>
      )}

      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={6}
        placeholder={"例如：\nP(A∩B)=P(A)*P(B|A)\nP(A∩B)=0.40*0.30\nP(A∩B)=0.12"}
        className="mt-3 w-full rounded-2xl border border-slate-200 bg-white p-4 text-[13px] leading-6 outline-none"
      />

      <button
        onClick={() => check.mutate()}
        disabled={!selectedId || !text.trim() || check.isPending}
        className="mt-3 w-full rounded-xl bg-slate-900 py-3 text-sm font-medium text-white disabled:opacity-40"
      >
        {check.isPending ? "核验中…" : "提交批改"}
      </button>

      {result?.supported === false && (
        <p className="mt-3 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-700">
          {result.detail}
        </p>
      )}

      {result && result.supported && (
        <div className="mt-4 space-y-2">
          <div
            className={`rounded-2xl border p-4 ${
              result.verdict === "pass"
                ? "border-emerald-200 bg-emerald-50"
                : "border-red-200 bg-red-50"
            }`}
          >
            <p className="text-sm font-medium text-slate-900">
              {result.verdict === "pass"
                ? "推导成立"
                : `第 ${(result.first_bad_index ?? 0) + 1} 步有问题`}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              判定由符号计算完成，模型不参与判对错。
            </p>
          </div>

          {result.steps.map((step) => (
            <div
              key={step.index}
              className={`rounded-xl border p-3 ${
                step.ok ? "border-emerald-200 bg-white" : "border-red-200 bg-red-50"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <p className="text-[13px] text-slate-700">{step.text || "（空行）"}</p>
                <span className="shrink-0 text-[11px] text-slate-400">
                  {step.ok ? "✓" : "✗"}
                </span>
              </div>
              {!step.ok && step.detail && (
                <p className="mt-1 text-[11px] text-red-600">{step.detail}</p>
              )}
            </div>
          ))}

          {result.counterfactual?.available && (
            <div className="rounded-2xl border border-blue-200 bg-blue-50 p-4">
              <p className="text-xs font-medium text-blue-800">反事实修复</p>
              <p className="mt-1 text-[12px] leading-6 text-blue-900">
                把第 {(result.first_bad_index ?? 0) + 1} 步换成「
                {result.counterfactual.fixed_step}」后，
                {result.counterfactual.still_ok
                  ? "后续步骤全部成立——只差这一步。"
                  : "后面还有对不上的步骤。"}
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
