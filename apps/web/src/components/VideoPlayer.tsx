import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AskVideoResponse, Citation } from "../api/types";

function mmss(ms: number) {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

const TRACE_LABEL: Record<string, string> = {
  local_audio: "附近口述", local_visual: "课件画面", focused_decode: "暂停点精细回查",
  sparse_anchor_graph: "跨时间知识关联", course_evidence: "其他课程资料", model_requested_expansion: "补充证据", structured_reasoning: "结构化视觉推理",
};
const VISUAL_LABEL: Record<string, string> = { formula: "公式解析", bar_chart: "柱状图解析", line_chart: "折线图解析", chart_table: "专用图表转表", diagram: "示意图解析" };

export default function VideoPlayer({
  courseId,
  resourceId,
  title,
  src,
  startMs,
  endMs,
  indexing = false,
}: {
  courseId: number;
  resourceId: number;
  title: string;
  src?: string;
  startMs: number;
  endMs: number;
  indexing?: boolean;
}) {
  const cues = useQuery({
    queryKey: ["cues", resourceId],
    queryFn: () => api.cues(resourceId),
    refetchInterval: indexing ? 2500 : false,
  });

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const timer = useRef<number | null>(null);
  const [t, setT] = useState(startMs);
  const [playing, setPlaying] = useState(false);
  const [question, setQuestion] = useState("");
  const [aiMode, setAiMode] = useState(false);
  const [answer, setAnswer] = useState<AskVideoResponse | null>(null);
  const health = useQuery({ queryKey: ["health-config"], queryFn: () => api.healthConfig(), staleTime: 60000 });
  const aiAvailable = Boolean(health.data?.deepseek_enabled);
  const [pausedAt, setPausedAt] = useState<number | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [box, setBox] = useState<number[] | null>(null);
  const [preview, setPreview] = useState<Citation | null>(null);
  const [dragStart, setDragStart] = useState<[number, number] | null>(null);
  const [aspect, setAspect] = useState("16 / 9");
  const [mediaDuration, setMediaDuration] = useState(0);

  useEffect(() => {
    if (!indexing) void cues.refetch();
  }, [indexing, resourceId]);

  const hasVideo = Boolean(src);
  const limit = cues.data?.duration_ms || endMs || mediaDuration;

  // 真视频：进度由 video 元素驱动
  useEffect(() => {
    const el = videoRef.current;
    if (!el) return;
    const onTime = () => setT(el.currentTime * 1000);
    el.addEventListener("timeupdate", onTime);
    return () => el.removeEventListener("timeupdate", onTime);
  }, [hasVideo]);

  // 没有视频源时用定时器模拟时间轴
  useEffect(() => {
    if (!playing || hasVideo) return;
    timer.current = window.setInterval(() => {
      setT((prev) => {
        const next = prev + 300;
        if (limit && next >= limit) {
          setPlaying(false);
          return limit;
        }
        return next;
      });
    }, 300);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, [playing, hasVideo, limit]);

  const ask = useMutation({
    mutationFn: () =>
      api.askVideo(courseId, {
        resource_id: resourceId,
        t_ms: Math.round(pausedAt ?? t),
        question: question.trim(),
        explain: aiMode,
        ...(box ? { bbox: box } : {}),
      }),
    onSuccess: (res) => setAnswer(res),
  });

  const currentCue = cues.data?.cues.filter((c) => c.t_start <= t && t < c.t_end).slice(-1)[0];

  const seek = (ms: number) => {
    setT(ms);
    const el = videoRef.current;
    if (el) el.currentTime = ms / 1000;
  };

  const point = (event: React.PointerEvent<HTMLDivElement>): [number, number] => {
    const rect = event.currentTarget.getBoundingClientRect();
    return [Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)), Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))];
  };
  const updateBox = (start: [number, number], end: [number, number]) =>
    setBox([Math.min(start[0], end[0]), Math.min(start[1], end[1]), Math.max(start[0], end[0]), Math.max(start[1], end[1])]);

  const toggle = async () => {
    const el = videoRef.current;
    if (hasVideo && el) {
      if (!el.paused) {
        el.pause();
        setPlaying(false);
        setPausedAt(Math.round(el.currentTime * 1000));
      } else {
        setAnswer(null);
        setPausedAt(null);
        setSelecting(false);
        setBox(null);
        setPreview(null);
        await el.play();
        setPlaying(true);
      }
      return;
    }
    if (playing) {
      setPlaying(false);
      setPausedAt(t);
    } else {
      setAnswer(null);
      setPausedAt(null);
      setPlaying(true);
    }
  };

  return (
    <div className="mt-3">
      <div className="relative overflow-hidden rounded-xl bg-black">
        {hasVideo ? (
          <video
            ref={videoRef}
            src={src}
            playsInline
            preload="metadata"
            className="block w-full"
            style={{ aspectRatio: aspect }}
            onLoadedMetadata={() => {
              const el = videoRef.current;
              if (el && el.videoWidth && el.videoHeight) {
                setAspect(`${el.videoWidth} / ${el.videoHeight}`);
                setMediaDuration(Math.round(el.duration * 1000));
                if (startMs) el.currentTime = startMs / 1000;
              }
            }}
            onPause={() => {
              setPlaying(false);
              const el = videoRef.current;
              if (el) setPausedAt(Math.round(el.currentTime * 1000));
            }}
            onPlay={() => setPlaying(true)}
            onEnded={() => {
              setPlaying(false);
              setPausedAt(limit);
            }}
          />
        ) : (
          <div className="px-4 py-5 text-white">
            <p className="text-[11px] text-slate-400">{title}</p>
            <p className="mt-1 text-2xl font-mono">{mmss(t)}</p>
            <p className="mt-3 min-h-[40px] text-[12px] leading-5 text-slate-200">
              {currentCue ? currentCue.text : "（此处还没有字幕）"}
            </p>
            <p className="mt-2 text-[10px] text-slate-500">示例片段 · 占位画面</p>
          </div>
        )}

        <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent px-3 pb-2 pt-6">
          <p className="text-[12px] leading-5 text-white/90">
            {currentCue ? currentCue.text : "（此处还没有字幕）"}
          </p>
        </div>
        {hasVideo && (selecting || box) && (
          <div className={`absolute inset-0 ${selecting ? "touch-none cursor-crosshair" : "pointer-events-none"}`}
            onPointerDown={(event) => {
              if (!selecting) return;
              event.currentTarget.setPointerCapture(event.pointerId);
              const start = point(event);
              setDragStart(start);
              updateBox(start, start);
            }}
            onPointerMove={(event) => { if (dragStart) updateBox(dragStart, point(event)); }}
            onPointerUp={(event) => {
              if (!dragStart) return;
              const end = point(event);
              if (Math.abs(end[0] - dragStart[0]) < 0.01 || Math.abs(end[1] - dragStart[1]) < 0.01) setBox(null);
              else updateBox(dragStart, end);
              setDragStart(null);
              setSelecting(false);
            }}
            onPointerCancel={() => { setDragStart(null); setSelecting(false); }}>
            {box && <div className="pointer-events-none absolute border-2 border-amber-300 bg-amber-300/15" style={{ left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%` }} />}
          </div>
        )}
      </div>

      <input
        type="range"
        min={startMs}
        max={limit || endMs}
        step={500}
        value={Math.min(t, limit || endMs)}
        onChange={(e) => {
          if (playing) {
            videoRef.current?.pause();
            setPlaying(false);
          }
          seek(Number(e.target.value));
          setPausedAt(Math.round(Number(e.target.value)));
          setBox(null);
          setPreview(null);
        }}
        className="mt-2 w-full accent-blue-600"
      />

      <div className="mt-1 flex items-center gap-2">
        <button
          onClick={toggle}
          className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600"
        >
          {playing ? "暂停" : "播放"}
        </button>
        <button
          onClick={() => {
            videoRef.current?.pause();
            setPlaying(false);
            setPausedAt(Math.round(t));
            setAnswer(null);
            setPreview(null);
          }}
          className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs text-white"
        >
          暂停并提问
        </button>
        {hasVideo && <button onClick={() => {
          videoRef.current?.pause();
          setPlaying(false);
          setPausedAt(Math.round((videoRef.current?.currentTime ?? t / 1000) * 1000));
          setSelecting(true);
          setBox(null);
          setAnswer(null);
          setPreview(null);
        }} className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600">{selecting ? "拖动画面" : "框选提问"}</button>}
        <span className="ml-auto font-mono text-[11px] text-slate-400">{mmss(pausedAt ?? t)}</span>
      </div>

      {pausedAt !== null && !answer && (
        <div className="mt-3 rounded-xl border border-slate-200 p-3">
          {box && <p className="mb-2 text-[11px] text-amber-700">已框选画面区域 <button className="underline" onClick={() => setBox(null)}>清除</button></p>}
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            rows={2}
            placeholder="问这一帧：为什么这两项要加？"
            className="w-full resize-none text-sm outline-none"
          />
          <div className="mt-2 flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setAiMode(false)}
              className={`rounded-full px-2 py-0.5 text-[10px] ${!aiMode ? "bg-slate-900 text-white" : "border border-slate-200 text-slate-500"}`}
            >
              资料原文
            </button>
            <button
              type="button"
              onClick={() => setAiMode(true)}
              disabled={!aiAvailable}
              title={aiAvailable ? "AI 只读取检索到的视频证据并核验引用" : "未配置或未启用模型"}
              className={`rounded-full px-2 py-0.5 text-[10px] disabled:opacity-40 ${aiMode ? "bg-slate-900 text-white" : "border border-slate-200 text-slate-500"}`}
            >
              AI 解读
            </button>
            {!aiAvailable && <span className="text-[10px] text-slate-400">仅资料模式</span>}
          </div>
          <button
            disabled={!question.trim() || ask.isPending}
            onClick={() => ask.mutate()}
            className="mt-2 w-full rounded-lg bg-slate-900 py-2 text-xs text-white disabled:opacity-40"
          >
            {ask.isPending ? "查证据中…" : "提问"}
          </button>
        </div>
      )}

      {answer && (
        <div
          className={`mt-3 rounded-xl border p-3 ${
            answer.declined ? "border-amber-200 bg-amber-50" : "border-slate-200 bg-white"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-slate-400">
              {answer.declined ? "证据不足，已拒答" : `依据 ${answer.citations.length} 条证据`}
            </span>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] text-slate-500">
              {answer.mode === "model" ? "AI 解读 · 引用已核验" : "资料原文"}
            </span>
          </div>
          <p className="mt-2 whitespace-pre-wrap text-[13px] leading-6 text-slate-700">
            {answer.answer}
          </p>
          {answer.citations.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {answer.citations.map((c, i) => (
                <button
                  key={i}
                  onClick={() => {
                    if ((c.kind === "document" || (c.resource_id && c.resource_id !== resourceId)) && c.evidence_id) {
                      window.open(`/courses/${courseId}/evidence/${c.evidence_id}`, "_blank", "noopener,noreferrer");
                    } else if (!c.resource_id || c.resource_id === resourceId) {
                      seek(c.t_start);
                    }
                    setPreview(c);
                  }}
                  className="rounded-md bg-slate-100 px-2 py-1 text-[10px] text-slate-600"
                >
                  [{i + 1}] {c.kind === "document" ? (c.source_title ?? "资料") : `${c.visual_kind ? VISUAL_LABEL[c.visual_kind] ?? "画面解析" : c.kind === "frame" ? "画面" : "字幕"} ${mmss(c.t_start)}`}
                </button>
              ))}
            </div>
          )}
          {preview && <div className="mt-3 rounded-lg bg-slate-50 p-2 text-xs text-slate-600">
            {preview.image_url && <div className="relative mb-2"><img src={preview.image_url} alt="视频原始证据" className="block w-full" />
              {preview.bbox?.length === 4 && <div className="absolute border-2 border-amber-400" style={{ left: `${preview.bbox[0] * 100}%`, top: `${preview.bbox[1] * 100}%`, width: `${(preview.bbox[2] - preview.bbox[0]) * 100}%`, height: `${(preview.bbox[3] - preview.bbox[1]) * 100}%` }} />}</div>}
            {preview.derived && <p className="mb-1 font-medium text-slate-700">{VISUAL_LABEL[preview.visual_kind ?? ""] ?? "算法解析"}</p>}
            {preview.text}
          </div>}
          {answer.trace?.length ? <details className="mt-2 text-[11px] text-slate-500"><summary>证据获取过程</summary>
            {answer.trace.map((item, i) => <p key={i}>{TRACE_LABEL[item.stage] ?? item.stage} · {item.selected ?? 0} 条 · {item.sufficient ? "证据充分" : "需补充"}</p>)}</details> : null}
          <button className="mt-3 rounded-lg border border-slate-200 px-3 py-1.5 text-xs" onClick={() => {
            if (pausedAt !== null) seek(pausedAt);
            setAnswer(null);
            setPreview(null);
            setBox(null);
            setPausedAt(null);
          }}>返回原暂停位置</button>
        </div>
      )}
    </div>
  );
}
