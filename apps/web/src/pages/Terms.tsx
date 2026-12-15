import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

export default function Terms() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const terms = useQuery({ queryKey: ["terms", id], queryFn: () => api.terms(id) });

  return (
    <div className="mx-auto min-h-full max-w-3xl px-4 pb-12 pt-8">
      <h1 className="text-xl font-semibold text-slate-900">双语术语本</h1>
      <p className="mt-1 text-xs text-slate-500">中文 / English 对照，来自本课程的资料。</p>
      <div className="mt-4 space-y-2">
        {terms.data?.map((t) => (
          <div key={t.zh} className="rounded-2xl border border-slate-200 bg-white p-4">
            <p className="text-sm text-slate-900">
              {t.zh} <span className="text-slate-400">/</span>{" "}
              <span className="text-slate-500">{t.en}</span>
            </p>
            {t.note && <p className="mt-1 text-[11px] text-slate-400">{t.note}</p>}
          </div>
        ))}
        {terms.data?.length === 0 && (
          <p className="text-sm text-slate-400">这门课还没有术语。</p>
        )}
      </div>
    </div>
  );
}
