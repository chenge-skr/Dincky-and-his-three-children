import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { usePrefs } from "../prefs";
import MochiSprite from "./MochiSprite";
import { petSpeak } from "./speech";
import {
  dueReminder,
  greeting,
  onCorrect,
  onWrong,
  onPoke,
  praise,
  respondToHeart,
  restHint,
  type Mood,
} from "./talk";

const POS_KEY = "learning-channel-pet-pos";
const SEEN_KEY = "learning-channel-pet-seen";

type Pos = { x: number; y: number };

function clampPos(p: Pos): Pos {
  // 桌宠尺寸约 92px + 气泡，限制在视口内，避免被拖到屏幕外"消失"
  const maxX = Math.max(0, window.innerWidth - 120);
  const maxY = Math.max(0, window.innerHeight - 160);
  return {
    x: Math.min(Math.max(p.x, -20), maxX),
    y: Math.min(Math.max(p.y, -20), maxY),
  };
}

function loadPos(): Pos {
  try {
    const raw = window.localStorage.getItem(POS_KEY);
    if (raw) {
      const p = JSON.parse(raw) as Pos;
      if (typeof p.x === "number" && typeof p.y === "number" && isFinite(p.x) && isFinite(p.y)) {
        return clampPos(p);
      }
    }
  } catch {
    /* ignore */
  }
  return { x: 24, y: 24 }; // 距右下角的偏移（px）
}

type Tab = "home" | "cards" | "heart" | "focus";

export default function Pet({ inLesson = false, answerFeedback }: { inLesson?: boolean; answerFeedback?: { correct: boolean | null } | null }) {
  const { t, lang, voice, gender } = usePrefs();
  const location = useLocation();
  const match = location.pathname.match(/^\/courses\/(\d+)/);
  const cid = match ? Number(match[1]) : null;

  const [pos, setPos] = useState<Pos>(loadPos);
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("home");
  const [mood, setMood] = useState<Mood>("idle");
  const [bubble, setBubble] = useState<string>(() => greeting(gender, lang));
  const [bubbleOn, setBubbleOn] = useState(true);
  const drag = useRef<{ sx: number; sy: number; ox: number; oy: number; moved: boolean } | null>(null);
  const bubbleTimer = useRef<number | null>(null);

  // 真实数据：只在进入课程时拉取，无课程时保持空闲
  const today = useQuery({
    queryKey: ["today", cid],
    queryFn: () => api.today(cid as number),
    enabled: cid != null,
  });
  const reviews = useQuery({
    queryKey: ["reviews", cid],
    queryFn: () => api.reviews(cid as number),
    enabled: cid != null,
  });
  const mastery = useQuery({
    queryKey: ["mastery", cid],
    queryFn: () => api.mastery(cid as number),
    enabled: cid != null,
  });
  const plan = useQuery({
    queryKey: ["plan", cid],
    queryFn: () => api.plan(cid as number),
    enabled: cid != null,
  });

  const dueCount = reviews.data?.due.length ?? 0;
  const usedMinutes = today.data?.used_minutes ?? 0;
  const dailyMinutes = today.data?.daily_minutes ?? 0;
  const cardsDone = today.data?.cards_done ?? 0;
  const goalReached = dailyMinutes > 0 && usedMinutes >= dailyMinutes;
  const testedDims = useMemo(
    () => Object.values(mastery.data?.dimensions ?? {}).filter((d) => d.tested && d.score != null),
    [mastery.data],
  );

  const say = (text: string, nextMood?: Mood) => {
    if (nextMood) setMood(nextMood);
    setBubble(text);
    setBubbleOn(true);
    petSpeak(text, voice, gender, lang);
    if (bubbleTimer.current) window.clearTimeout(bubbleTimer.current);
    bubbleTimer.current = window.setTimeout(() => setBubbleOn(false), 6000);
  };

  const togglePanel = () => {
    if (!open) say(onPoke(gender, lang), "happy");
    setOpen(!open);
  };

  useEffect(() => () => {
    if (bubbleTimer.current) window.clearTimeout(bubbleTimer.current);
  }, []);

  // 首次进入（每天一次）问候
  useEffect(() => {
    const todayKey = new Date().toISOString().slice(0, 10);
    try {
      if (window.localStorage.getItem(SEEN_KEY) === todayKey) return;
      window.localStorage.setItem(SEEN_KEY, todayKey);
    } catch {
      /* ignore */
    }
    const timer = window.setTimeout(() => say(greeting(gender, lang)), 900);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 窗口尺寸变化时把桌宠拉回视口内（避免缩放窗口后藏到屏幕外）
  useEffect(() => {
    const onResize = () => setPos((p) => clampPos(p));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // 真实数据驱动：目标完成 > 到期复习 >  학습 중 > 空闲
  useEffect(() => {
    if (inLesson && answerFeedback?.correct != null) return;
    if (goalReached) {
      say(praise(gender, lang), "celebrate");
    } else if (dueCount > 0) {
      say(dueReminder(dueCount, gender, lang), "encourage");
    } else if (usedMinutes > 40) {
      say(restHint(gender, lang), "sleepy");
    } else if (cardsDone > 0) {
      say(lang === "en" ? "Keep going, one card at a time!" : "已经学完一些卡片啦，继续保持～", "happy");
    } else if (cid != null) {
      setMood("idle");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [goalReached, dueCount, usedMinutes > 40, cardsDone, cid, inLesson, answerFeedback]);

  // A real answer result is available in the lesson, so never infer correctness from card progress.
  useEffect(() => {
    if (answerFeedback?.correct == null) return;
    say(answerFeedback.correct ? onCorrect(gender, lang) : onWrong(gender, lang), answerFeedback.correct ? "happy" : "encourage");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answerFeedback]);

  // 拖拽
  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    drag.current = { sx: e.clientX, sy: e.clientY, ox: pos.x, oy: pos.y, moved: false };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.sx;
    const dy = e.clientY - d.sy;
    if (Math.abs(dx) + Math.abs(dy) > 4) d.moved = true;
    // 定位基于 right/bottom 偏移，与屏幕坐标方向相反，故取反
    setPos(clampPos({ x: d.ox - dx, y: d.oy - dy }));
  };
  const onPointerUp = () => {
    const d = drag.current;
    drag.current = null;
    try {
      window.localStorage.setItem(POS_KEY, JSON.stringify(pos));
    } catch {
      /* ignore */
    }
    if (d && !d.moved) {
      togglePanel();
    }
  };

  const concepts = (plan.data?.concepts ?? []).filter((c) => c.selected);
  const [cardIndex, setCardIndex] = useState(0);
  const [heartText, setHeartText] = useState("");
  const [heartReply, setHeartReply] = useState("");
  const [focusOn, setFocusOn] = useState(false);
  const [focusLeft, setFocusLeft] = useState(25 * 60);

  // 番茄钟
  useEffect(() => {
    if (!focusOn) return;
    const id = window.setInterval(() => {
      setFocusLeft((v) => {
        if (v <= 1) {
          setFocusOn(false);
          say(praise(gender, lang), "celebrate");
          return 25 * 60;
        }
        return v - 1;
      });
    }, 1000);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusOn]);

  const focusLabel = `${String(Math.floor(focusLeft / 60)).padStart(2, "0")}:${String(focusLeft % 60).padStart(2, "0")}`;
  const progress = dailyMinutes > 0 ? Math.min(100, Math.round((usedMinutes / dailyMinutes) * 100)) : 0;

  const tabs: { key: Tab; label: string }[] = [
    { key: "home", label: t("概览") },
    { key: "cards", label: t("速记卡") },
    { key: "heart", label: t("说心事") },
    { key: "focus", label: t("专注") },
  ];

  return (
    <>
      {inLesson ? (
        <div className="flex min-w-0 items-center gap-3 rounded-2xl border border-slate-200 bg-white px-3 py-2">
          <button type="button" onClick={togglePanel} aria-expanded={open} aria-label={t("墨团书灵")} className="mochi-hit shrink-0 rounded-full">
            <MochiSprite mood={mood} size={48} />
          </button>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium text-slate-800">{t("墨团书灵")}</p>
            <p className="mt-0.5 text-xs leading-5 text-slate-600" role="status">{bubbleOn ? bubble : t("一直陪着你学习")}</p>
          </div>
          <button type="button" onClick={togglePanel} aria-expanded={open} className="shrink-0 rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600 hover:bg-slate-50">
            {t(open ? "收起" : "书灵助手")}
          </button>
        </div>
      ) : <div
        className="fixed z-40 select-none touch-none"
        style={{ right: pos.x, bottom: pos.y }}
      >
        {bubbleOn && (
          <div
            className="mb-2 max-w-[240px] rounded-2xl border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-700 shadow-lg"
            role="status"
          >
            {bubble}
          </div>
        )}
        <div
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          className="mochi-hit flex cursor-grab items-center justify-center rounded-full active:cursor-grabbing"
          title={t("点我说话，拖动我换位置")}
        >
          <MochiSprite mood={mood} size={92} />
        </div>
      </div>}

      {open && (
        <div
          className={inLesson ? "mt-2 w-full rounded-2xl border border-slate-200 bg-white p-4" : "fixed z-50 w-[300px] rounded-2xl border border-slate-200 bg-white p-4 shadow-xl"}
          style={inLesson ? undefined : { right: pos.x, bottom: Math.min(pos.y + 108, Math.max(16, window.innerHeight - 300)) }}
          role="dialog"
          aria-label={t("书灵助手")}
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <MochiSprite mood={mood} size={40} />
              <div>
                <p className="text-sm font-medium text-slate-800">{t("墨团书灵")}</p>
                <p className="text-[11px] text-slate-400">{t("一直陪着你学习")}</p>
              </div>
            </div>
            <button
              onClick={() => setOpen(false)}
              className="text-slate-400 hover:text-slate-700"
              aria-label={t("关闭")}
            >
              ✕
            </button>
          </div>

          <div className="mt-3 grid grid-cols-4 gap-1 rounded-xl bg-slate-100 p-1">
            {tabs.map((tb) => (
              <button
                key={tb.key}
                onClick={() => setTab(tb.key)}
                className={`rounded-lg py-1.5 text-[11px] transition ${
                  tab === tb.key ? "bg-white font-medium text-slate-800 shadow-sm" : "text-slate-500"
                }`}
              >
                {tb.label}
              </button>
            ))}
          </div>

          {tab === "home" && (
            <div className="mt-3 space-y-3 text-xs text-slate-600">
              <div>
                <div className="flex justify-between">
                  <span>{t("今日进度")}</span>
                  <span>{usedMinutes} / {dailyMinutes} {t("分钟")}</span>
                </div>
                <div className="mt-1 h-2 overflow-hidden rounded-full bg-slate-100">
                  <div className="h-full rounded-full bg-blue-600" style={{ width: `${progress}%` }} />
                </div>
              </div>
              <div className="flex justify-between">
                <span>{t("到期复习")}</span>
                <span className={dueCount > 0 ? "text-amber-700" : ""}>{dueCount} {t("题")}</span>
              </div>
              <div className="flex justify-between">
                <span>{t("已测维度")}</span>
                <span>{testedDims.length} {t("维")}</span>
              </div>
              <p className="rounded-lg bg-slate-50 p-2 leading-5 text-slate-500">{bubble}</p>
              {cid != null && dueCount > 0 && (
                <button
                  onClick={() => { window.location.href = `/courses/${cid}/reviews`; }}
                  className="w-full rounded-lg bg-slate-900 py-2 text-white"
                >
                  {t("去复习")}（{dueCount}）
                </button>
              )}
            </div>
          )}

          {tab === "cards" && (
            <div className="mt-3">
              {concepts.length === 0 ? (
                <p className="text-xs text-slate-400">{t("还没有可速记的知识点，先建一门课吧。")}</p>
              ) : (
                <>
                  <p className="text-[11px] text-slate-400">
                    {t("点卡片翻面，回想一下这个知识点。")}
                  </p>
                  <button
                    onClick={() => setCardIndex((i) => (i + 1) % concepts.length)}
                    className="mt-2 flex min-h-[90px] w-full flex-col items-center justify-center rounded-xl border border-slate-200 bg-slate-50 p-3 text-center"
                  >
                    <span className="text-base font-medium text-slate-800">{concepts[cardIndex % concepts.length].name}</span>
                    <span className="mt-1 text-[11px] text-slate-400">
                      {t("想一想它的要点")} · {cardIndex % concepts.length + 1}/{concepts.length}
                    </span>
                  </button>
                  <button
                    onClick={() => setCardIndex((i) => (i + 1) % concepts.length)}
                    className="mt-2 w-full rounded-lg border border-slate-200 py-2 text-xs text-slate-600"
                  >
                    {t("换一个")}
                  </button>
                </>
              )}
            </div>
          )}

          {tab === "heart" && (
            <div className="mt-3">
              <p className="text-[11px] text-slate-400">{t("累了、烦了、学不进去，都可以跟我说。")}</p>
              <div className="mt-2 flex gap-2">
                <input
                  value={heartText}
                  onChange={(e) => setHeartText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && heartText.trim()) {
                      const reply = respondToHeart(heartText.trim(), gender, lang);
                      setHeartReply(reply);
                      say(reply, "encourage");
                      setHeartText("");
                    }
                  }}
                  placeholder={t("说说你现在的感觉…")}
                  className="min-w-0 flex-1 rounded-lg border border-slate-200 px-2 py-2 text-xs outline-none focus:border-blue-500"
                />
                <button
                  onClick={() => {
                    if (!heartText.trim()) return;
                    const reply = respondToHeart(heartText.trim(), gender, lang);
                    setHeartReply(reply);
                    say(reply, "encourage");
                    setHeartText("");
                  }}
                  className="rounded-lg bg-slate-900 px-3 text-xs text-white"
                >
                  {t("发送")}
                </button>
              </div>
              {heartReply && (
                <p className="mt-2 rounded-lg bg-blue-50 p-2 leading-5 text-blue-900">{heartReply}</p>
              )}
            </div>
          )}

          {tab === "focus" && (
            <div className="mt-3 text-center">
              <p className="text-[11px] text-slate-400">{t("我陪你一起专注 25 分钟。")}</p>
              <p className="mt-2 text-3xl font-medium tabular-nums text-slate-800">{focusLabel}</p>
              <button
                onClick={() => setFocusOn((v) => !v)}
                className="mt-3 w-full rounded-lg bg-slate-900 py-2 text-xs text-white"
              >
                {focusOn ? t("暂停") : t("开始专注")}
              </button>
              {focusOn && <MochiSprite mood="thinking" size={56} />}
            </div>
          )}
        </div>
      )}
    </>
  );
}
