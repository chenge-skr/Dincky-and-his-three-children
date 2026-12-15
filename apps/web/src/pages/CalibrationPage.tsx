import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

export default function CalibrationPage() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const cal = useQuery({ queryKey: ["calibration", id], queryFn: () => api.calibration(id) });

  if (cal.isLoading) return <p className="p-8 text-center text-sm text-slate-400">加载中…</p>;
  if (!cal.data) return <p className="p-8 text-center text-sm text-red-500">加载失败</p>;
  const data = cal.data;

  return (
    <div className="mx-auto min-h-full max-w-[430px] bg-slate-50 px-5 pt-8 pb-12">
      <button onClick={() => navigate(`/courses/${id}`)} className="text-sm text-slate-400">
        ← 课程
      </button>
      <h1 className="mt-3 text-2xl font-semibold text-slate-900">题库校准</h1>
      <p className="mt-1 text-xs text-slate-500">
        能力 θ 与题目难度 b 由真实作答同时更新；偏离先验太多的题标“待回炉”。
      </p>

      <div className="mt-4 grid grid-cols-2 gap-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <p className="text-[11px] text-slate-400">当前能力 θ</p>
          <p className="mt-1 text-2xl font-semibold text-slate-900">{data.theta}</p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <p className="text-[11px] text-slate-400">待回炉题目</p>
          <p className="mt-1 text-2xl font-semibold text-slate-900">{data.rework_count}</p>
        </div>
      </div>

      {data.recommendation && (
        <div className="mt-3 rounded-2xl border border-blue-200 bg-blue-50 p-4">
          <p className="text-[11px] text-blue-500">下一关建议（按信息量）</p>
          <p className="mt-1 text-sm font-medium text-blue-900">
            {data.recommendation.concept_name}
          </p>
          <p className="mt-1 text-[11px] leading-5 text-blue-800">{data.recommendation.reason}</p>
        </div>
      )}

      <div className="mt-4 space-y-2">
        {data.items.map((item) => (
          <div key={item.question_id} className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="flex items-start justify-between gap-2">
              <p className="text-[13px] leading-5 text-slate-800">{item.stem}</p>
              {item.needs_rework && (
                <span className="shrink-0 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] text-amber-800">
                  待回炉
                </span>
              )}
            </div>
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
              <span>难度 b {item.b}（先验 {item.prior_b}）</span>
              <span>区分度 a {item.a}</span>
              <span>信息量 {item.info}</span>
            </div>
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
              <span>作答 {item.attempts} 次</span>
              <span>正确率 {item.accuracy === null ? "未测" : `${item.accuracy}%`}</span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
