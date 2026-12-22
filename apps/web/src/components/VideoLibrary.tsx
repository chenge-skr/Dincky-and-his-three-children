import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import VideoPlayer from "./VideoPlayer";
import { usePrefs } from "../prefs";

const LABEL = { unindexed: "未分析", queued: "待分析", processing: "分析中", ready: "证据就绪", partial: "部分证据就绪", failed: "分析失败" };
const PHASE: Record<string, string> = { waiting: "排队", probe: "检查视频", scan_audio: "低频扫描 / 字幕", adaptive_frames: "自适应抽帧", multimodal_encoding: "多模态编码", structured_vision: "公式与图表解析", alignment: "时空证据图", video_curriculum: "生成教学关卡", published: "完成" };

export default function VideoLibrary({ courseId }: { courseId: number }) {
  const { t } = usePrefs();
  const client = useQueryClient();
  const [openId, setOpenId] = useState<number | null>(null);
  const videos = useQuery({
    queryKey: ["videos", courseId],
    queryFn: () => api.videos(courseId),
    refetchInterval: (query) => query.state.data?.some((video) => video.index_status === "queued" || video.index_status === "processing") ? 1500 : false,
  });
  const wasBusy = useRef(false);
  useEffect(() => {
    const busy = Boolean(videos.data?.some((row) => row.index_status === "queued" || row.index_status === "processing"));
    if (wasBusy.current && !busy) {
      for (const key of ["course", "plan", "stages", "current", "resources", "today", "mastery"]) client.invalidateQueries({ queryKey: [key, courseId] });
    }
    wasBusy.current = busy;
  }, [videos.data, client, courseId]);
  const retry = useMutation({
    mutationFn: (id: number) => api.indexVideo(courseId, id),
    onSuccess: () => client.invalidateQueries({ queryKey: ["videos", courseId] }),
  });
  if (!videos.data?.length) return null;
  return <div className="mt-3 space-y-2 border-t border-slate-100 pt-3">
    <p className="text-xs font-medium text-slate-700">{t("课件视频")}</p>
    {videos.data.map((video) => {
      const status = video.index_status ?? "unindexed";
      const busy = status === "queued" || status === "processing";
      const metrics = video.index_metrics ?? {};
      const uploaded = video.src.startsWith("/api/");
      return <div key={video.resource_id} className="rounded-lg border border-slate-200 p-3">
        <div className="flex items-center justify-between gap-2">
          <button onClick={() => setOpenId(openId === video.resource_id ? null : video.resource_id)} className="min-w-0 truncate text-left text-xs font-medium text-slate-800">{video.title} {openId === video.resource_id ? "▴" : "▾"}</button>
          <span className={`shrink-0 text-[11px] ${busy ? "text-blue-600" : status === "failed" || status === "partial" ? "text-amber-700" : "text-slate-500"}`}>{t(uploaded ? LABEL[status] : "视频")}</span>
        </div>
        {busy && <p className="mt-1 text-[11px] text-slate-400">{t(PHASE[video.index_phase ?? ""] ?? "处理中")}</p>}
        {uploaded && (status === "ready" || status === "partial") && <p className="mt-1 text-[11px] text-slate-500">
          {metrics.coarse_frames ?? 0} 候选 → {metrics.selected_frames ?? 0} 帧 · {metrics.segments ?? 0} 片段 · {video.cue_count} 字幕 · {metrics.ocr_regions ?? 0} 画面区域
        </p>}
        {uploaded && (status === "ready" || status === "partial") && <p className="mt-1 text-[11px] text-slate-500">
          {metrics.gain_mode === "learned_mlp" ? "可学习知识增益抽帧" : "规则知识增益抽帧"}{metrics.curriculum_status === "ready" ? ` · 已纳入 ${metrics.curriculum_stages} 关 · ${metrics.curriculum_questions} 道练习` : ""}
        </p>}
        {uploaded && (status === "ready" || status === "partial") && <p className="mt-1 text-[11px] text-slate-500">
          {metrics.visual_mode === "clip" ? "CLIP" : "轻量视觉"} · {metrics.dynamic_mode === "videomae" ? `VideoMAE (${metrics.dynamic_clips} 片段)` : "变化特征"} · {metrics.audio_mode === "faster_whisper" ? "Whisper 转写" : metrics.audio_mode === "embedded_subtitles" ? "内嵌字幕" : metrics.audio_mode === "no_audio" ? "无音轨" : "字幕缺失"}
        </p>}
        {uploaded && (status === "ready" || status === "partial") && metrics.visual_structure_version ? <p className="mt-1 text-[11px] text-slate-500">
          {metrics.formula_regions ?? 0} 公式 · {metrics.chart_regions ?? 0} 图表 · {metrics.diagram_regions ?? 0} 示意图 · {metrics.derivation_links ?? 0} 公式前后对照
        </p> : null}
        {uploaded && (status === "ready" || status === "partial") && metrics.visual_structure_version === 2 && <p className="mt-1 text-[11px] text-slate-500">
          专用模型：{metrics.specialist_formula_regions ?? 0} 公式 · {metrics.specialist_chart_regions ?? 0} 图表
        </p>}
        {uploaded && !busy && <button onClick={() => retry.mutate(video.resource_id)} disabled={retry.isPending} className="mt-2 rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600">{status === "unindexed" ? "分析视频" : status === "ready" && metrics.visual_structure_version !== 2 ? "更新公式与图表分析" : "重新分析"}</button>}
        {video.index_error && <p className="mt-1 break-words text-[11px] text-amber-700">{video.index_error}</p>}
        {video.index_warnings?.length ? <details className="mt-1 text-[11px] text-slate-500"><summary>分析缺项</summary>{video.index_warnings.map((warning, i) => <p key={i}>{warning}</p>)}</details> : null}
        {openId === video.resource_id && <VideoPlayer key={video.resource_id} courseId={courseId} resourceId={video.resource_id} title={video.title} src={video.src} startMs={0} endMs={video.duration_ms ?? 0} indexing={busy} />}
      </div>;
    })}
    {retry.isError && <p className="text-[11px] text-red-600">重新分析失败，请稍后重试。</p>}
  </div>;
}
