import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

function markdown(report: Awaited<ReturnType<typeof api.report>>) {
  const lines = [
    `# ${report.subject} 学习报告`,
    "",
    `- 目标：${report.goal_type}`,
    `- 验收口径：${report.acceptance}`,
    `- 结课验收：${report.passed ? "通过" : "未通过"}`,
    `- 综合正确率：${report.overall === null ? "暂无" : `${report.overall} 分`}`,
    `- 独立证据题数：${report.independent_questions}`,
    `- 未清缺口：${report.unresolved_gaps}`,
    `- 待复习：${report.review_due}（另有 ${report.review_upcoming} 道已排期）`,
    `- 累计学习：${report.study_minutes} 分钟 / ${report.study_cards} 张卡`,
    "",
    "## 能力维度",
  ];
  for (const [name, dim] of Object.entries(report.dimensions)) {
    lines.push(
      `- ${name}：${dim.tested ? `${dim.score} 分（样本 ${dim.samples}）` : "未测"}`,
    );
  }
  if (report.missing.length) {
    lines.push("", "## 未通过原因", ...report.missing.map((item) => `- ${item}`));
  }
  if (report.error_causes.length) {
    lines.push(
      "",
      "## 主要错因",
      ...report.error_causes.map((item) => `- ${item.cause} × ${item.count}`),
    );
  }
  return lines.join("\n");
}

export default function Report() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const report = useQuery({ queryKey: ["report", id], queryFn: () => api.report(id) });

  const download = () => {
    if (!report.data) return;
    const blob = new Blob([markdown(report.data)], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${report.data.subject}-学习报告.md`;
    link.click();
    URL.revokeObjectURL(url);
  };

  if (report.isLoading) {
    return <p className="p-8 text-center text-sm text-slate-400">正在生成报告…</p>;
  }
  if (report.isError || !report.data) {
    return <p className="p-8 text-center text-sm text-red-500">报告加载失败</p>;
  }
  const data = report.data;

  return (
    <div className="mx-auto min-h-full max-w-[980px] bg-slate-50 px-5 pt-8 pb-12">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button onClick={() => navigate(`/courses/${id}`)} className="text-sm text-slate-400">
          ← 返回学习总览
        </button>
        <div className="flex gap-2">
          <button
            onClick={download}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-600"
          >
            下载 Markdown
          </button>
          <button
            onClick={() => window.print()}
            className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs text-white"
          >
            打印 / 保存 PDF
          </button>
        </div>
      </div>

      <p className="mt-8 text-[11px] tracking-[0.2em] text-slate-400">学习报告 · 版本 {data.content_version}</p>
      <h1 className="mt-2 text-3xl font-semibold text-slate-900">{data.subject}</h1>
      <p className="mt-1 text-sm text-slate-500">
        {data.goal_type} · {data.acceptance}
      </p>

      <section
        className={`mt-6 rounded-2xl border p-5 ${
          data.passed
            ? "border-emerald-200 bg-emerald-50"
            : "border-amber-200 bg-amber-50"
        }`}
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-medium text-slate-900">
              {data.passed ? "结课验收通过" : "结课验收尚未通过"}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              目标：至少 {data.requirements.min_evidence} 道独立证据题，综合正确率不低于 {data.requirements.min_score} 分，且没有未清知识点缺口。
            </p>
          </div>
          <span
            className={`shrink-0 rounded-full px-3 py-1 text-xs ${
              data.passed ? "bg-emerald-600 text-white" : "bg-amber-200 text-amber-900"
            }`}
          >
            {data.passed ? "已通过" : "待完成"}
          </span>
        </div>
        {!data.passed && data.missing.length > 0 && (
          <ul className="mt-4 space-y-1 text-sm leading-6 text-slate-700">
            {data.missing.map((item) => (
              <li key={item}>· {item}</li>
            ))}
          </ul>
        )}
      </section>

      <section className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { label: "综合正确率", value: data.overall === null ? "暂无" : `${data.overall} 分` },
          { label: "独立证据题数", value: data.independent_questions },
          { label: "未清缺口", value: data.unresolved_gaps },
          { label: "待复习 / 已排期", value: `${data.review_due} / ${data.review_upcoming}` },
          { label: "题目总数", value: data.question_count },
          { label: "作答次数", value: data.attempt_count },
          { label: "累计学习", value: `${data.study_minutes} 分钟` },
          { label: "累计卡片", value: data.study_cards },
        ].map((item) => (
          <div key={item.label} className="rounded-2xl border border-slate-200 bg-white p-4">
            <p className="text-[11px] text-slate-400">{item.label}</p>
            <p className="mt-1 text-xl font-semibold text-slate-900">{item.value}</p>
          </div>
        ))}
      </section>

      <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-medium text-slate-700">能力证据</h2>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          {Object.entries(data.dimensions).map(([name, dim]) => (
            <div key={name} className="rounded-xl bg-slate-50 p-3">
              <div className="flex items-center justify-between text-sm">
                <span className="font-medium text-slate-700">{name}</span>
                <span className="text-slate-600">
                  {dim.tested ? `${dim.score} 分` : "未测"}
                </span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200">
                <div
                  className="h-full rounded-full bg-blue-600"
                  style={{ width: `${dim.score ?? 0}%` }}
                />
              </div>
              <p className="mt-1 text-[11px] text-slate-400">
                样本 {dim.samples}
                {dim.provisional ? " · 暂定" : ""}
              </p>
            </div>
          ))}
        </div>
      </section>

      {data.error_causes.length > 0 && (
        <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5">
          <h2 className="text-sm font-medium text-slate-700">主要错因</h2>
          <div className="mt-2 space-y-1">
            {data.error_causes.map((item) => (
              <p key={item.cause} className="text-sm text-slate-600">
                {item.cause} × {item.count}
              </p>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
