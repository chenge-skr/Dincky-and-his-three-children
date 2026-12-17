import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import Radar from "../components/Radar";
import type { ReportInfo } from "../api/types";

const CAUSE_LABEL: Record<string, string> = {
  confuse_conditional_with_joint: "混淆条件概率与联合概率",
  numerator_only: "只算分子，漏除分母",
  add_instead_of_multiply: "用加法代替乘法",
  only_one_branch: "只考虑一条分支",
  invalid_option: "无效选项",
  confuse_register_addressing: "混淆寄存器寻址",
  confuse_direct_addressing: "混淆直接寻址",
  confuse_cf_zf: "混淆 CF 与 ZF",
  confuse_sf_zf: "混淆 SF 与 ZF",
  confuse_cf_of: "混淆 CF 与 OF",
  confuse_sf_of: "混淆 SF 与 OF",
  missed_concept: "遗漏关键概念",
  misconception: "概念理解偏差",
  other_reason: "其他原因",
};

const WEEKDAY = ["日", "一", "二", "三", "四", "五", "六"];

function causeLabel(cause: string) {
  return CAUSE_LABEL[cause] ?? cause;
}

function fmtScore(value: number | null | undefined) {
  return value === null || value === undefined ? "暂无" : `${value} 分`;
}

function fmtPercent(value: number | null | undefined) {
  return value === null || value === undefined ? "暂无" : `${value}%`;
}

function shortDay(day: string) {
  const date = new Date(`${day}T00:00:00`);
  return `${date.getMonth() + 1}/${date.getDate()}`;
}

function weekdayLabel(day: string) {
  return `周${WEEKDAY[new Date(`${day}T00:00:00`).getDay()]}`;
}

function scoreTone(score: number | null | undefined) {
  if (score === null || score === undefined) {
    return { bar: "bg-slate-200", pill: "bg-slate-100 text-slate-500", text: "text-slate-400" };
  }
  if (score >= 80) {
    return { bar: "bg-emerald-600", pill: "bg-emerald-50 text-emerald-700", text: "text-emerald-700" };
  }
  if (score >= 60) {
    return { bar: "bg-blue-600", pill: "bg-blue-50 text-blue-700", text: "text-blue-700" };
  }
  return { bar: "bg-red-500", pill: "bg-red-50 text-red-700", text: "text-red-700" };
}

function SectionHeading({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
      {hint && <p className="text-xs text-slate-400">{hint}</p>}
    </div>
  );
}

function MetricCard({
  label,
  value,
  hint,
  emphasis = false,
}: {
  label: string;
  value: string | number;
  hint?: string;
  emphasis?: boolean;
}) {
  return (
    <div
      className={`rounded-2xl border p-4 ${
        emphasis ? "border-blue-200 bg-blue-50" : "border-slate-200 bg-white"
      }`}
    >
      <p className="text-xs text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">{value}</p>
      {hint && <p className="mt-1 text-[11px] leading-5 text-slate-400">{hint}</p>}
    </div>
  );
}

function markdown(report: ReportInfo) {
  const lines = [
    `# ${report.subject} 学习报告`,
    "",
    `- 目标：${report.goal_type}`,
    `- 综合正确率：${fmtScore(report.overall)}`,
    `- 首答正确率：${fmtPercent(report.first_attempt_accuracy)}`,
    `- 作答正确率：${fmtPercent(report.attempt_accuracy)}`,
    `- 独立作答正确率：${fmtPercent(report.independent_accuracy)}`,
    `- 题目覆盖：${report.attempted_questions}/${report.question_count} 题（${fmtPercent(report.question_coverage)}）`,
    `- 独立首答正确：${report.mastered_questions} 题`,
    `- 错题数：${report.wrong_questions} 题`,
    `- 作答题次：${report.attempt_count} 次（其中独立作答 ${report.independent_attempt_count} 次）`,
    `- 平均每题作答：${report.average_attempts_per_question === null ? "暂无" : `${report.average_attempts_per_question} 次`}`,
    `- 使用帮助作答：${report.helped_attempt_count} 次`,
    `- 独立证据题数：${report.independent_questions}`,
    `- 未清缺口：${report.unresolved_gaps}`,
    `- 待复习：${report.review_due}（另有 ${report.review_upcoming} 道已排期）`,
    `- 累计学习：${report.study_minutes} 分钟 / ${report.study_cards} 张卡`,
    `- 学习天数：${report.active_days} 天，连续 ${report.streak_days} 天`,
    `- 日均学习：${report.average_minutes_per_active_day === null ? "暂无" : `${report.average_minutes_per_active_day} 分钟`}`,
    "",
    "## 能力维度",
  ];
  for (const [name, dim] of Object.entries(report.dimensions)) {
    lines.push(
      `- ${name}：${dim.tested ? `${dim.score} 分（样本 ${dim.samples}）` : "未测"}`,
    );
  }
  lines.push("", "## 最近 7 天做题");
  for (const day of report.daily) {
    lines.push(
      `- ${day.day}：作答 ${day.attempts} 次，正确 ${day.correct} 次${
        day.accuracy === null ? "" : `（${day.accuracy}%）`
      }，学习 ${day.minutes} 分钟`,
    );
  }
  lines.push("", "## 知识点掌握");
  for (const concept of report.concepts) {
    lines.push(
      `- ${concept.name}：${
        concept.accuracy === null ? "未测" : `${concept.accuracy} 分（样本 ${concept.samples}）`
      }${
        concept.bkt?.tested
          ? `；BKT 掌握概率 ${Math.round(concept.bkt.probability * 100)}%`
          : ""
      }`,
    );
  }
  if (report.error_causes.length) {
    lines.push(
      "",
      "## 主要错因",
      ...report.error_causes.map(
        (item) => `- ${causeLabel(item.cause)} × ${item.count}`,
      ),
    );
  }
  if (report.unresolved_gap_names.length) {
    lines.push(
      "",
      "## 未清缺口",
      ...report.unresolved_gap_names.map((name) => `- ${name}`),
    );
  }
  return lines.join("\n");
}

export default function Report() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const [selectedDimension, setSelectedDimension] = useState<string | null>(null);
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
  const dimensionEntries = Object.entries(data.dimensions);
  const activeDimension = selectedDimension ? data.dimensions[selectedDimension] : null;
  const maxDailyAttempts = Math.max(1, ...data.daily.map((day) => day.attempts));
  const weekAttempts = data.daily.reduce((sum, day) => sum + day.attempts, 0);
  const weekCorrect = data.daily.reduce((sum, day) => sum + day.correct, 0);
  const weekMinutes = data.daily.reduce((sum, day) => sum + day.minutes, 0);
  const testedConcepts = data.concepts.filter((concept) => concept.samples > 0).length;
  const sortedConcepts = [...data.concepts].sort((a, b) => {
    if (a.accuracy === null && b.accuracy === null) return 0;
    if (a.accuracy === null) return 1;
    if (b.accuracy === null) return -1;
    return a.accuracy - b.accuracy;
  });
  const testedConceptList = sortedConcepts.filter((concept) => concept.samples > 0);
  const untestedConceptList = sortedConcepts.filter((concept) => concept.samples === 0);
  const errorTotal = data.error_causes.reduce((sum, item) => sum + item.count, 0);
  const maxErrorCount = Math.max(1, ...data.error_causes.map((item) => item.count));

  return (
    <div className="min-h-full bg-slate-50 print:bg-white">
      <div className="report-page mx-auto max-w-[1180px] px-5 pb-14 pt-8 lg:px-8">
        <div className="report-actions flex flex-wrap items-center justify-between gap-3">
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

        <header className="mt-6 overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-5 px-6 py-5 sm:px-7">
            <div className="min-w-0">
              <p className="text-[11px] tracking-[0.28em] text-slate-400">
                学习报告 · LEARNING REPORT
              </p>
              <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-900 sm:text-3xl">
                {data.subject}
              </h1>
              <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-500">
                目标：{data.goal_type}
              </p>
            </div>
            <div className="flex flex-col items-start gap-2 sm:items-end">
              <p className="text-[11px] text-slate-400">
                报告版本 v{data.content_version}
                {data.last_study_day ? ` · 最近学习 ${data.last_study_day}` : " · 尚未开始学习"}
              </p>
            </div>
          </div>
          <div className="h-1 w-full bg-gradient-to-r from-blue-100 via-blue-300 to-emerald-100" />
        </header>

        <section className="mt-5">
          <SectionHeading title="学习概览" hint="基于本课程全部真实作答与学习记录实时统计" />
          <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              label="综合正确率"
              value={fmtScore(data.overall)}
              hint="按每题首次独立证据计分"
              emphasis
            />
            <MetricCard
              label="首答正确率"
              value={fmtPercent(data.first_attempt_accuracy)}
              hint="每道题第一次作答是否正确"
            />
            <MetricCard
              label="题目覆盖率"
              value={fmtPercent(data.question_coverage)}
              hint={`已练 ${data.attempted_questions} / ${data.question_count} 题`}
            />
            <MetricCard
              label="独立首答正确"
              value={`${data.mastered_questions} 题`}
              hint="首次独立作答即答对的题目"
            />
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              label="作答正确率"
              value={fmtPercent(data.attempt_accuracy)}
              hint={`全部 ${data.attempt_count} 次作答`}
            />
            <MetricCard
              label="独立作答正确率"
              value={fmtPercent(data.independent_accuracy)}
              hint={`独立作答 ${data.independent_attempt_count} 次`}
            />
            <MetricCard
              label="平均每题作答"
              value={data.average_attempts_per_question === null ? "暂无" : `${data.average_attempts_per_question} 次`}
              hint="作答次数 / 已练题目"
            />
            <MetricCard
              label="使用帮助作答"
              value={`${data.helped_attempt_count} 次`}
              hint="使用提示或讲解后作答不计入独立证据"
            />
            <MetricCard
              label="累计学习"
              value={`${data.study_minutes} 分钟`}
              hint={`完成 ${data.study_cards} 张卡片`}
            />
            <MetricCard
              label="学习天数"
              value={`${data.active_days} 天`}
              hint={data.last_study_day ? `最近学习 ${data.last_study_day}` : "还没有学习记录"}
            />
            <MetricCard
              label="连续学习"
              value={`${data.streak_days} 天`}
              hint="从今天或昨天向前连续计算"
            />
            <MetricCard
              label="日均学习"
              value={data.average_minutes_per_active_day === null ? "暂无" : `${data.average_minutes_per_active_day} 分钟`}
              hint="累计学习时长 / 学习天数"
            />
          </div>
        </section>

        <section className="mt-5 rounded-3xl border border-slate-200 bg-white p-6">
          <SectionHeading
            title="能力雷达"
            hint="只统计独立作答；所有维度未测完时不会画出完整多边形"
          />
          <div className="mt-4 grid gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
            <div className="rounded-2xl bg-slate-50 p-4">
              <div className="flex justify-center">
                <Radar
                  dimensions={data.dimensions}
                  selected={selectedDimension ?? undefined}
                  onSelect={setSelectedDimension}
                />
              </div>
              <p className="mt-2 text-center text-[11px] leading-5 text-slate-400">
                点击雷达图上的维度名称，或右侧维度卡片，查看对应证据
              </p>
            </div>
            <div className="min-w-0">
              <div className="grid gap-2 sm:grid-cols-2">
                {dimensionEntries.map(([name, dim]) => {
                  const tone = scoreTone(dim.score);
                  const selected = selectedDimension === name;
                  return (
                    <button
                      key={name}
                      onClick={() => setSelectedDimension(name)}
                      className={`rounded-2xl border p-3 text-left transition ${
                        selected
                          ? "border-blue-400 bg-blue-50"
                          : "border-slate-200 bg-white hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-medium text-slate-700">{name}</span>
                        <span className={`text-sm font-semibold ${tone.text}`}>
                          {dim.tested ? `${dim.score} 分` : "未测"}
                        </span>
                      </div>
                      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200">
                        <div
                          className={`h-full rounded-full ${tone.bar}`}
                          style={{ width: `${dim.score ?? 0}%` }}
                        />
                      </div>
                      <p className="mt-1 text-[11px] text-slate-400">
                        样本 {dim.samples}
                        {dim.provisional ? " · 暂定" : ""}
                      </p>
                    </button>
                  );
                })}
              </div>
              {selectedDimension && activeDimension && (
                <div className="mt-3 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-sm font-medium text-slate-800">{selectedDimension}</p>
                    <span className="text-[11px] text-slate-400">
                      {activeDimension.tested
                        ? `样本 ${activeDimension.samples}${activeDimension.provisional ? " · 暂定" : ""}`
                        : "未测"}
                    </span>
                  </div>
                  {(activeDimension.evidence ?? []).length ? (
                    <div className="mt-2 space-y-1.5">
                      {(activeDimension.evidence ?? []).map((item) => (
                        <p
                          key={`${item.question_id}-${item.attempt_id}`}
                          className="text-[11px] leading-5 text-slate-500"
                        >
                          {item.score} 分 · {item.stem.slice(0, 70)}
                          {item.stem.length > 70 ? "…" : ""}
                        </p>
                      ))}
                    </div>
                  ) : (
                    <p className="mt-2 text-[11px] text-slate-400">
                      这个维度还没有独立证据。
                    </p>
                  )}
                </div>
              )}
              {!selectedDimension && (
                <p className="mt-3 rounded-2xl bg-slate-50 px-4 py-3 text-[11px] text-slate-400">
                  点击任意维度，查看该维度最近一次证据。
                </p>
              )}
            </div>
          </div>
        </section>

        <section className="mt-5 rounded-3xl border border-slate-200 bg-white p-6">
          <SectionHeading title="最近 7 天学习" hint="作答次数、正确率与学习时长均来自真实记录" />
          <div className="mt-4 grid gap-5 lg:grid-cols-[minmax(0,1fr)_260px]">
            <div className="rounded-2xl bg-slate-50 p-4">
              <div className="flex h-36 items-end gap-2 sm:gap-3">
                {data.daily.map((day) => {
                  const height =
                    day.attempts === 0
                      ? 4
                      : Math.max(14, Math.round((day.attempts / maxDailyAttempts) * 100));
                  return (
                    <div
                      key={day.day}
                      className="flex h-full flex-1 flex-col items-center justify-end gap-2"
                      title={`${day.day}：作答 ${day.attempts} 次，正确 ${day.correct} 次，学习 ${day.minutes} 分钟`}
                    >
                      <span className="text-[10px] text-slate-500">
                        {day.attempts ? `${day.attempts} 次` : ""}
                      </span>
                      <div className="flex w-full max-w-[42px] flex-1 items-end">
                        <div
                          className={`w-full rounded-t-lg ${
                            day.attempts ? "bg-blue-600" : "bg-slate-200"
                          }`}
                          style={{ height: `${height}%` }}
                        />
                      </div>
                      <div className="text-center">
                        <p className="text-[10px] text-slate-500">{weekdayLabel(day.day)}</p>
                        <p className="text-[10px] text-slate-400">{shortDay(day.day)}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3 content-start lg:grid-cols-1">
              <div className="rounded-2xl border border-slate-200 px-4 py-3">
                <p className="text-[11px] text-slate-500">7 天作答</p>
                <p className="mt-1 text-xl font-semibold text-slate-900">{weekAttempts} 次</p>
              </div>
              <div className="rounded-2xl border border-slate-200 px-4 py-3">
                <p className="text-[11px] text-slate-500">7 天作答正确率</p>
                <p className="mt-1 text-xl font-semibold text-slate-900">
                  {weekAttempts ? `${Math.round((100 * weekCorrect) / weekAttempts)}%` : "暂无"}
                </p>
              </div>
              <div className="rounded-2xl border border-slate-200 px-4 py-3">
                <p className="text-[11px] text-slate-500">7 天学习时长</p>
                <p className="mt-1 text-xl font-semibold text-slate-900">{weekMinutes} 分钟</p>
              </div>
              {weekAttempts === 0 && (
                <p className="col-span-2 text-[11px] leading-5 text-slate-400 lg:col-span-1">
                  最近 7 天还没有作答记录，完成一道题后这里会自动更新。
                </p>
              )}
            </div>
          </div>
        </section>

        <section className="mt-5 rounded-3xl border border-slate-200 bg-white p-6">
          <SectionHeading
            title="知识点掌握"
            hint={`${testedConcepts} / ${data.concepts.length} 个知识点已有独立证据，按正确率从低到高排列，展示 BKT 掌握概率`}
          />
          {data.concepts.length === 0 ? (
            <p className="mt-4 text-sm text-slate-400">这门课还没有知识点。</p>
          ) : (
            <div className="mt-4 space-y-3">
              {testedConceptList.length === 0 ? (
                <p className="rounded-2xl border border-dashed border-slate-200 px-4 py-5 text-center text-xs text-slate-400">
                  还没有独立作答记录，完成题目后这里会按正确率显示已测知识点。
                </p>
              ) : (
                <div className="grid gap-3 md:grid-cols-2">
                  {testedConceptList.map((concept) => {
                    const bkt = concept.bkt;
                    const masteryScore =
                      bkt?.tested ? Math.round(bkt.probability * 1000) / 10 : concept.accuracy;
                    const tone = scoreTone(masteryScore);
                    const label = bkt?.tested
                      ? bkt.label
                      : concept.accuracy === null
                        ? "未测"
                        : concept.accuracy >= 80
                          ? "已掌握"
                          : concept.accuracy < 60
                            ? "待加强"
                            : "巩固中";
                    return (
                      <div key={concept.code} className="rounded-2xl border border-slate-200 p-4">
                        <div className="flex items-center justify-between gap-3">
                          <p className="min-w-0 truncate text-sm font-medium text-slate-800">
                            {concept.name}
                          </p>
                          <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] ${tone.pill}`}>
                            {label}
                          </span>
                        </div>
                        <div className="mt-3 flex items-center gap-3">
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-200">
                            <div
                              className={`h-full rounded-full ${tone.bar}`}
                              style={{ width: `${masteryScore ?? 0}%` }}
                            />
                          </div>
                          <span className={`w-14 shrink-0 text-right text-xs font-medium ${tone.text}`}>
                            {masteryScore === null ? "—" : `${masteryScore}%`}
                          </span>
                        </div>
                        <p className="mt-1 text-[11px] text-slate-400">
                          BKT 掌握概率 · 独立证据 {concept.samples} 题 · 正确率{" "}
                          {concept.accuracy === null ? "未测" : `${concept.accuracy} 分`}
                        </p>
                      </div>
                    );
                  })}
                </div>
              )}
              {untestedConceptList.length > 0 && (
                <details className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
                  <summary className="cursor-pointer select-none text-xs text-slate-500">
                    还有 {untestedConceptList.length} 个知识点尚未产生独立证据，展开查看
                  </summary>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {untestedConceptList.map((concept) => (
                      <span
                        key={concept.code}
                        className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-500"
                      >
                        {concept.name}
                      </span>
                    ))}
                  </div>
                </details>
              )}
            </div>
          )}
        </section>

        <div className="mt-5 grid gap-5 lg:grid-cols-2">
          <section className="rounded-3xl border border-slate-200 bg-white p-6">
            <SectionHeading title="主要错因" hint={errorTotal ? `共 ${errorTotal} 次错误作答` : undefined} />
            {data.error_causes.length === 0 ? (
              <p className="mt-4 text-sm text-slate-400">还没有错误作答记录。</p>
            ) : (
              <div className="mt-4 space-y-3">
                {data.error_causes.map((item) => (
                  <div key={item.cause}>
                    <div className="flex items-center justify-between gap-3 text-xs">
                      <span className="min-w-0 truncate text-slate-600">{causeLabel(item.cause)}</span>
                      <span className="shrink-0 text-slate-400">{item.count} 次</span>
                    </div>
                    <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-red-500"
                        style={{ width: `${Math.round((item.count / maxErrorCount) * 100)}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
          <section className="rounded-3xl border border-slate-200 bg-white p-6">
            <SectionHeading title="待清缺口" hint={`${data.unresolved_gaps} 个知识点缺少可用资料`} />
            {data.unresolved_gap_names.length === 0 ? (
              <p className="mt-4 text-sm text-slate-400">没有未清的知识点缺口。</p>
            ) : (
              <div className="mt-4 flex flex-wrap gap-2">
                {data.unresolved_gap_names.map((name) => (
                  <span
                    key={name}
                    className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs text-amber-800"
                  >
                    {name}
                  </span>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
