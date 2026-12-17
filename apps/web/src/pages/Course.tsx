import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import Radar from "../components/Radar";
import { useState } from "react";
import type { UploadResult } from "../api/types";
import OfflineBanner from "../components/OfflineBanner";
import VideoLibrary from "../components/VideoLibrary";

const MODE_LABEL: Record<string, string> = { fast: "速成", steady: "稳扎稳打", deep: "厚积薄发" };

export default function Course() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [uploadMsg, setUploadMsg] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState("");
  const [handoffPath, setHandoffPath] = useState<string | null>(null);
  const [selectedDimension, setSelectedDimension] = useState<string | null>(null);

  const plan = useQuery({ queryKey: ["plan", id], queryFn: () => api.plan(id) });
  const course = useQuery({ queryKey: ["course", id], queryFn: () => api.course(id) });
  const goal = useQuery({ queryKey: ["goal", id], queryFn: () => api.goal(id) });
  const stages = useQuery({ queryKey: ["stages", id], queryFn: () => api.stages(id) });
  const coverage = useQuery({ queryKey: ["coverage", id], queryFn: () => api.coverage(id) });
  const mastery = useQuery({ queryKey: ["mastery", id], queryFn: () => api.mastery(id) });
  const resources = useQuery({ queryKey: ["resources", id], queryFn: () => api.resources(id) });
  const today = useQuery({ queryKey: ["today", id], queryFn: () => api.today(id) });
  const reviews = useQuery({ queryKey: ["reviews", id], queryFn: () => api.reviews(id) });
  const diffs = useQuery({ queryKey: ["diffs", id], queryFn: () => api.diffs(id) });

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
      queryClient.invalidateQueries({ queryKey: ["coverage", id] });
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

  const swap = useMutation({
    mutationFn: (code: string) => api.swapSource(id, code),
    onSuccess: (res) => {
      setUploadMsg(
        res.status === "swapped"
          ? `已换源：${res.title}`
          : "本地候选池没有可用替代，已记入缺口",
      );
      queryClient.invalidateQueries({ queryKey: ["coverage", id] });
      queryClient.invalidateQueries({ queryKey: ["resources", id] });
    },
  });

  const skip = useMutation({
    mutationFn: (code: string) => api.skipCoverage(id, code),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["coverage", id] }),
  });

  const videoSwap = useMutation({
    mutationFn: (code: string) => api.swapVideo(id, code),
    onSuccess: (res) => {
      setUploadMsg(
        res.status === "swapped"
          ? `已找到视频候选：${res.title}`
          : "没有检索到可用视频候选，已记入缺口",
      );
      queryClient.invalidateQueries({ queryKey: ["coverage", id] });
      queryClient.invalidateQueries({ queryKey: ["resources", id] });
    },
  });

  const share = useMutation({
    mutationFn: () => api.createShare(id),
    onSuccess: (res) => navigate(res.path),
  });

  const makeHandoff = useMutation({
    mutationFn: () => api.createHandoff(id),
    onSuccess: (res) => setHandoffPath(res.path),
  });

  const nextStage = useMutation({
    mutationFn: () => api.selectNextStage(id),
    onSuccess: async (res) => {
      await queryClient.invalidateQueries({ queryKey: ["current", id] });
      await queryClient.invalidateQueries({ queryKey: ["stages", id] });
      if (res.stage_id) navigate(`/courses/${id}/stage/${res.stage_id}`);
    },
  });

  const current = stages.data?.stages.find((s) => s.status === "current") ?? stages.data?.stages[0];
  const done = stages.data?.stages.filter((s) => s.status === "done").length ?? 0;

  if (plan.isLoading || stages.isLoading) {
    return <p className="p-8 text-center text-sm text-slate-400">加载中…</p>;
  }
  if (plan.isError) {
    return <p className="p-8 text-center text-sm text-red-500">课程不存在</p>;
  }

  return (
    <div className="mx-auto flex min-h-full max-w-[430px] flex-col bg-slate-50 lg:max-w-none">
      <header className="mx-auto w-full max-w-[1500px] px-5 pt-10 pb-3 lg:px-8 lg:pt-6">
        <div className="flex items-start justify-between">
          <button onClick={() => navigate("/")} className="text-sm text-slate-400">
            ← 首页
          </button>
          <span className="rounded-full bg-slate-900 px-2.5 py-1 text-[11px] text-white">
            {MODE_LABEL[plan.data!.mode]}
          </span>
        </div>
        <p className="mt-4 hidden text-[11px] tracking-[0.2em] text-slate-400 lg:block">
          学习总览
        </p>
        <h1 className="mt-3 text-2xl font-semibold text-slate-900 lg:mt-1 lg:text-3xl">
          {course.data?.subject ?? "学习通道"}
          <span className="ml-2 text-sm font-normal text-slate-400">
            {course.data?.goal_type}
          </span>
        </h1>
        {goal.data?.acceptance && (
          <p className="mt-1 text-xs text-slate-500">验收：{goal.data.acceptance}</p>
        )}
        <p className="mt-1 text-xs text-slate-500">{plan.data!.budget_note}</p>
        <div className="mt-3 flex flex-wrap items-center gap-1.5 lg:mt-4 lg:justify-end">
          <button
            onClick={() => navigate(`/courses/${id}/qc`)}
            className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600 lg:flex-none lg:px-3"
          >
            质检
          </button>
          {course.data?.supports_derivation && (
            <button
              onClick={() => navigate(`/courses/${id}/derive`)}
              className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600 lg:flex-none lg:px-3"
            >
              推导
            </button>
          )}
          <button
            onClick={() => navigate(`/courses/${id}/calibration`)}
            className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600 lg:flex-none lg:px-3"
          >
            校准
          </button>
          <button
            onClick={() => share.mutate()}
            className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600 lg:flex-none lg:px-3"
          >
            分享
          </button>
          <button
            onClick={() => makeHandoff.mutate()}
            className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600 lg:flex-none lg:px-3"
          >
            接力
          </button>
          <button
            onClick={() => nextStage.mutate()}
            disabled={nextStage.isPending || !current}
            className="hidden rounded-xl bg-slate-900 px-5 py-2 text-xs font-medium text-white shadow-sm disabled:opacity-40 lg:inline-flex"
          >
            {nextStage.isPending ? "正在选关…" : "继续学习"}
          </button>
        </div>
        {nextStage.isError && (
          <p className="mt-2 hidden text-right text-[11px] text-red-500 lg:block">选关失败，请稍后重试</p>
        )}
        {handoffPath && (
          <div className="mt-2 rounded-xl bg-blue-50 px-3 py-2 text-[11px] leading-5 text-blue-800">
            接力链接（另一台设备打开即回到同一位置）：
            <br />
            {window.location.origin}
            {handoffPath}
          </div>
        )}
      </header>

      <main className="mx-auto w-full max-w-[1500px] flex-1 px-5 pb-6 lg:px-8">
        <OfflineBanner />
        {plan.data!.concepts.length === 0 && (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-800">
            这门课还没有知识点。
            {resources.data?.length
              ? "资料已收到并解析为证据块，但自动生成知识点与关卡尚未接入。"
              : "请先在下方“我的资料”里上传 PPT / PDF / 视频资料。"}
          </section>
        )}
        <div className="mt-4 grid gap-4 lg:relative lg:grid-cols-[minmax(0,1.55fr)_minmax(330px,1fr)]">
          <div className="flex flex-col gap-4">
        <section className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-baseline justify-between">
            <span className="text-xs text-slate-500">预算</span>
            <span className="text-sm font-medium text-slate-900">
              {plan.data!.budget_minutes} 分钟 · 内容 {plan.data!.planned_minutes} 分钟
            </span>
          </div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100">
            <div
              className="h-full rounded-full bg-blue-600"
              style={{
                width: `${Math.min(100, (plan.data!.planned_minutes / plan.data!.usable_minutes) * 100)}%`,
              }}
            />
          </div>
          <p className="mt-2 text-[11px] text-slate-400">
            可用 {plan.data!.usable_minutes} 分钟，其余留给复习与补救
          </p>
          {today.data && (
            <p className="mt-1 text-[11px] text-slate-500">
              今日已用 {today.data.used_minutes}/{today.data.daily_minutes} 分钟
              {today.data.exhausted ? " · 已到今日预算，明天从断点继续" : ""}
            </p>
          )}
          {!!reviews.data?.due.length && (
            <button
              onClick={() => navigate(`/courses/${id}/reviews`)}
              className="mt-2 rounded-lg bg-amber-50 px-3 py-1.5 text-[11px] text-amber-800"
            >
              今天有 {reviews.data.due.length} 道到期复习题 →
            </button>
          )}
          {!!today.data?.plan?.length && (
            <div className="mt-2 rounded-lg bg-slate-50 px-3 py-2">
              <p className="text-[11px] font-medium text-slate-600">今天建议先学</p>
              <div className="mt-1 space-y-1">
                {today.data.plan.slice(0, 4).map((item, index) => (
                  <p key={`${item.stage_id}-${index}`} className="truncate text-[10px] text-slate-500">
                    {index + 1}. {item.concept_name} · {item.title} · 约 {item.minutes} 分钟
                  </p>
                ))}
              </div>
            </div>
          )}
        </section>

        <section>
          <h2 className="mb-2 px-1 text-sm font-medium text-slate-700">
            关卡 · 已完成 {done}/{stages.data!.stages.length}
          </h2>
          <div className="grid gap-2 xl:grid-cols-2 xl:max-h-[640px] xl:overflow-y-auto xl:pr-2">
            {stages.data!.stages.map((stage) => (
              <button
                key={stage.stage_id}
                disabled={stage.status === "locked"}
                onClick={() => navigate(`/courses/${id}/stage/${stage.stage_id}`)}
                className={`flex w-full items-center justify-between rounded-2xl border p-4 text-left ${
                  stage.status === "current"
                    ? "border-blue-600 bg-blue-50"
                    : stage.status === "done"
                      ? "border-emerald-200 bg-emerald-50"
                      : "border-slate-200 bg-white opacity-60"
                }`}
              >
                <div className="min-w-0">
                  <p className="text-sm font-medium text-slate-900">
                    {stage.order + 1}. {stage.concept_name}
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    {stage.done_cards}/{stage.total_cards} 张卡 · 约 {stage.est_minutes} 分钟
                  </p>
                </div>
                <span className="ml-2 shrink-0 whitespace-nowrap text-xs text-slate-500">
                  {stage.needs_retest
                    ? "待复测"
                    : stage.qa_focus
                      ? "提问待检测"
                    : stage.status === "done"
                      ? "已完成"
                      : stage.status === "current"
                        ? "继续"
                        : "未解锁"}
                </span>
              </button>
            ))}
          </div>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-slate-700">我的资料</h2>
            <label className="cursor-pointer rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] text-white">
              {upload.isPending ? uploadProgress || "解析中…" : "上传资料（可多选）"}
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
          <div className="mt-3 space-y-1.5">
            {resources.data?.length ? (
              resources.data.map((r) => (
                <div key={r.id}>
                  <div className="flex items-center justify-between text-xs">
                    <span className="truncate pr-2 text-slate-700">
                      {r.title}
                      {r.authority === "syllabus" && (
                        <span className="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] text-amber-800">
                          考纲优先
                        </span>
                      )}
                    </span>
                    <span className="shrink-0 text-slate-400">
                      {r.available === false
                        ? "不可用"
                        : r.kind === "video"
                          ? "视频"
                          : `${r.evidences} 段`}
                    </span>
                  </div>
                </div>
              ))
            ) : (
              <p className="text-xs text-slate-400">还没有上传。传一份考纲或课件，覆盖矩阵会更新。</p>
            )}
          </div>
          {uploadMsg && <p className="mt-2 text-[11px] text-blue-600">{uploadMsg}</p>}
          <VideoLibrary courseId={id} />
        </section>
          </div>

          <div className="flex min-h-0 flex-col gap-4 lg:absolute lg:inset-0 lg:col-start-2 lg:col-end-3 lg:row-start-1 lg:row-end-2">
        {diffs.data && diffs.data.length > 0 && (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4 lg:order-2">
            <h2 className="text-sm font-medium text-amber-900">来源差异</h2>
            <div className="mt-2 space-y-2">
              {diffs.data.map((d, i) => (
                <p key={i} className="text-[11px] leading-5 text-amber-800">
                  「{d.concept_name}」出现在：{d.values.join("、")}；未出现在：
                  {d.sources.join("、")}
                </p>
              ))}
            </div>
          </section>
        )}

        <section className="flex flex-col rounded-2xl border border-slate-200 bg-white p-4 lg:order-3 lg:min-h-0 lg:flex-1">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-slate-700">覆盖情况</h2>
            <span className="text-[11px] text-slate-400">缺口 {coverage.data?.gap_count ?? 0}</span>
          </div>
          <div className="mt-3 max-h-[520px] space-y-2 overflow-y-auto pr-1 lg:min-h-0 lg:max-h-none lg:flex-1">
            {coverage.data?.rows.map((row) => (
              <div key={row.code} className="flex items-center justify-between text-xs">
                <div className="min-w-0 pr-2">
                  <span className="text-slate-700">{row.name}</span>
                  <span className="ml-2 text-[10px] text-slate-400">
                    {row.status === "ready" ? row.materials[0] ?? "已备好" : row.gap_reason ?? "缺资料"}
                    {row.gap_signals > 0 ? ` · 被问到但答不上 ${row.gap_signals} 次` : ""}
                  </span>
                </div>
                {row.status === "gap" ? (
                  <div className="flex shrink-0 gap-1">
                    <button
                      onClick={() => swap.mutate(row.code)}
                      disabled={swap.isPending}
                      className="rounded-md bg-amber-100 px-2 py-0.5 text-[10px] text-amber-800"
                    >
                      换源
                    </button>
                    <button
                      onClick={() => videoSwap.mutate(row.code)}
                      disabled={videoSwap.isPending}
                      className="rounded-md bg-blue-50 px-2 py-0.5 text-[10px] text-blue-700"
                    >
                      找视频
                    </button>
                    <button
                      onClick={() => skip.mutate(row.code)}
                      disabled={skip.isPending}
                      className="rounded-md bg-slate-100 px-2 py-0.5 text-[10px] text-slate-600"
                    >
                      跳过
                    </button>
                  </div>
                ) : row.status === "skipped" ? (
                  <span className="shrink-0 text-[10px] text-slate-400">已跳过待补</span>
                ) : row.status === "preparing" ? (
                  <span className="shrink-0 text-[10px] text-blue-600">准备中</span>
                ) : (
                  <span className="shrink-0 text-[10px] text-emerald-600">已备好</span>
                )}
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-4 lg:order-1">
          <h2 className="text-sm font-medium text-slate-700">能力证据</h2>
          <div className="mt-1 flex justify-center">
            {mastery.data && (
              <Radar
                dimensions={mastery.data.dimensions}
                selected={selectedDimension ?? undefined}
                onSelect={setSelectedDimension}
              />
            )}
          </div>
          <p className="text-center text-[11px] text-slate-400">
            只有独立作答才计入；所有维度未测完时不画完整多边形；点击维度查看证据
          </p>
          {selectedDimension && mastery.data?.dimensions[selectedDimension] && (
            <div className="mt-3 rounded-xl bg-slate-50 p-3">
              <p className="text-xs font-medium text-slate-700">
                {selectedDimension} ·{" "}
                {mastery.data.dimensions[selectedDimension].tested
                  ? `${mastery.data.dimensions[selectedDimension].score} 分`
                  : "未测"}
                {" · "}样本 {mastery.data.dimensions[selectedDimension].samples}
                {mastery.data.dimensions[selectedDimension].provisional ? "（暂定）" : ""}
              </p>
              <div className="mt-2 space-y-1.5">
                {(mastery.data.dimensions[selectedDimension].evidence ?? []).map((item) => (
                  <p key={`${item.question_id}-${item.attempt_id}`} className="text-[11px] leading-5 text-slate-500">
                    {item.score} 分 · {item.stem.slice(0, 60)}
                    {item.stem.length > 60 ? "…" : ""}
                  </p>
                ))}
                {(mastery.data.dimensions[selectedDimension].evidence ?? []).length === 0 && (
                  <p className="text-[11px] text-slate-400">这个维度还没有独立证据。</p>
                )}
              </div>
            </div>
          )}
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
          {nextStage.isPending ? "正在选关…" : "继续学习"}
        </button>
        {nextStage.isError && (
          <p className="mt-2 text-center text-[11px] text-red-500">选关失败，请稍后重试</p>
        )}
      </div>
    </div>
  );
}
