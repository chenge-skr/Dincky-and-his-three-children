import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { useEffect, useRef, useState } from "react";
import type { UploadResult } from "../api/types";
import OfflineBanner from "../components/OfflineBanner";
import VideoLibrary from "../components/VideoLibrary";
import CourseRadar from "../components/CourseRadar";
import { usePrefs } from "../prefs";
import "./Course.css";

export default function Course() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const { t } = usePrefs();
  const queryClient = useQueryClient();
  const [uploadMsg, setUploadMsg] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState("");
  const [textOpen, setTextOpen] = useState(false);
  const [textTitle, setTextTitle] = useState("");
  const [textBody, setTextBody] = useState("");
  const routeRef = useRef<HTMLDivElement>(null);
  const [routeVisible, setRouteVisible] = useState(false);

  const plan = useQuery({ queryKey: ["plan", id], queryFn: () => api.plan(id) });
  const course = useQuery({ queryKey: ["course", id], queryFn: () => api.course(id) });
  const goal = useQuery({ queryKey: ["goal", id], queryFn: () => api.goal(id) });
  const stages = useQuery({ queryKey: ["stages", id], queryFn: () => api.stages(id) });
  const resources = useQuery({ queryKey: ["resources", id], queryFn: () => api.resources(id) });
  const today = useQuery({ queryKey: ["today", id], queryFn: () => api.today(id) });
  const reviews = useQuery({ queryKey: ["reviews", id], queryFn: () => api.reviews(id) });
  const diffs = useQuery({ queryKey: ["diffs", id], queryFn: () => api.diffs(id) });
  const provenance = useQuery({ queryKey: ["provenance", id], queryFn: () => api.provenance(id) });
  const mastery = useQuery({ queryKey: ["mastery", id], queryFn: () => api.mastery(id) });

  useEffect(() => {
    setRouteVisible(false);
    const target = routeRef.current;
    if (!target) return;
    if (!('IntersectionObserver' in window) || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { setRouteVisible(true); return; }
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) { setRouteVisible(true); observer.disconnect(); }
    }, { threshold: 0.01 });
    observer.observe(target);
    return () => observer.disconnect();
  }, [id, stages.data?.stages.length]);

  const upload = useMutation({
    mutationFn: async (selected: File[]) => {
      const results: UploadResult[] = [];
      const failures: string[] = [];
      for (let index = 0; index < selected.length; index += 1) {
        setUploadProgress(`正在上传 ${index + 1}/${selected.length}…`);
        try {
          results.push(await api.upload(id, selected[index]));
        } catch (error) {
          failures.push(`${selected[index].name}：${String(error)}`);
        }
      }
      setUploadProgress("");
      return { count: selected.length, results, failures };
    },
    onSuccess: ({ count, results, failures }) => {
      const details = results.slice(0, 3).map((res) => {
        if (res.resource.kind === "video") return `${res.resource.title}：视频已进入分析队列`;
        return (
          `${res.resource.title}：${res.evidences} 段` +
          (res.deduplicated ? "（已去重）" : res.incremental ? "（增量更新）" : "") +
          (res.warning ? `（${res.warning}）` : "")
        );
      });
      setUploadMsg(
        `已处理 ${count} 份资料：成功 ${results.length} 份` +
          (failures.length ? `，失败 ${failures.length} 份（${failures.join("；")}）` : "") +
          (details.length ? `；${details.join("，")}${results.length > 3 ? " 等" : ""}` : ""),
      );
      queryClient.invalidateQueries({ queryKey: ["resources", id] });
      queryClient.invalidateQueries({ queryKey: ["videos", id] });
      queryClient.invalidateQueries({ queryKey: ["plan", id] });
      queryClient.invalidateQueries({ queryKey: ["stages", id] });
      queryClient.invalidateQueries({ queryKey: ["current", id] });
    },
    onError: (err) => {
      setUploadProgress("");
      setUploadMsg(`上传失败：${String(err)}`);
    },
  });

  const addText = useMutation({
    mutationFn: () =>
      api.addTextMaterial(id, {
        title: textTitle.trim() || "文字资料",
        text: textBody.trim(),
      }),
    onSuccess: (result) => {
      setUploadMsg(
        `已加入文字资料：${result.resource.title}（${result.evidences} 段证据）`,
      );
      setTextTitle("");
      setTextBody("");
      setTextOpen(false);
      queryClient.invalidateQueries({ queryKey: ["resources", id] });
      queryClient.invalidateQueries({ queryKey: ["plan", id] });
      queryClient.invalidateQueries({ queryKey: ["stages", id] });
      queryClient.invalidateQueries({ queryKey: ["current", id] });
      queryClient.invalidateQueries({ queryKey: ["provenance", id] });
    },
    onError: (err) => setUploadMsg(`文字资料处理失败：${String(err)}`),
  });

  const setMode = useMutation({
    mutationFn: (mode: "source" | "assist") => api.setLearningMode(id, mode),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["course", id] }),
        queryClient.invalidateQueries({ queryKey: ["provenance", id] }),
      ]);
    },
  });

  const nextStage = useMutation({
    mutationFn: () => api.selectNextStage(id),
    onSuccess: async (res) => {
      queryClient.removeQueries({ queryKey: ["current", id] });
      await queryClient.invalidateQueries({ queryKey: ["stages", id] });
      if (res.stage_id) navigate(`/courses/${id}/stage/${res.stage_id}`);
    },
  });

  const enterStage = useMutation({
    mutationFn: (stageId: number) => api.enterStage(id, stageId),
    onSuccess: async (res) => {
      queryClient.removeQueries({ queryKey: ["current", id] });
      await queryClient.invalidateQueries({ queryKey: ["stages", id] });
      if (res.stage_id) navigate(`/courses/${id}/stage/${res.stage_id}`);
    },
  });

  const current = stages.data?.stages.find((s) => s.status === "current") ?? stages.data?.stages[0];
  const done = stages.data?.stages.filter((s) => s.status === "done").length ?? 0;
  const hasDiffs = Boolean(diffs.data?.length);

  if (plan.isLoading || stages.isLoading) {
    return <p className="p-8 text-center text-sm text-slate-400">{t("加载中…")}</p>;
  }
  if (plan.isError) {
    return <p className="p-8 text-center text-sm text-red-500">{t("课程不存在")}</p>;
  }

  return (
    <div className="course-overview mx-auto flex min-h-full max-w-[430px] flex-col bg-slate-50 lg:max-w-none">
      <header className="course-overview-header mx-auto w-full max-w-[1180px] px-5 pb-2 pt-7 lg:px-8 lg:pt-5">
        <p className="mt-3 text-[11px] tracking-[0.2em] text-slate-400">{t("学习总览")}</p>
        <div className="course-overview-title-row">
        <h1 className="mt-1 flex flex-wrap items-baseline gap-x-2 text-2xl font-semibold text-slate-900 lg:text-[28px]">
          {course.data?.subject ?? "学习通道"}
          <span className="text-sm font-normal text-slate-400">
          {course.data?.goal_type ? t(course.data.goal_type) : ""}
          </span>
        </h1>
        <nav className="course-overview-nav" aria-label={t("主页面")}>
          <button type="button" onClick={() => navigate("/")}>{t("首页")}</button>
          <button type="button" onClick={() => navigate(`/courses/${id}/analytics`)}>{t("学情地图")}</button>
        </nav>
        </div>
        <div className="course-overview-brief">
        {goal.data?.acceptance && (
          <p className="course-overview-acceptance"><span>{t("验收目标")}</span>{t(goal.data.acceptance)}</p>
        )}
        <p className="course-overview-budget-note">{(() => { const match = plan.data!.budget_note.match(/内容至少需要\s*(\d+)\s*天，你给了\s*(\d+)\s*天预算/); return match ? <><span className="course-time-label">{t("时间安排")}</span><span className="course-time-figure"><strong>{match[1]}</strong> {t("天")} <em>{t("完成内容至少")}</em></span><span className="course-time-divider" aria-hidden="true" /><span className="course-time-figure"><strong>{match[2]}</strong> {t("天")} <em>{t("学习预算")}</em></span><small>{t("留出复习与补救时间")}</small></> : t(plan.data!.budget_note); })()}</p>
        <div className="course-overview-mode-row">
          <span className="course-overview-mode-label">{t("内容模式")}</span>
          <div className={`course-overview-mode-switch ${(course.data?.learning_mode ?? "source") === "assist" ? "is-assist" : ""}`}>
            {(["source", "assist"] as const).map((mode) => {
              const active = (course.data?.learning_mode ?? "source") === mode;
              return (
                <button
                  key={mode}
                  type="button"
                  disabled={setMode.isPending}
                  onClick={() => !active && setMode.mutate(mode)}
                  className={`course-overview-mode-option ${active ? "is-active" : ""}`}
                >
                  {mode === "source" ? t("资料优先") : t("AI 增强")}
                </button>
              );
            })}
          </div>
          <span className="course-overview-mode-help">
            {course.data?.learning_mode === "assist"
              ? t("AI 参与讲义与变体题（只影响之后新生成内容）")
              : t("原文摘录 + 规则题，可随时切到增强（只影响之后新生成内容）")}
          </span>
        </div>
        {provenance.data && (
          <p className="course-overview-evidence">
            {t("证据")} {provenance.data.evidence_count} {t("条")} · {t("讲解/卡片：原文与规则")} {provenance.data.content.rules ?? 0}, AI {(provenance.data.content.llm ?? 0)} · {t("练习：规则")} {provenance.data.questions.rules ?? 0}, AI {provenance.data.questions.llm ?? 0}
          </p>
        )}
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1180px] flex-1 px-5 pb-6 lg:px-8">
        <OfflineBanner />
        {plan.data!.concepts.length === 0 && (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-800">
            {t("这门课还没有知识点。")}
            {resources.data?.length
              ? t("资料已收到并解析为证据块，但自动生成知识点与关卡尚未接入。")
              : t("请先在“我的资料”里上传 PPT / PDF / 视频，或直接输入文字资料。")}
          </section>
        )}
        <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
          <div className="flex min-w-0 flex-col gap-4">
            <section className="course-overview-budget rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-baseline gap-2">
                  <span className="text-xs text-slate-500">{t("学习预算")}</span>
                  <span className="text-lg font-semibold text-slate-900">
                  {plan.data!.budget_minutes} {t("分钟")}
                  </span>
                </div>
                <span className="rounded-full bg-slate-50 px-2.5 py-1 text-[11px] text-slate-500">
                  {t("内容安排")} {plan.data!.planned_minutes} {t("分钟")}
                </span>
              </div>
              <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full rounded-full bg-blue-600"
                  style={{
                    width: `${Math.min(100, (plan.data!.planned_minutes / plan.data!.usable_minutes) * 100)}%`,
                  }}
                />
              </div>
              <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-400">
                <span>{t("可用")} {plan.data!.usable_minutes} {t("分钟")} · {t("其余留给复习与补救")}</span>
                {today.data && (
                  <span className={today.data.exhausted ? "text-amber-700" : undefined}>
                    {t("今日已用")} {today.data.used_minutes}/{today.data.daily_minutes} {t("分钟")}
                    {today.data.exhausted ? ` · ${t("明天从断点继续")}` : ""}
                  </span>
                )}
                {!!reviews.data?.due.length && (
                  <button
                    onClick={() => navigate(`/courses/${id}/reviews`)}
                    className="rounded-full bg-amber-50 px-2.5 py-1 text-amber-800 hover:bg-amber-100"
                  >
                    {t("今天有")} {reviews.data.due.length} {t("道到期复习题")} →
                  </button>
                )}
              </div>
              {!!today.data?.plan?.length && (
                <div className="course-overview-today mt-3 rounded-xl bg-slate-50 px-3 py-2.5">
                  <p className="course-overview-today-title">{t("今日目标")} <strong>{today.data.plan.slice(0, 4).length} {t("步")}</strong></p>
                  <div className="course-overview-today-steps mt-1.5 space-y-1">
                    {today.data.plan.slice(0, 4).map((item, index) => (
                      <div
                        key={`${item.stage_id}-${index}`}
                        className="course-overview-today-step"
                      >
                        <span className="course-overview-today-number">{index + 1}</span><span className="course-overview-today-copy"><strong>{item.concept_name}</strong><span title={item.title}>{item.title}</span></span><small>{t("约")} {item.minutes} {t("分钟")}</small>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </section>

            <section className="course-overview-stages">
              <div className="mb-2 flex items-center justify-between px-1">
                <h2 className="text-sm font-medium text-slate-700">{t("关卡")}</h2>
                <span className="text-[11px] text-slate-400">
                  {t("已完成")} {done}/{stages.data!.stages.length}
                </span>
              </div>
              <div ref={routeRef} className={`course-overview-route ${routeVisible ? "is-visible" : ""}`}>
                <svg className="course-overview-route-line" viewBox={`0 0 100 ${stages.data!.stages.length * 100}`} preserveAspectRatio="none" aria-hidden="true">
                  <path pathLength="1000" d={stages.data!.stages.map((_, index) => index === 0 ? "M 23 50" : `C ${index % 2 ? 23 : 77} ${index * 100 - 12}, ${index % 2 ? 77 : 23} ${index * 100 + 12}, ${index % 2 ? 77 : 23} ${index * 100 + 50}`).join(" ")} />
                </svg>
                {stages.data!.stages.map((stage, index) => (
                  <button
                    key={stage.stage_id}
                    disabled={enterStage.isPending}
                    style={{ animationDelay: `${index * 110}ms` }}
                    onClick={() => enterStage.mutate(stage.stage_id)}
                    className={`course-overview-stage ${index % 2 ? "route-right" : "route-left"} flex w-full items-center justify-between gap-3 rounded-xl border px-3 py-2.5 text-left transition disabled:cursor-wait disabled:opacity-60 ${
                      stage.status === "current"
                        ? "border-blue-600 bg-blue-50"
                        : stage.status === "done"
                          ? "border-emerald-200 bg-emerald-50"
                          : "border-slate-200 bg-white hover:bg-slate-50"
                    }`}
                  >
                    <div className="min-w-0">
                      <p className="course-stage-title truncate text-sm font-medium text-slate-900">
                        <span className="course-stage-number">{stage.order + 1}</span>{stage.concept_name}
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        {stage.done_cards}/{stage.total_cards} {t("张卡")} · {t("约")} {stage.est_minutes} {t("分钟")}
                        {(stage.mastery_evidence ?? 0) > 0 && stage.mastery_probability != null
                          ? ` · BKT ${Math.round(stage.mastery_probability * 100)}%`
                          : ""}
                      </p>
                    </div>
                    <span
                      className={`course-stage-state shrink-0 whitespace-nowrap text-[11px] ${
                        stage.needs_retest || stage.qa_focus
                          ? "text-amber-700"
                          : stage.status === "done"
                            ? "text-emerald-700"
                            : stage.status === "current"
                              ? "text-blue-700"
                              : "text-slate-400"
                      }`}
                    >
                      {stage.needs_retest
                        ? t("待复测")
                        : stage.qa_focus
                          ? t("提问待检测")
                          : stage.status === "done"
                            ? t("已完成")
                            : stage.status === "current"
                              ? t("继续")
                              : t("可学习")}
                    </span>
                  </button>
                ))}
              </div>
            </section>
          </div>

          <div className="flex min-w-0 flex-col gap-4">
            {mastery.data && Object.keys(mastery.data.dimensions ?? {}).length > 0 && (
              <CourseRadar courseId={id} dimensions={mastery.data.dimensions} />
            )}
            {hasDiffs && (
              <section className="course-overview-diffs rounded-2xl border border-amber-200 bg-amber-50 p-3.5">
                <h2 className="text-sm font-medium text-amber-900">{t("来源差异")}</h2>
                <div className="mt-2 space-y-1.5">
                  {diffs.data!.map((d, i) => (
                    <p key={i} className="text-[11px] leading-5 text-amber-800">
                      「{d.concept_name}」{t("出现在：")}{d.values.join("、")}；{t("未出现在：")}
                      {d.sources.join("、")}
                    </p>
                  ))}
                </div>
              </section>
            )}


            <section className="course-overview-materials rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h2 className="text-sm font-medium text-slate-700">{t("我的资料")}</h2>
                  <p className="mt-0.5 text-[11px] text-slate-400">
                    {resources.data?.length ? `${resources.data.length} ${t("份资料")}` : t("还没有上传资料")}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setTextOpen((value) => !value)}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] text-slate-600"
                  >
                    {textOpen ? t("收起文字输入") : t("输入文字资料")}
                  </button>
                  <label className="shrink-0 cursor-pointer rounded-lg bg-slate-900 px-2.5 py-1.5 text-[11px] text-white">
                    {upload.isPending ? uploadProgress || t("解析中…") : t("上传资料")}
                    <input
                      type="file"
                      multiple
                      accept=".pdf,.doc,.docx,.ppt,.pptx,.md,.markdown,.txt,.html,.htm,.csv,.xlsx,.xls,.mp4,.mov,.webm,.mkv"
                      className="hidden"
                      onChange={(e) => {
                        const selected = Array.from(e.target.files ?? []);
                        if (selected.length) upload.mutate(selected);
                        e.target.value = "";
                      }}
                    />
                  </label>
                </div>
              </div>
              {textOpen && (
                <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <input
                      value={textTitle}
                      onChange={(e) => setTextTitle(e.target.value)}
                      placeholder={t("资料标题（可选，例如：条件概率笔记）")}
                      maxLength={80}
                      className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs outline-none focus:border-slate-500"
                    />
                    <span className="text-[10px] text-slate-400">
                      {t("支持 “# 标题”、第1章、1.1 自动分节")}
                    </span>
                  </div>
                  <textarea
                    value={textBody}
                    onChange={(e) => setTextBody(e.target.value)}
                    rows={5}
                    maxLength={200000}
                    placeholder={t("粘贴文字资料，例如：\n# 条件概率\n\n条件概率公式与乘法公式……")}
                    className="mt-2 w-full resize-y rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs leading-5 outline-none focus:border-slate-500"
                  />
                  <div className="mt-2 flex items-center justify-between gap-2">
                    <span className="text-[11px] text-slate-400">{textBody.trim().length} {t("字")}</span>
                    <button
                      type="button"
                      onClick={() => addText.mutate()}
                      disabled={!textBody.trim() || addText.isPending}
                      className="rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] text-white disabled:opacity-40"
                    >
                      {addText.isPending ? t("解析中…") : t("加入资料")}
                    </button>
                  </div>
                </div>
              )}
              <div className="mt-3 max-h-64 space-y-1.5 overflow-y-auto pr-1">
                {resources.data?.length ? (
                  resources.data.map((r) => (
                    <div key={r.id}>
                      <div className="flex items-center justify-between text-xs">
                        <span className="truncate pr-2 text-slate-700">
                          {r.title}
                          {r.authority === "syllabus" && (
                            <span className="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] text-amber-800">
                              {t("考纲优先")}
                            </span>
                          )}
                        </span>
                        <span className="shrink-0 text-slate-400">
                          {r.available === false
                            ? t("不可用")
                            : r.kind === "video"
                              ? t("视频")
                              : r.kind === "txt"
                                ? `${t("文字")} · ${r.evidences} ${t("段")}`
                                : `${r.evidences} ${t("段")}`}
                        </span>
                      </div>
                    </div>
                  ))
                ) : (
                  <p className="text-xs leading-5 text-slate-400">
                    {t("还没有上传。传一份考纲或课件，系统会提取证据并更新关卡。")}
                  </p>
                )}
              </div>
              {uploadMsg && <p className="mt-2 text-[11px] text-blue-600">{uploadMsg}</p>}
              <VideoLibrary courseId={id} />
            </section>
          </div>
        </div>
      </main>

      <div className="sticky bottom-0 mt-auto border-t border-slate-200 bg-white/95 px-5 py-3 backdrop-blur lg:hidden">
        <button
          onClick={() => nextStage.mutate()}
          disabled={nextStage.isPending || !current}
          className="w-full rounded-xl bg-slate-900 py-3 text-base font-medium text-white disabled:opacity-40"
        >
          {nextStage.isPending ? t("正在选关…") : t("继续学习")}
        </button>
        {nextStage.isError && (
          <p className="mt-2 text-center text-[11px] text-red-500">{t("选关失败，请稍后重试")}</p>
        )}
      </div>
    </div>
  );
}
