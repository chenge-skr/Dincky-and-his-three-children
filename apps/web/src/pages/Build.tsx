import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

export default function Build() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const build = useQuery({ queryKey: ["build", id], queryFn: () => api.build(id) });
  const traces = useQuery({ queryKey: ["traces", id], queryFn: () => api.traces(id) });
  const [visible, setVisible] = useState(0);

  useEffect(() => {
    if (!build.data?.steps?.length) return;
    if (visible < build.data.steps.length) {
      const timer = window.setTimeout(() => setVisible((v) => v + 1), 380);
      return () => window.clearTimeout(timer);
    }
    if (build.data.ready) {
      const timer = window.setTimeout(() => navigate(`/courses/${id}`), 2200);
      return () => window.clearTimeout(timer);
    }
  }, [build.data, visible, navigate, id]);

  return (
    <div className="mx-auto flex min-h-full max-w-[430px] flex-col bg-slate-50 px-5 pt-16">
      <p className="text-xs tracking-widest text-slate-400">正在编课</p>
      <h1 className="mt-2 text-2xl font-semibold text-slate-900">三步就绪后开始学习</h1>
      <p className="mt-1 text-sm text-slate-500">首关准备好就能学，其余内容后台继续补。</p>

      <div className="mt-6 space-y-2">
        {(build.data?.steps ?? []).map((step, i) => {
          const done = i < visible;
          return (
            <div
              key={step.key}
              className={`flex items-start justify-between rounded-2xl border p-4 transition ${
                done ? "border-emerald-200 bg-emerald-50" : "border-slate-200 bg-white"
              }`}
            >
              <div>
                <p className="text-sm font-medium text-slate-900">
                  {i + 1}. {step.label}
                </p>
                <p className="mt-1 text-[11px] text-slate-500">{step.detail}</p>
              </div>
              <span className="text-[11px] text-slate-400">
                {done ? `${step.ms} ms` : "进行中…"}
              </span>
            </div>
          );
        })}
      </div>

      {traces.data && traces.data.length > 0 && (
        <div className="mt-6 space-y-2">
          <p className="px-1 text-[11px] text-slate-400">编排轨迹</p>
          {traces.data.map((t) => (
            <div key={t.id} className="flex gap-2 rounded-xl border border-slate-200 bg-white p-3 text-[11px]">
              <span className="w-16 shrink-0 font-medium text-slate-500">{t.agent}</span>
              <span className="text-slate-600">{t.message}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
