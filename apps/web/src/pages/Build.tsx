import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";

const PHASE_LABELS: Record<string, string> = {
  video_scan_audio: "扫描视频与语音", video_adaptive_frames: "知识增益抽帧", video_multimodal_encoding: "计算视频多模态特征", video_structured_vision: "解析公式与图表", video_alignment: "构建时序知识图", video_curriculum: "生成视频学习关卡",
  material_queue: "资料已排队", parse_material: "读取课件与 OCR", render_material: "准备证据定位",
  analyze_material: "分析资料中的知识点", compile_material: "生成课程内容", material_stage_ready: "关卡就绪",
  material_failed: "部分资料处理失败", search: "检索教学资料", SourceAnalyst: "资料分析", EvidenceCurator: "整理证据",
  LessonComposer: "生成讲解", ExampleDesigner: "设计例题", AssessmentDesigner: "生成测评", ReviewPanel: "内容审校",
};

export default function Build() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const [visible, setVisible] = useState(0);
  const uploadFailures =
    (location.state as { uploadFailures?: string[] } | null)?.uploadFailures ?? [];

  const build = useQuery({
    queryKey: ["build", id],
    queryFn: () => api.build(id),
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return 1000;
      if (data.ready || data.status === "failed") return false;
      return 1000;
    },
  });
  const traces = useQuery({
    queryKey: ["traces", id],
    queryFn: () => api.traces(id),
    refetchInterval: () =>
      build.data && build.data.status !== "ready" && build.data.status !== "failed"
        ? 1500
        : false,
  });
  const agents = useQuery({
    queryKey: ["agents", id],
    queryFn: () => api.agents(id),
    refetchInterval: () =>
      build.data && build.data.status !== "ready" && build.data.status !== "failed"
        ? 1000
        : false,
  });
  const retry = useMutation({
    mutationFn: () => api.retryBuild(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["build", id] });
      queryClient.invalidateQueries({ queryKey: ["traces", id] });
    },
  });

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

  if (build.isLoading) {
    return (
      <div className="mx-auto flex min-h-full max-w-[430px] items-center justify-center bg-slate-50 px-5">
        <p className="text-sm text-slate-400">正在读取构建进度…</p>
      </div>
    );
  }
  if (build.isError || !build.data) {
    return (
      <div className="mx-auto flex min-h-full max-w-[430px] flex-col items-center justify-center gap-3 bg-slate-50 px-5 text-center">
        <p className="text-sm text-red-500">构建进度加载失败</p>
        <button
          onClick={() => build.refetch()}
          className="rounded-xl bg-slate-900 px-4 py-2 text-xs text-white"
        >
          重新加载
        </button>
      </div>
    );
  }

  const data = build.data;
  const working = data.status !== "ready" && data.status !== "failed";

  return (
    <div className="mx-auto flex min-h-full max-w-[430px] flex-col bg-slate-50 px-5 pt-16 pb-12">
      <p className="text-xs tracking-widest text-slate-400">{data.ready ? "编课完成" : data.status === "failed" ? "编课需要处理" : "正在编课"}</p>
      <h1 className="mt-2 text-2xl font-semibold text-slate-900">首关就绪后就能开始学习</h1>
      <p className="mt-1 text-sm text-slate-500">首关准备好就能学，其余内容后台继续补。</p>

      {working && (
        <p className="mt-4 rounded-xl bg-blue-50 px-3 py-2 text-[11px] leading-5 text-blue-700">
          后台构建中（{PHASE_LABELS[data.job_phase ?? ""] ?? data.job_phase ?? "准备中"}），页面会自动刷新，可以先离开本页。
          {traces.data?.length ? <span className="mt-1 block">{traces.data[traces.data.length - 1].message}</span> : null}
        </p>
      )}

      {data.first_stage_ready && !data.ready && (
        <button
          onClick={() => navigate(`/courses/${id}`)}
          className="mt-4 w-full rounded-xl bg-slate-900 py-3 text-sm font-medium text-white"
        >
          先学已就绪的首关 →
        </button>
      )}

      {uploadFailures.length > 0 && (
        <div className="mt-4 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-[11px] leading-5 text-amber-800">
          <p className="font-medium">部分资料上传失败</p>
          <ul className="mt-1 space-y-1">
            {uploadFailures.map((failure, index) => (
              <li key={`${failure}-${index}`} className="break-words">
                {failure}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-amber-700">
            课程已创建；可到课程页的“我的资料”里重新上传失败的文件。
          </p>
        </div>
      )}

      <div className="mt-6 space-y-2">
        {(data.steps ?? []).map((step, i) => {
          const done = data.ready && i < visible;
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

      {data.status === "failed" && (
        <div className="mt-4 rounded-2xl border border-red-200 bg-red-50 p-4">
          <p className="text-sm font-medium text-red-800">构建失败</p>
          <p className="mt-1 break-words text-[11px] leading-5 text-red-700">
            {data.job_error || "后台任务失败"}
          </p>
          {data.retryable && (
            <button
              onClick={() => retry.mutate()}
              disabled={retry.isPending}
              className="mt-3 w-full rounded-xl bg-slate-900 py-2.5 text-xs font-medium text-white disabled:opacity-40"
            >
              {retry.isPending ? "正在重新排队…" : "重试构建"}
            </button>
          )}
          {retry.isError && (
            <p className="mt-2 text-[11px] text-red-600">重试失败：{String(retry.error)}</p>
          )}
        </div>
      )}

      {data.ready && (
        <p className="mt-4 rounded-xl bg-emerald-50 px-3 py-2 text-[11px] text-emerald-700">
          首关已就绪，即将自动进入课程。
        </p>
      )}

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

      {agents.data && agents.data.tasks.length > 0 && (
        <div className="mt-6 space-y-2">
          <p className="px-1 text-[11px] text-slate-400">Agent 任务图</p>
          {agents.data.tasks.map((task) => (
            <div key={task.id} className="rounded-xl border border-slate-200 bg-white p-3">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-xs font-medium text-slate-700">{task.agent_type}</p>
                  <p className="truncate text-[10px] text-slate-400">{task.scope}</p>
                </div>
                <span
                  className={`rounded-full px-2 py-1 text-[10px] ${
                    task.status === "done"
                      ? "bg-emerald-50 text-emerald-700"
                      : task.status === "failed"
                        ? "bg-red-50 text-red-700"
                        : task.status === "running"
                          ? "bg-blue-50 text-blue-700"
                          : "bg-slate-100 text-slate-500"
                  }`}
                >
                  {task.status === "done" ? "完成" : task.status === "running" ? "运行中" : task.status === "failed" ? "失败" : "等待"}
                </span>
              </div>
              <div className="mt-2 flex flex-wrap gap-2 text-[10px] text-slate-400">
                {task.artifact_type && <span>产物：{task.artifact_type}</span>}
                {task.confidence != null && <span>置信度：{Math.round(task.confidence * 100)}%</span>}
                {task.elapsed_ms != null && <span>{task.elapsed_ms} ms</span>}
                {task.dependencies.length > 0 && <span>依赖 {task.dependencies.length} 个任务</span>}
              </div>
              {task.error && <p className="mt-2 text-[10px] text-red-600">{task.error}</p>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
