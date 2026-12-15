import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import Radar from "../components/Radar";

const MODE_LABEL: Record<string, string> = { fast: "速成", steady: "稳扎稳打", deep: "厚积薄发" };

export default function Share() {
  const { token } = useParams();
  const doc = useQuery({ queryKey: ["share", token], queryFn: () => api.share(token!) });

  if (doc.isLoading) return <p className="p-8 text-center text-sm text-slate-400">加载中…</p>;
  if (!doc.data) return <p className="p-8 text-center text-sm text-red-500">分享链接不存在</p>;
  const d = doc.data;

  return (
    <div className="mx-auto min-h-full max-w-[430px] bg-slate-50 px-5 pt-8 pb-12">
      <p className="text-[11px] tracking-widest text-slate-400">学习报告 · 只读分享</p>
      <h1 className="mt-2 text-2xl font-semibold text-slate-900">{d.subject}</h1>
      <p className="mt-1 text-xs text-slate-500">
        {d.goal_type} · {MODE_LABEL[d.mode] ?? d.mode}
      </p>
      <p className="mt-1 text-xs text-slate-500">{d.budget_note}</p>

      <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-medium text-slate-700">关卡进度</h2>
        <div className="mt-2 space-y-1.5">
          {d.stages.map((s) => (
            <div key={s.stage_id} className="flex items-center justify-between text-xs">
              <span className="text-slate-700">{s.concept_name}</span>
              <span className="text-slate-400">
                {s.done_cards}/{s.total_cards} 张
                {s.accuracy === null ? " · 未测" : ` · ${s.accuracy} 分`}
              </span>
            </div>
          ))}
        </div>
      </section>

      <section className="mt-3 rounded-2xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-medium text-slate-700">能力证据</h2>
        <div className="flex justify-center">
          <Radar dimensions={d.mastery} />
        </div>
        <p className="text-center text-[11px] text-slate-400">只显示独立作答的证据，未测不画 0 分</p>
      </section>

      <section className="mt-3 rounded-2xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-medium text-slate-700">覆盖情况</h2>
        <div className="mt-2 space-y-1.5">
          {d.coverage.map((row) => (
            <div key={row.code} className="flex items-center justify-between text-xs">
              <span className="text-slate-700">{row.name}</span>
              <span className={row.status === "ready" ? "text-emerald-600" : "text-amber-600"}>
                {row.status === "ready" ? "已备好" : "缺资料"}
              </span>
            </div>
          ))}
        </div>
      </section>

      <section className="mt-3 rounded-2xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-medium text-slate-700">依据（讲义原文）</h2>
        <div className="mt-2 space-y-2">
          {d.evidences.map((ev, i) => (
            <p key={i} className="text-[11px] leading-5 text-slate-600">
              第 {ev.page} 页：{ev.text}
            </p>
          ))}
        </div>
      </section>
    </div>
  );
}
