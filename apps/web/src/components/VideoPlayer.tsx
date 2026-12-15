import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AskVideoResponse } from "../api/types";

function mmss(ms: number) {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

export default function VideoPlayer({
  courseId,
  resourceId,
  title,
  src,
  startMs,
  endMs,
}: {
  courseId: number;
  resourceId: number;
  title: string;
  src?: string;
  startMs: number;
  endMs: number;
}) {
  const cues = useQuery({
    queryKey: ["cues", resourceId],
    queryFn: () => api.cues(resourceId),
  });

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const timer = useRef<number | null>(null);
  const [t, setT] = useState(startMs);
  const [playing, setPlaying] = useState(false);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<AskVideoResponse | null>(null);
  const [pausedAt, setPausedAt] = useState<number | null>(null);

  const hasVideo = Boolean(src);
  const limit = cues.data?.duration_ms ?? endMs ?? 0;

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
      }),
    onSuccess: (res) => setAnswer(res),
  });

  const currentCue = cues.data?.cues.filter((c) => c.t_start <= t).slice(-1)[0];

  const seek = (ms: number) => {
    setT(ms);
    setPausedAt(ms);
    const el = videoRef.current;
    if (el) el.currentTime = ms / 1000;
  };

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
            className="aspect-video w-full"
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

        <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent px-3 pb-2 pt-6">
          <p className="text-[12px] leading-5 text-white/90">
            {currentCue ? currentCue.text : "（此处还没有字幕）"}
          </p>
        </div>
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
          }}
          className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs text-white"
        >
          暂停并提问
        </button>
        <span className="ml-auto font-mono text-[11px] text-slate-400">{mmss(pausedAt ?? t)}</span>
      </div>

      {pausedAt !== null && !answer && (
        <div className="mt-3 rounded-xl border border-slate-200 p-3">
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            rows={2}
            placeholder="问这一帧：为什么这两项要加？"
            className="w-full resize-none text-sm outline-none"
          />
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
              {answer.mode === "model" ? "模型回答" : "离线演示回答"}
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
                  onClick={() => seek(c.t_start)}
                  className="rounded-md bg-slate-100 px-2 py-1 text-[10px] text-slate-600"
                >
                  {c.kind === "frame" ? "画面" : "字幕"} {mmss(c.t_start)}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
