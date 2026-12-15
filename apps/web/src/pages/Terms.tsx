import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";

const SOURCE_LABEL: Record<string, string> = {
  uploads: "来自你上传的资料",
  preset: "来自预置材料",
  course: "来自课程资料",
  concepts: "来自课程知识点",
  none: "暂无可用资料",
};

const GENERATED_LABEL: Record<string, string> = {
  llm: "模型生成的学科概念",
  preset: "预置术语",
  concepts: "离线知识点（未生成英文对照）",
  none: "暂无内容",
};

export default function Terms() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const terms = useQuery({ queryKey: ["terms", id], queryFn: () => api.terms(id) });

  const regenerate = useMutation({
    mutationFn: () => api.terms(id, true),
    onSuccess: (data) => queryClient.setQueryData(["terms", id], data),
  });

  return (
    <div className="mx-auto min-h-full max-w-3xl px-4 pb-12 pt-8">
      <button onClick={() => navigate(`/courses/${id}`)} className="text-sm text-slate-400">
        ← 课程
      </button>
      <div className="mt-3 flex items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">双语术语本</h1>
          <p className="mt-1 text-xs text-slate-500">
            从本课程资料中抽取学科重要概念，给出中文名、英文名和概念介绍；没有上传资料时使用预置材料。
          </p>
        </div>
        <button
          onClick={() => regenerate.mutate()}
          disabled={regenerate.isPending || terms.isLoading}
          className="shrink-0 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[11px] text-slate-600 hover:bg-slate-50 disabled:opacity-40"
        >
          {regenerate.isPending ? "整理中…" : "重新生成"}
        </button>
      </div>

      {terms.data && (
        <div className="mt-4 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[11px] text-slate-500">
          来源：{SOURCE_LABEL[terms.data.source] ?? terms.data.source} ·{" "}
          {GENERATED_LABEL[terms.data.generated_by] ?? terms.data.generated_by}
          {terms.data.cached ? " · 已缓存" : ""}
        </div>
      )}
      {regenerate.isError && (
        <p className="mt-3 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-700">
          重新生成失败：{(regenerate.error as Error).message}
        </p>
      )}

      {terms.isLoading && (
        <p className="mt-6 text-sm text-slate-400">正在根据资料整理概念与双语术语…</p>
      )}
      {terms.isError && (
        <p className="mt-6 text-sm text-red-500">加载失败，请稍后重试。</p>
      )}
      {!terms.isLoading && terms.data && (
        <div className="mt-4 space-y-2">
          {terms.data.terms.map((t) => (
            <div key={`${t.zh}-${t.en}`} className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-sm text-slate-900">
                {t.zh} <span className="text-slate-400">/</span>{" "}
                <span className="text-slate-500">{t.en || "（暂无英文）"}</span>
              </p>
              {t.note && (
                <p className="mt-1 text-xs leading-6 text-slate-500">{t.note}</p>
              )}
            </div>
          ))}
          {terms.data.terms.length === 0 && (
            <p className="text-sm text-slate-400">
              当前课程还没有可生成的术语。请先上传资料，或配置模型后重试。
            </p>
          )}
        </div>
      )}
    </div>
  );
}
