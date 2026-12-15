import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import Radar from "../components/Radar";
import { useState } from "react";
import type { QaResponse, UploadResult } from "../api/types";
import OfflineBanner from "../components/OfflineBanner";

const MODE_LABEL: Record<string, string> = { fast: "速成", steady: "稳扎稳打", deep: "厚积薄发" };
const GENERIC_SUBJECTS = new Set(["我的主题", "自定义主题", "课程", "主题", "学习", "未命名课程"]);

function usableTopic(text: string): boolean {
  const value = text.trim();
  return (
    value.length >= 2 &&
    value.length <= 40 &&
    !value.includes("@") &&
    !/[•·|]/.test(value) &&
    !/^第\s*\d+\s*节$/.test(value)
  );
}

export default function Course() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [uploadMsg, setUploadMsg] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState("");
  const [qaText, setQaText] = useState("");
  const [qaResult, setQaResult] = useState<QaResponse | null>(null);
  const [handoffPath, setHandoffPath] = useState<string | null>(null);

  const plan = useQuery({ queryKey: ["plan", id], queryFn: () => api.plan(id) });
  const course = useQuery({ queryKey: ["course", id], queryFn: () => api.course(id) });
  const stages = useQuery({ queryKey: ["stages", id], queryFn: () => api.stages(id) });
  const coverage = useQuery({ queryKey: ["coverage", id], queryFn: () => api.coverage(id) });
  const mastery = useQuery({ queryKey: ["mastery", id], queryFn: () => api.mastery(id) });
  const resources = useQuery({ queryKey: ["resources", id], queryFn: () => api.resources(id) });
  const today = useQuery({ queryKey: ["today", id], queryFn: () => api.today(id) });
  const terms = useQuery({ queryKey: ["terms", id], queryFn: () => api.terms(id) });
  const diffs = useQuery({ queryKey: ["diffs", id], queryFn: () => api.diffs(id) });
  const history = useQuery({ queryKey: ["messages", id], queryFn: () => api.messages(id) });

  const askQa = useMutation({
    mutationFn: () => api.askQa(id, qaText.trim()),
    onSuccess: (res) => {
      setQaResult(res);
      setQaText("");
      queryClient.invalidateQueries({ queryKey: ["messages", id] });
      queryClient.invalidateQueries({ queryKey: ["coverage", id] });
    },
  });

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
        if (res.resource.kind === "video") return `${res.resource.title}：视频已登记`;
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
  const rawSubject = (course.data?.subject ?? "").trim();
  const subjectTopic =
    rawSubject && !GENERIC_SUBJECTS.has(rawSubject) && usableTopic(rawSubject)
      ? rawSubject
      : "";
  const conceptTopic =
    (plan.data?.concepts ?? [])
      .map((concept) => concept.name.trim())
      .find((name) => usableTopic(name)) ?? "";
  const resourceCounts = new Map<string, number>();
  for (const resource of resources.data ?? []) {
    const name = resource.title.replace(/[\s_-]*\d+$/, "").trim();
    if (!usableTopic(name)) continue;
    resourceCounts.set(name, (resourceCounts.get(name) ?? 0) + 1);
  }
  const resourceTopic =
    [...resourceCounts.entries()].sort((left, right) => right[1] - left[1])[0]?.[0] ?? "";
  const qaTopic = subjectTopic || resourceTopic || conceptTopic;
  const qaPlaceholder =
    conceptTopic && conceptTopic !== qaTopic
      ? qaTopic
        ? `例如：${qaTopic}中「${conceptTopic}」的核心内容是什么？`
        : `例如：${conceptTopic}的核心内容是什么？`
      : qaTopic
        ? `例如：${qaTopic}的核心概念是什么？`
        : "例如：这门课的核心概念是什么？";

  if (plan.isLoading || stages.isLoading) {
    return <p className="p-8 text-center text-sm text-slate-400">加载中…</p>;
  }
  if (plan.isError) {
    return <p className="p-8 text-center text-sm text-red-500">课程不存在</p>;
  }

  return (
    <div className="mx-auto flex min-h-full max-w-[430px] flex-col bg-slate-50">
      <header className="px-5 pt-10 pb-3">
        <div className="flex items-center justify-between">
          <button onClick={() => navigate("/")} className="text-sm text-slate-400">
            ← 首页
          </button>
          <span className="rounded-full bg-slate-900 px-2.5 py-1 text-[11px] text-white">
            {MODE_LABEL[plan.data!.mode]}
          </span>
        </div>
        <h1 className="mt-3 text-2xl font-semibold text-slate-900">
          {course.data?.subject ?? "学习通道"}
          <span className="ml-2 text-sm font-normal text-slate-400">
            {course.data?.goal_type}
          </span>
        </h1>
        <p className="mt-1 text-xs text-slate-500">{plan.data!.budget_note}</p>
        <div className="mt-3 flex gap-1.5">
          <button
            onClick={() => navigate(`/courses/${id}/qc`)}
            className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600"
          >
            质检
          </button>
          {course.data?.supports_derivation && (
            <button
              onClick={() => navigate(`/courses/${id}/derive`)}
              className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600"
            >
              推导
            </button>
          )}
          <button
            onClick={() => navigate(`/courses/${id}/calibration`)}
            className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600"
          >
            校准
          </button>
          <button
            onClick={() => share.mutate()}
            className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600"
          >
            分享
          </button>
          <button
            onClick={() => makeHandoff.mutate()}
            className="flex-1 rounded-lg border border-slate-200 bg-white py-1.5 text-[10px] text-slate-600"
          >
            接力
          </button>
        </div>
        {handoffPath && (
          <div className="mt-2 rounded-xl bg-blue-50 px-3 py-2 text-[11px] leading-5 text-blue-800">
            接力链接（另一台设备打开即回到同一位置）：
            <br />
            {window.location.origin}
            {handoffPath}
          </div>
        )}
      </header>

      <main className="flex-1 space-y-4 px-5">
        <OfflineBanner />
        {plan.data!.concepts.length === 0 && (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-800">
            这门课还没有知识点。
            {resources.data?.length
              ? "资料已收到并解析为证据块，但自动生成知识点与关卡尚未接入。"
              : "请先在下方“我的资料”里上传 PPT / PDF / 视频资料。"}
          </section>
        )}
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
        </section>

        <section>
          <h2 className="mb-2 px-1 text-sm font-medium text-slate-700">
            关卡 · 已完成 {done}/{stages.data!.stages.length}
          </h2>
          <div className="space-y-2">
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
                <div>
                  <p className="text-sm font-medium text-slate-900">
                    {stage.order + 1}. {stage.concept_name}
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    {stage.done_cards}/{stage.total_cards} 张卡 · 约 {stage.est_minutes} 分钟
                  </p>
                </div>
                <span className="text-xs text-slate-500">
                  {stage.needs_retest
                    ? "待复测"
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
                    <span className="truncate pr-2 text-slate-700">{r.title}</span>
                    <span className="shrink-0 text-slate-400">
                      {r.kind === "video" ? "视频" : `${r.evidences} 段`}
                    </span>
                  </div>
                </div>
              ))
            ) : (
              <p className="text-xs text-slate-400">还没有上传。传一份考纲或课件，覆盖矩阵会更新。</p>
            )}
          </div>
          {uploadMsg && <p className="mt-2 text-[11px] text-blue-600">{uploadMsg}</p>}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-sm font-medium text-slate-700">双语术语本</h2>
            {!!terms.data?.terms.length && (
              <button
                onClick={() => navigate(`/courses/${id}/terms`)}
                className="text-[11px] text-slate-400 hover:text-slate-600"
              >
                查看全部
              </button>
            )}
          </div>
          {terms.data && (
            <p className="mt-1 text-[11px] text-slate-400">
              {terms.data.source === "uploads"
                ? "来自你上传的资料"
                : terms.data.source === "preset"
                  ? "来自预置材料"
                  : "来自课程资料"}
              {terms.data.generated_by === "llm" ? " · 模型生成" : ""}
            </p>
          )}
          <div className="mt-3 space-y-2">
            {terms.isLoading && (
              <p className="text-[11px] text-slate-400">正在整理术语…</p>
            )}
            {terms.data?.terms.slice(0, 4).map((t) => (
              <div key={t.zh}>
                <p className="text-xs text-slate-800">
                  {t.zh} <span className="text-slate-400">/</span>{" "}
                  <span className="text-slate-500">{t.en || "（暂无英文）"}</span>
                </p>
                {t.note && <p className="text-[10px] text-slate-400">{t.note}</p>}
              </div>
            ))}
            {terms.data?.terms.length === 0 && (
              <p className="text-[11px] text-slate-400">暂无术语，上传资料后会自动整理。</p>
            )}
          </div>
        </section>

        {diffs.data && diffs.data.length > 0 && (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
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

        <section className="rounded-2xl border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-medium text-slate-700">课内问答</h2>
          <p className="mt-1 text-[11px] text-slate-400">
            有证据才回答并给引用；没有就拒答，并记成该知识点的缺口信号。
          </p>
          <div className="mt-3 flex gap-2">
            <input
              value={qaText}
              onChange={(e) => setQaText(e.target.value)}
              placeholder={qaPlaceholder}
              className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none"
            />
            <button
              onClick={() => askQa.mutate()}
              disabled={!qaText.trim() || askQa.isPending}
              className="rounded-lg bg-slate-900 px-3 py-2 text-[11px] text-white disabled:opacity-40"
            >
              {askQa.isPending ? "检索中…" : "提问"}
            </button>
          </div>
          {qaResult && (
            <div
              className={`mt-3 rounded-xl border p-3 ${
                qaResult.declined
                  ? "border-amber-200 bg-amber-50"
                  : "border-slate-200 bg-slate-50"
              }`}
            >
              <p className="whitespace-pre-wrap text-[12px] leading-6 text-slate-700">
                {qaResult.answer}
              </p>
              {qaResult.citations.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {qaResult.citations.map((c) => (
                    <button
                      key={c.evidence_id}
                      onClick={() => navigate(`/courses/${id}/evidence/${c.evidence_id}`)}
                      className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] text-blue-700"
                    >
                      {c.kind === "page"
                        ? `第 ${c.page} 页`
                        : c.kind === "document"
                          ? "查看文档依据"
                          : `视频 ${c.t_start ?? 0}ms`}
                    </button>
                  ))}
                </div>
              )}
              {qaResult.declined && (
                <p className="mt-1 text-[10px] text-amber-700">
                  这次拒答已记入缺口信号，覆盖矩阵会显示“被问到但答不上”。
                </p>
              )}
            </div>
          )}
          {history.data && history.data.length > 0 && (
            <div className="mt-3 space-y-1">
              {history.data.slice(-4).map((m) => (
                <p
                  key={m.id}
                  className={`text-[11px] ${
                    m.role === "user" ? "text-slate-500" : "text-slate-700"
                  }`}
                >
                  {m.role === "user" ? "你：" : "答："}
                  {m.content.slice(0, 60)}
                </p>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-slate-700">覆盖情况</h2>
            <span className="text-[11px] text-slate-400">缺口 {coverage.data?.gap_count ?? 0}</span>
          </div>
          <div className="mt-3 space-y-2">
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
                  <button
                    onClick={() => swap.mutate(row.code)}
                    disabled={swap.isPending}
                    className="shrink-0 rounded-md bg-amber-100 px-2 py-0.5 text-[10px] text-amber-800"
                  >
                    换源
                  </button>
                ) : (
                  <span className="shrink-0 text-[10px] text-emerald-600">已备好</span>
                )}
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-medium text-slate-700">能力证据</h2>
          <div className="mt-1 flex justify-center">
            {mastery.data && <Radar dimensions={mastery.data.dimensions} />}
          </div>
          <p className="text-center text-[11px] text-slate-400">只有独立作答才计入；未测不画 0 分</p>
        </section>
      </main>

      <div className="sticky bottom-0 mt-auto border-t border-slate-200 bg-white/95 px-5 py-3 backdrop-blur">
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
