import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";

const MODE_LABEL: Record<string, string> = { fast: "速成", steady: "稳扎稳打", deep: "厚积薄发" };

export default function Chat() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [text, setText] = useState("");

  const course = useQuery({ queryKey: ["course", id], queryFn: () => api.course(id) });
  const plan = useQuery({ queryKey: ["plan", id], queryFn: () => api.plan(id) });
  const stages = useQuery({ queryKey: ["stages", id], queryFn: () => api.stages(id) });
  const messages = useQuery({ queryKey: ["messages", id], queryFn: () => api.messages(id) });

  const currentStage =
    stages.data?.stages.find((s) => s.status === "current") ?? stages.data?.stages[0];

  const send = useMutation({
    mutationFn: () => api.askQa(id, text.trim()),
    onSuccess: () => {
      setText("");
      queryClient.invalidateQueries({ queryKey: ["messages", id] });
      queryClient.invalidateQueries({ queryKey: ["coverage", id] });
    },
  });

  return (
    <div className="mx-auto flex min-h-full max-w-3xl flex-col px-4 pb-4 pt-8">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">
            {course.data?.subject ?? "学习主题"}
          </h1>
          <p className="mt-0.5 text-[11px] text-slate-400">
            {course.data && (MODE_LABEL[course.data.mode] ?? course.data.mode)}
            {plan.data ? ` · ${plan.data.budget_note}` : ""}
          </p>
        </div>
        <button
          onClick={() => currentStage && navigate(`/courses/${id}/stage/${currentStage.stage_id}`)}
          className="shrink-0 rounded-lg bg-slate-900 px-3 py-2 text-xs text-white"
        >
          继续学习
        </button>
      </div>

      <div className="mt-5 flex-1 space-y-3">
        <div className="flex gap-2">
          <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-[10px] text-white">
            AI
          </span>
          <div className="rounded-2xl rounded-tl-sm bg-white px-4 py-3 text-[13px] leading-6 text-slate-700 shadow-sm">
            {plan.data?.budget_note ?? "正在准备这门课…"}
            {currentStage ? ` 现在从「${currentStage.concept_name}」开始。` : ""}
          </div>
        </div>

        {messages.data?.map((m) => {
          const declined = Boolean(m.meta?.declined);
          const citations = Array.isArray(m.meta?.citations)
            ? (m.meta.citations as Array<{
                evidence_id: number;
                kind?: string;
                page?: number | null;
                t_start?: number | null;
              }>)
            : [];
          return (
            <div key={m.id} className={`flex gap-2 ${m.role === "user" ? "justify-end" : ""}`}>
              {m.role !== "user" && (
                <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-[10px] text-white">
                  AI
                </span>
              )}
              <div
                className={`max-w-[82%] rounded-2xl px-4 py-2.5 text-[13px] leading-6 ${
                  m.role === "user"
                    ? "rounded-tr-sm bg-blue-600 text-white"
                    : declined
                      ? "rounded-tl-sm bg-amber-50 text-amber-800"
                      : "rounded-tl-sm bg-white text-slate-700 shadow-sm"
                }`}
              >
                <p className="whitespace-pre-wrap">{m.content}</p>
                {citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {citations.map((citation) => (
                      <button
                        key={`${m.id}-${citation.evidence_id}`}
                        onClick={() =>
                          navigate(`/courses/${id}/evidence/${citation.evidence_id}`)
                        }
                        className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-blue-700"
                      >
                        {citation.kind === "page" && citation.page
                          ? `第 ${citation.page} 页`
                          : citation.t_start != null
                            ? `视频 ${citation.t_start}ms`
                            : "查看依据"}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      <div className="sticky bottom-0 mt-4 bg-slate-50/95 pt-3">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (text.trim()) send.mutate();
          }}
          className="flex items-end gap-2 rounded-2xl border border-slate-200 bg-white p-2 shadow-sm"
        >
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={1}
            placeholder="问这门课的问题，例如：条件概率的定义是什么？"
            className="max-h-32 flex-1 resize-none bg-transparent px-2 py-2 text-sm outline-none"
          />
          <button
            type="submit"
            disabled={!text.trim() || send.isPending}
            className="rounded-lg bg-slate-900 px-3 py-2 text-xs text-white disabled:opacity-40"
          >
            {send.isPending ? "…" : "发送"}
          </button>
        </form>
      </div>
    </div>
  );
}
