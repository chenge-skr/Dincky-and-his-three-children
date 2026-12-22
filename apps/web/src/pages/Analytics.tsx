import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import StudyHeatmap from "../components/StudyHeatmap";
import CourseRadar from "../components/CourseRadar";
import OfflineBanner from "../components/OfflineBanner";
import { markdown } from "./Report";
import { usePrefs } from "../prefs";
import { CopyButton, DownloadRing, PrintButton } from "../components/ActionButtons";
import "./AnalyticsTheme.css";

/**
 * 学情分析 · 地图感仪表盘
 *
 * 不做完整冒险岛包装（避免牺牲实用性），而是用地图元素做装饰：
 *  - 页面大背景：SVG 岛屿轮廓 + 海浪 + 罗盘
 *  - 三个区块用"地图路线节点"连起来（罗盘 → 🏝️ → 🎯 → 📜）
 *  - 所有数据用图表展示（砍掉纯数字 KPI 卡）
 *  - 热力图放大到 10 周 × 7 天，占满整块宽度
 *
 * 左侧导航条：粘性固定 + 毛玻璃 + 罗盘图标 + emoji
 */

type NavKey = "overview" | "reviews" | "report" | "materials";

const NAV_ITEMS: { key: NavKey; label: string; pin: string }[] = [
  { key: "overview", label: "学习足迹", pin: "🏝️" },
  { key: "reviews", label: "错题重练", pin: "🎯" },
  { key: "report", label: "学习报告", pin: "📜" },
  { key: "materials", label: "我的资料", pin: "📚" },
];

export default function Analytics() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const { t } = usePrefs();

  const report = useQuery({ queryKey: ["report", id], queryFn: () => api.report(id) });
  const mastery = useQuery({ queryKey: ["mastery", id], queryFn: () => api.mastery(id) });
  const reviews = useQuery({ queryKey: ["reviews", id], queryFn: () => api.reviews(id) });
  const today = useQuery({ queryKey: ["today", id], queryFn: () => api.today(id) });
  const stages = useQuery({ queryKey: ["stages", id], queryFn: () => api.stages(id) });
  const resources = useQuery({ queryKey: ["resources", id], queryFn: () => api.resources(id) });
  const courses = useQuery<import("../api/types").Course[]>({
    queryKey: ["courses"],
    queryFn: () => api.courses(),
  });

  const refs = {
    overview: useRef<HTMLElement | null>(null),
    reviews: useRef<HTMLElement | null>(null),
    report: useRef<HTMLElement | null>(null),
    materials: useRef<HTMLElement | null>(null),
  };
  const [active, setActive] = useState<NavKey>("overview");
  const [courseMenuOpen, setCourseMenuOpen] = useState(false);
  const openTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const clearCourseTimers = () => {
    if (openTimer.current) clearTimeout(openTimer.current);
    if (closeTimer.current) clearTimeout(closeTimer.current);
  };
  useEffect(() => () => clearCourseTimers(), []);

  useEffect(() => {
    const io = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio);
        if (visible[0]) {
          const id = visible[0].target.id as NavKey;
          if (id === "overview" || id === "reviews" || id === "report" || id === "materials") setActive(id);
        }
      },
      { rootMargin: "-35% 0px -55% 0px", threshold: [0, 0.25, 0.5, 0.75, 1] },
    );
    for (const k of Object.keys(refs) as NavKey[]) {
      if (refs[k].current) io.observe(refs[k].current);
    }
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    const blocks = (Object.keys(refs) as NavKey[])
      .map((key) => refs[key].current)
      .filter((block): block is HTMLElement => block !== null);
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || !('IntersectionObserver' in window)) return;
    blocks.forEach((block) => block.classList.add("reveal-pending"));
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add("is-revealed");
        observer.unobserve(entry.target);
      });
    }, { threshold: 0.15 });
    blocks.forEach((block) => observer.observe(block));
    return () => {
      observer.disconnect();
      blocks.forEach((block) => block.classList.remove("reveal-pending", "is-revealed"));
    };
  }, []);

  const scrollTo = (key: NavKey) => {
    refs[key].current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const data = report.data;
  const heatDays = useMemo(
    () => data?.daily?.map((d) => ({ day: d.day, minutes: d.minutes })) ?? [],
    [data],
  );

  // 热力图 + 柱状图并列 —— 如果热力图数据不够就单独渲染
    
  return (
    <div className="analytics-root">

      <OfflineBanner />

      {/* ===== 右侧固定浮窗（不再 sticky，保持浮动不动） ===== */}
      <nav className="analytics-sidenav" aria-label={t("学情分析区块导航")}>
        <div className="analytics-sidenav-title">
          <CompassIcon />
          <span>{t("学情地图")}</span>
        </div>
        <ul className="analytics-sidenav-list">
          {NAV_ITEMS.map((item, idx) => (
            <li key={item.key}>
              <button
                type="button"
                onClick={() => scrollTo(item.key)}
                className={`analytics-sidenav-item ${active === item.key ? "is-active" : ""}`}
              >
                <span className="analytics-sidenav-emoji" aria-hidden="true">
                  {item.pin}
                </span>
                <span>{t(item.label)}</span>
              </button>
              {idx < NAV_ITEMS.length - 1 && (
                <span className="analytics-sidenav-connector" aria-hidden />
              )}
            </li>
          ))}
        </ul>
        {/* 课程选择器（下拉切换） */}
        <div className="analytics-sidenav-meta" onMouseEnter={() => {
          clearCourseTimers();
          openTimer.current = setTimeout(() => setCourseMenuOpen(true), 120);
        }} onMouseLeave={() => {
          clearCourseTimers();
          closeTimer.current = setTimeout(() => setCourseMenuOpen(false), 300);
        }} onKeyDown={(event) => { if (event.key === "Escape") setCourseMenuOpen(false); }}>
          <p className="text-[11px] text-slate-400">{t("当前课程")}</p>
          <button type="button" className="analytics-course-trigger" aria-expanded={courseMenuOpen} aria-haspopup="listbox" onClick={() => { clearCourseTimers(); setCourseMenuOpen((value) => !value); }} onFocus={() => { clearCourseTimers(); setCourseMenuOpen(true); }}>
            <span>{courses.data?.find((course) => course.id === id)?.subject ?? t("选择课程")}</span><span aria-hidden="true">⌄</span>
          </button>
          <div className={`analytics-course-menu ${courseMenuOpen ? "is-open" : ""}`} role="listbox" aria-label={t("切换课程")}>
            {(courses.data ?? []).map((course) => <button key={course.id} type="button" role="option" aria-selected={course.id === id} onClick={() => { setCourseMenuOpen(false); navigate(`/courses/${course.id}/analytics`); }}>{course.subject}</button>)}
          </div>
        </div>
      </nav>

      <main className="analytics-main">
        <header className="analytics-intro">
          <div>
            <h1>{t("学情地图")}</h1>
          </div>
          <div className="analytics-journey" aria-label={t("学习旅程概况")}>
            <div><span className="analytics-journey-mark" aria-hidden="true" /><small>{t("探索记录")}</small><strong>{data ? `${data.active_days} ${t("天")}` : t("待记录")}</strong><span>{t("已学习")} {data?.study_minutes ?? 0} {t("分钟")}</span></div>
            <button type="button" className="analytics-journey-stop" onClick={() => document.getElementById("stage-progress")?.scrollIntoView({ behavior: "smooth", block: "center" })}><span className="analytics-journey-mark" aria-hidden="true" /><small>{t("关卡进度")}</small><strong>{stages.data ? `${stages.data.stages.filter((stage) => stage.status === "done").length}/${stages.data.stages.length}` : "0/0"}</strong><span>{t("点击关卡继续探索")}</span></button>
          </div>
          <nav className="analytics-top-links" aria-label={t("主页面")}>
            <button type="button" onClick={() => navigate("/")}><span aria-hidden="true">⌂</span> {t("首页")}</button>
            <button type="button" onClick={() => navigate(`/courses/${id}`)}><span aria-hidden="true">▤</span> {t("学习总览")}</button>
          </nav>
        </header>
        {/* ===== 区块一：学习总览 ===== */}
        <section id="overview" ref={refs.overview} className="analytics-block analytics-block-blue">
          <BlockHeader
            pin="🏝️"
            title="学习足迹"
            sub={
              data
                ? `${t("活跃")} ${data.active_days} ${t("天")} · ${t("连打卡")} ${data.streak_days} ${t("天")} · ${t("共")} ${data.study_minutes} ${t("分钟")} / ${data.study_cards} ${t("张卡")}`
                : t("你的学习岛屿")
            }
            highlight={active === "overview"}
          />

          {/* 热力图 + 近 7 天柱状图 同一行（左右并列，宽度一致） */}
          {data ? (
            <div className="two-col two-col-wide">
              <div className="panel-card analytics-chart-panel panel-card-accent panel-block-blue p-4">
                {heatDays.length > 0 ? (
                  <StudyHeatmap days={heatDays} weeks={16} />
                ) : (
                  <EmptyHeatmapHint />
                )}
              </div>
              <div className="panel-card analytics-chart-panel panel-block-blue p-4">
                <DailyBars daily={data.daily.slice(-7)} />
              </div>
            </div>
          ) : (
            <div className="panel-card panel-card-accent panel-block-blue p-5">
              <EmptyHeatmapHint />
            </div>
          )}

          {/* 迷你可视化指标 4 个 */}
          {data && (
            <div className="vis-grid">
              <MiniDonut
                label={t("综合正确率")}
                value={
                  data.attempt_accuracy != null
                    ? Math.round(data.attempt_accuracy * 100)
                    : 0
                }
                tone={
                  data.attempt_accuracy != null && data.attempt_accuracy >= 0.7
                    ? "emerald"
                    : data.attempt_accuracy != null && data.attempt_accuracy >= 0.4
                      ? "blue"
                      : "red"
                }
                hint={`${data.attempt_count} ${t("次作答")}`}
              />
              <MiniRing
                label={t("今日目标")}
                value={today.data ? today.data.used_minutes : 0}
                max={today.data?.daily_minutes ?? 1}
                tone={
                  today.data && today.data.exhausted
                    ? "emerald"
                    : today.data && today.data.used_minutes > today.data.daily_minutes * 0.5
                      ? "amber"
                      : "blue"
                }
              />
              <MiniGauge
                label={t("题目难度系数")}
                value={(() => {
                  const fa = data.first_attempt_accuracy ?? 0;
                  const ia = data.independent_accuracy ?? 0;
                  // 首答与独立正确率差值越大 = 题目越难
                  return Math.round(Math.max(0, Math.min(1, fa - ia)) * 100);
                })()}
                tone="violet"
                hint={t("求助占比")}
              />
              <MiniDonut
                label={t("独立正确率")}
                value={
                  data.independent_accuracy != null
                    ? Math.round(data.independent_accuracy * 100)
                    : 0
                }
                tone={
                  data.independent_accuracy != null && data.independent_accuracy >= (data.first_attempt_accuracy ?? 0)
                    ? "emerald"
                    : "amber"
                }
                hint={`${data.independent_questions}/${data.attempted_questions} ${t("题独立作答")}`}
              />
            </div>
          )}

          {/* 课程能力雷达 + 关卡进度 等长双列 */}
          {data && (
            <div className="two-col analytics-progress-grid items-stretch">
              {/* 雷达图：纯容器，无 panel-card，CourseRadar 组件自身已干净 */}
              <div className="panel-card analytics-chart-panel panel-block-blue analytics-progress-panel p-5 flex flex-col min-h-[300px]">
                <h3 className="analytics-card-heading">{t("课程能力雷达")}</h3>
                <div className="flex-1 flex items-center justify-center min-h-0">
                  {mastery.data?.dimensions ? (
                    <CourseRadar courseId={id} dimensions={mastery.data.dimensions} />
                  ) : (
                    <div className="empty-state">
                      <span className="empty-state-emoji">🧠</span>
                      <p className="mt-2 text-sm text-slate-500">{t("答题后自动生成能力画像")}</p>
                    </div>
                  )}
                </div>
              </div>
              <div id="stage-progress" className="panel-card panel-block-blue analytics-progress-panel p-5 flex flex-col min-h-[300px]">
                <div className="flex items-baseline gap-2 mb-2 shrink-0">
                  <h3 className="analytics-card-heading">
                    {t("关卡进度")} · {stages.data?.stages.filter((s) => s.status === "done").length ?? 0}/{stages.data?.stages.length ?? 0}
                  </h3>
                </div>
                <div className="flex-1 min-h-0">
                  <StageList
                    stages={stages.data?.stages ?? []}
                    onOpen={(sid) => navigate(`/courses/${id}/stage/${sid}`)}
                  />
                </div>
              </div>
            </div>
          )}
        </section>

        {/* ===== 区块二：错题重练 ===== */}
        <section id="reviews" ref={refs.reviews} className="analytics-block analytics-block-red">
          <BlockHeader
            pin="🎯"
            title="错题重练"
            sub={`${t("到期")} ${reviews.data?.due.length ?? 0} ${t("道")} · ${t("已排期")} ${reviews.data?.upcoming ?? 0} ${t("道")}`}
            highlight={active === "reviews"}
          />

          <div className="two-col two-col-wide">
              <div className="panel-card analytics-chart-panel panel-block-red p-5">
              <ReviewDueList
                reviews={reviews.data?.due ?? []}
                totalUpcoming={reviews.data?.upcoming ?? 0}
                onStart={() => navigate(`/courses/${id}/reviews`)}
              />
            </div>
            <div className="panel-card analytics-chart-panel panel-block-red p-5">
              <ErrorCauseChart causes={data?.error_causes ?? []} />
            </div>
          </div>
        </section>

        {/* ===== 区块三：学习报告 ===== */}
        <section id="report" ref={refs.report} className="analytics-block analytics-block-amber">
          <div className="analytics-report-heading-row">
            <BlockHeader
              pin="📜"
              title="学习报告"
              sub={t(data?.passed ? "已通关 · 查看本次学习成果" : "闯关中 · 完成练习后逐步解锁报告")}
              highlight={active === "report"}
            />
            {data && <div className="analytics-report-buttons">
              <CopyButton text={markdown(data)} label={t("复制报告")} copied={t("已复制")} failed={t("复制失败")} />
              <DownloadRing content={markdown(data)} filename={`${data.subject}-${t("学习报告")}.md`} label={t("下载 Markdown")} complete={t("下载完成")} canceled={t("已取消下载")} />
              <PrintButton label={t("打印 / 保存 PDF")} complete={t("打印已准备")} canceled={t("取消打印")} />
            </div>}
          </div>

          {data && <>
            <div className="analytics-report-section"><ScoreHero report={data} /></div>
            <div className="analytics-report-section"><ConceptRows concepts={data.concepts.slice(0, 20)} /></div>
          </>}
        </section>

        {/* ===== 区块四：我的资料 ===== */}
        <section id="materials" ref={refs.materials} className="analytics-block analytics-block-purple">
          <BlockHeader
            pin="📚"
            title="我的资料"
            sub={`${resources.data?.length ?? 0} ${t("份资料")}`}
            highlight={active === "materials"}
          />
          <div className="panel-card panel-block-purple p-5">
            <MaterialGrid resources={resources.data ?? []} />
          </div>
        </section>

        <footer className="analytics-footer">
          <p className="text-xs text-slate-500">{t("地图终点 · 回到上方可查看其他区域")}</p>
        </footer>
      </main>
    </div>
  );
}

/* =========== 区块标题（带路线节点） =========== */
function BlockHeader({
  pin,
  title,
  sub,
  highlight,
}: {
  pin: string;
  title: string;
  sub?: string;
  highlight?: boolean;
}) {
  const { t } = usePrefs();
  return (
    <div className={`block-header ${highlight ? "block-header-active" : ""}`}>
      <div className="block-header-pin">{pin}</div>
      <div className="block-header-line">
        <span className="block-header-dot" />
        <span className="block-header-dot" />
        <span className="block-header-dot" />
      </div>
      <div className="block-header-text">
        <h2 className="block-header-title">{t(title)}</h2>
        {sub && <p className="block-header-sub">{sub}</p>}
      </div>
    </div>
  );
}

/* =========== 罗盘 SVG（导航条图标） =========== */
function CompassIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4 shrink-0" aria-hidden="true">
      <circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.6" />
      <polygon points="12,3 13.5,12 12,21 10.5,12" fill="currentColor" opacity="0.5" />
      <polygon points="12,3 13.5,12 12,12" fill="currentColor" />
      <circle cx="12" cy="12" r="1.2" fill="currentColor" />
    </svg>
  );
}

/* =========== 迷你可视化指标（带渐变背景） =========== */
const TONE_THEME: Record<string, { color: string; bg: string; dot: string }> = {
  emerald: { color: "#2e7d52", bg: "from-emerald-50 via-emerald-50/60 to-white", dot: "bg-emerald-500" },
  blue:    { color: "#3d715c", bg: "from-sky-50 via-sky-50/60 to-white", dot: "bg-sky-500" },
  red:     { color: "#dc2626", bg: "from-red-50 via-red-50/60 to-white", dot: "bg-red-500" },
  amber:   { color: "#d97706", bg: "from-amber-50 via-amber-50/60 to-white", dot: "bg-amber-500" },
  violet:  { color: "#7c3aed", bg: "from-violet-50 via-violet-50/60 to-white", dot: "bg-violet-500" },
};

function MiniDonut({
  label,
  value,
  unit = "%",
  hint,
  tone,
}: {
  label: string;
  value: number;
  unit?: string;
  hint?: string;
  tone: "emerald" | "blue" | "red" | "amber";
}) {
  const theme = TONE_THEME[tone];
  const R = 26;
  const C = 2 * Math.PI * R;
  const offset = C - (Math.min(100, value) / 100) * C;
  return (
    <div className={`rounded-xl border border-slate-200 bg-gradient-to-br ${theme.bg} p-4 shadow-sm hover:shadow-md hover:-translate-y-0.5 transition-all analytics-data-tip`} data-tooltip={`${label}：${value}`} tabIndex={0}>
      <p className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-500 uppercase tracking-wide">
        <span className={`inline-block h-1.5 w-1.5 rounded-full ${theme.dot}`} />
        {label}
      </p>
      <div className="mt-3 flex items-center gap-3">
        <svg viewBox="0 0 64 64" className="h-[64px] w-[64px] shrink-0">
          <circle cx="32" cy="32" r={R} fill="none" stroke="#e2e5e8" strokeWidth="6" />
          <circle
            cx="32" cy="32" r={R}
            fill="none"
            stroke={theme.color}
            strokeWidth="6"
            strokeLinecap="round"
            strokeDasharray={C}
            strokeDashoffset={offset}
            transform="rotate(-90 32 32)"
            style={{ transition: "stroke-dashoffset 0.8s ease-out" }}
          />
        </svg>
        <div className="min-w-0">
          <p className="text-2xl font-extrabold tracking-tight text-slate-900">
            {value}
            <span className="ml-0.5 text-sm font-medium text-slate-500">{unit}</span>
          </p>
          {hint && <p className="text-[11px] text-slate-500 mt-0.5">{hint}</p>}
        </div>
      </div>
    </div>
  );
}

function MiniRing({
  label,
  value,
  max,
  tone,
}: {
  label: string;
  value: number;
  max: number;
  tone: "emerald" | "blue" | "red" | "amber";
}) {
  const { t } = usePrefs();
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0;
  const theme = TONE_THEME[tone];
  const R = 26;
  const C = 2 * Math.PI * R;
  const offset = C - (pct / 100) * C;
  return (
    <div className={`rounded-xl border border-slate-200 bg-gradient-to-br ${theme.bg} p-4 shadow-sm hover:shadow-md hover:-translate-y-0.5 transition-all analytics-data-tip`} data-tooltip={`${label}：${value}`} tabIndex={0}>
      <p className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-500 uppercase tracking-wide">
        <span className={`inline-block h-1.5 w-1.5 rounded-full ${theme.dot}`} />
        {label}
      </p>
      <div className="mt-3 flex items-center gap-3">
        <svg viewBox="0 0 64 64" className="h-[64px] w-[64px] shrink-0">
          <circle cx="32" cy="32" r={R} fill="none" stroke="#e2e5e8" strokeWidth="6" />
          <circle
            cx="32" cy="32" r={R}
            fill="none"
            stroke={theme.color}
            strokeWidth="6"
            strokeLinecap="round"
            strokeDasharray={C}
            strokeDashoffset={offset}
            transform="rotate(-90 32 32)"
            style={{ transition: "stroke-dashoffset 0.8s ease-out" }}
          />
        </svg>
        <div className="min-w-0">
          <p className="text-2xl font-extrabold tracking-tight text-slate-900">
            {value}
            <span className="ml-0.5 text-sm font-medium text-slate-500">/ {max}</span>
          </p>
          <p className="text-[11px] text-slate-500 mt-0.5">{pct}% {t("完成")}</p>
        </div>
      </div>
    </div>
  );
}

/* =========== 弧形指针温度计（题目难度系数） =========== */
function MiniGauge({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: number;
  hint?: string;
  tone: "emerald" | "blue" | "red" | "amber" | "violet";
}) {
  const theme = TONE_THEME[tone];
  const R = 28;
  const cx = 36, cy = 38;
  // 从 -90° (左) 到 +90° (右) 共 180°
  const pointerAngle = -90 + (Math.min(100, value) / 100) * 180;
  const rad = (pointerAngle * Math.PI) / 180;
  const px = cx + (R - 4) * Math.cos(rad);
  const py = cy + (R - 4) * Math.sin(rad);
  // 渐变色弧 (按难度)
  const color = value < 30 ? "#2e7d52" : value < 60 ? "#d97706" : "#dc2626";
  // 背景弧
  const bgArc = (
    <path
      d={`M ${cx - R} ${cy} A ${R} ${R} 0 0 1 ${cx + R} ${cy}`}
      fill="none"
      stroke="#e2e5e8"
      strokeWidth="6"
      strokeLinecap="round"
    />
  );
  // 进度弧
  const progressArc = (() => {
    const endAngle = -90 + (Math.min(100, value) / 100) * 180;
    const radEnd = (endAngle * Math.PI) / 180;
    const x2 = cx + R * Math.cos(radEnd);
    const y2 = cy + R * Math.sin(radEnd);
    const large = value > 50 ? 1 : 0;
    return (
      <path
        d={`M ${cx - R} ${cy} A ${R} ${R} 0 ${large} 1 ${x2} ${y2}`}
        fill="none"
        stroke={color}
        strokeWidth="6"
        strokeLinecap="round"
        style={{ transition: "d 0.6s ease-out" }}
      />
    );
  })();
  return (
    <div className={`rounded-xl border border-slate-200 bg-gradient-to-br ${theme.bg} p-4 shadow-sm hover:shadow-md hover:-translate-y-0.5 transition-all analytics-data-tip`} data-tooltip={`${label}：${value}`} tabIndex={0}>
      <p className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-500 uppercase tracking-wide">
        <span className={`inline-block h-1.5 w-1.5 rounded-full ${theme.dot}`} />
        {label}
      </p>
      {/* 横向布局：图左 + 数字右 */}
      <div className="mt-2 flex items-center gap-3">
        <svg viewBox="0 0 72 50" className="h-[52px] w-[72px] shrink-0">
          {bgArc}
          {progressArc}
          <line
            x1={cx} y1={cy} x2={px} y2={py}
            stroke={color} strokeWidth="2.5" strokeLinecap="round"
            style={{ transition: "all 0.6s ease-out" }}
          />
          <circle cx={cx} cy={cy} r="3" fill={color} />
          {[0, 25, 50, 75, 100].map((v) => {
            const a = -90 + (v / 100) * 180;
            const r = (a * Math.PI) / 180;
            const x1 = cx + (R + 2) * Math.cos(r);
            const y1 = cy + (R + 2) * Math.sin(r);
            const x2 = cx + (R - 4) * Math.cos(r);
            const y2 = cy + (R - 4) * Math.sin(r);
            return <line key={v} x1={x1} y1={y1} x2={x2} y2={y2} stroke="#cbd5e1" strokeWidth="1" />;
          })}
        </svg>
        <div className="min-w-0">
          <p className="text-2xl font-extrabold text-slate-900">
            {value}<span className="text-sm font-medium text-slate-500">/100</span>
          </p>
          {hint && <p className="text-[10px] text-slate-400">{hint}</p>}
        </div>
      </div>
    </div>
  );
}

/* =========== 关卡列表 =========== */
function StageList({
  stages,
  onOpen,
}: {
  stages: { stage_id: number; concept_name: string; status: string; total_cards: number; done_cards: number }[];
  onOpen: (id: number) => void;
}) {
  const { t } = usePrefs();
  if (stages.length === 0) return <p className="py-10 text-center text-sm text-slate-400">{t("暂无关卡数据")}</p>;
  const STATUS_TONE: Record<string, { bg: string; text: string; icon: string; label: string }> = {
    done: { bg: "bg-emerald-100", text: "text-emerald-700", icon: "✅", label: "已完成" },
    current: { bg: "bg-blue-100", text: "text-blue-700", icon: "▶️", label: "进行中" },
    open: { bg: "bg-slate-100", text: "text-slate-600", icon: "🔓", label: "可学习" },
  };
  return (
    <ul className="analytics-stage-list space-y-1.5 overflow-y-auto pr-1">
      {stages.map((s, i) => {
        const tone = STATUS_TONE[s.status] ?? STATUS_TONE.open;
        const pct = s.total_cards > 0 ? Math.round((s.done_cards / s.total_cards) * 100) : 0;
        return (
          <li key={s.stage_id}>
            <button
              onClick={() => onOpen(s.stage_id)}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-left transition hover:border-blue-300 hover:shadow-sm"
              aria-label={`${t("进入关卡")} ${i + 1}：${s.concept_name}，${t("已完成")} ${s.done_cards}/${s.total_cards} ${t("张卡")}`}
            >
              <div className="flex items-center gap-2">
                <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[11px] font-semibold text-slate-500">
                  {i + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[13px] font-medium text-slate-800">{s.concept_name}</p>
                  <p className="text-[11px] text-slate-400">
                    {s.done_cards}/{s.total_cards} {t("张卡")} · {pct}%
                  </p>
                </div>
                <span className={`analytics-stage-status analytics-stage-status-${s.status === "done" || s.status === "current" ? s.status : "open"}`}>
                  <span className="analytics-stage-status-icon" aria-hidden="true">{s.status === "open" ? "+" : s.status === "done" ? "✓" : "▶"}</span>
                  <span>{t(tone.label)}</span>
                </span>
              </div>
              {s.total_cards > 0 && (
                <div className="analytics-stage-track mt-2" role="progressbar" aria-label={`${s.concept_name} ${t("学习进度")}`} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
                  <div
                    className="analytics-stage-fill"
                    style={{ width: `${pct}%` }}
                  />
                </div>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/* =========== 资料列表 =========== */
function MaterialGrid({
  resources,
}: {
  resources: { id: number; title: string; kind: string; evidences: number; authority?: string | null }[];
}) {
  const { t } = usePrefs();
  if (resources.length === 0) {
    return (
      <div className="empty-state">
        <span className="empty-state-emoji">📚</span>
        <p className="mt-2 text-sm font-medium text-slate-700">{t("还没有资料")}</p>
        <p className="mt-1 text-[12px] text-slate-400">{t("输入文字资料或上传文件，开始你的学习旅程")}</p>
      </div>
    );
  }
  const kindIcon: Record<string, string> = {
    text: "📝",
    video: "🎬",
    file: "📄",
    url: "🔗",
  };
  return (
    <div className="mt-2 grid gap-2 sm:grid-cols-2">
      {resources.map((r) => (
        <div
          key={r.id}
          className="flex items-start gap-3 rounded-lg border border-slate-200 bg-white p-3 transition hover:border-blue-300 hover:shadow-sm"
        >
          <span className="mt-0.5 text-xl">{kindIcon[r.kind] ?? "📄"}</span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-medium text-slate-800">{r.title}</p>
            <div className="mt-1 flex gap-1.5">
              <span className="rounded-full bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                {t(r.kind === "video" ? "视频" : r.kind === "text" ? "文字" : r.kind === "url" ? "链接" : "文件")}
              </span>
              <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                {r.evidences} {t("条证据")}
              </span>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

/* =========== 近 7 天 · 作答 × 时长柱状图 =========== */
function DailyBars({
  daily,
}: {
  daily: { day: string; attempts: number; correct: number; minutes: number; accuracy: number | null }[];
}) {
  const { t, lang } = usePrefs();
  const totalMinutes = daily.reduce((s, d) => s + d.minutes, 0);
  const totalAttempts = daily.reduce((s, d) => s + d.attempts, 0);
  const totalCorrect = daily.reduce((s, d) => s + d.correct, 0);
  const active7d = daily.filter((d) => d.minutes > 0).length;
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  const accuracy7d = totalAttempts > 0 ? Math.round((totalCorrect / totalAttempts) * 100) : 0;

  const maxAttempts = Math.max(1, ...daily.map((d) => d.attempts));
  const maxMinutes = Math.max(1, ...daily.map((d) => d.minutes));
  const weekdays = lang === "en" ? ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] : ["日", "一", "二", "三", "四", "五", "六"];
  if (daily.length === 0) {
    return (
      <div className="py-8 text-center">
        <span className="empty-state-emoji">📊</span>
        <p className="mt-2 text-xs text-slate-400">{t("暂无近 7 天数据")}</p>
      </div>
    );
  }
  return (
    <div>
      {/* 顶部累计统计条 */}
      <div className="analytics-week-summary mb-3 flex items-center gap-3 rounded-lg bg-slate-50 px-4 py-2.5">
        <div className="flex items-center gap-1.5">
          <span className="text-[11px] text-slate-500">{t("近 7 天累计")}</span>
          <span className="text-sm font-bold text-slate-900">
            {totalMinutes >= 60 ? `${hours}h ${mins}` : `${mins}min`}
          </span>
        </div>
        <span className="h-3 w-px bg-slate-200" />
        <div className="flex items-center gap-1.5">
          <span className="text-[11px] text-slate-500">{t("活跃天数")}</span>
          <span className="text-sm font-bold text-slate-900">{active7d}/7</span>
        </div>
        <span className="h-3 w-px bg-slate-200" />
        <div className="flex items-center gap-1.5">
          <span className="text-[11px] text-slate-500">{t("作答")}</span>
          <span className="text-sm font-bold text-slate-900">{totalAttempts}</span>
          <span className="text-[11px] text-slate-500">{t("题")}</span>
        </div>
        <span className="h-3 w-px bg-slate-200" />
        <div className="flex items-center gap-1.5">
          <span className="text-[11px] text-slate-500">{t("正确率")}</span>
          <span className="text-sm font-bold text-slate-900">{accuracy7d}%</span>
        </div>
      </div>

      {/* 图例 */}
      <div className="mb-2 flex gap-3 text-[11px] text-slate-500">
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-emerald-500" /> {t("作答数")}
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-amber-500" /> {t("时长")}
        </span>
      </div>

      {/* 柱状图（坐标标签在最底部） */}
      <div className="analytics-daily-plot">
        <div className="flex items-end gap-2" style={{ height: "110px" }}>
          {daily.map((d) => {
            const attH = (d.attempts / maxAttempts) * 100;
            const minH = (d.minutes / maxMinutes) * 100;
            return (
              <div key={d.day} className="analytics-data-tip flex flex-1 flex-col items-center" data-tooltip={`${d.day}\n${t("作答")} ${d.attempts} · ${t("正确")} ${d.correct}\n${t("学习")} ${d.minutes} ${t("分钟")}`} tabIndex={0}>
                <div className="flex w-full items-end justify-center gap-[3px]" style={{ height: "110px" }}>
                  {/* 作答数 = emerald */}
                  <div className="bar-soft bg-emerald-500" style={{ height: `${attH}%` }} />
                  {/* 时长 = amber */}
                  <div className="bar-soft bg-amber-500" style={{ height: `${minH}%` }} />
                </div>
              </div>
            );
          })}
        </div>
        {/* X 轴日期标签（最底部） */}
        <div className="analytics-daily-axis flex gap-2 border-t border-slate-100">
          {daily.map((d) => {
            const dow = weekdays[new Date(`${d.day}T00:00:00`).getDay()];
            return (
              <div key={d.day} className="flex flex-1 flex-col items-center">
                <span className="text-[10px] text-slate-500 font-medium">{lang === "en" ? dow : `周${dow}`}</span>
                <span className="text-[10px] text-slate-400">{d.day.slice(5)}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/* =========== 热力图空状态 =========== */
function EmptyHeatmapHint() {
  const { t } = usePrefs();
  return (
    <div className="empty-state empty-state-large">
      <span className="empty-state-emoji" style={{ fontSize: "48px" }}>🗺️</span>
      <p className="mt-3 text-base font-medium text-slate-700">
        {t("热力图在你学习后自动点亮")}
      </p>
      <p className="mt-1 text-xs text-slate-500">
        {t("去关卡学习做几道题，这里会出现 16 周 × 7 天的绿色矩阵 —— 越深 = 学得越久")}
      </p>
    </div>
  );
}


/* =========== 错题到期列表 =========== */
function ReviewDueList({
  reviews,
  totalUpcoming,
  onStart,
}: {
  reviews: { question_id: number; concept_name: string; stem: string }[];
  totalUpcoming: number;
  onStart: () => void;
}) {
  const { t } = usePrefs();
  const hasReviews = reviews.length > 0;
  return (
    <div>
      {/* 统一标题（有数据/无数据都显示） */}
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-baseline gap-2">
          <span className="text-lg" aria-hidden="true">🎣</span>
          <h3 className="text-sm font-semibold text-slate-900">
            {t("到期复习")}{hasReviews ? `（${reviews.length} ${t("题")}）` : ""}
          </h3>
        </div>
        {hasReviews && (
          <button onClick={onStart} className="btn-soft btn-soft-primary">
            {t("立即复习")}
          </button>
        )}
      </div>
      {!hasReviews ? (
        <div className="empty-state">
          <span className="empty-state-emoji">📭</span>
          <p className="mt-2 text-sm font-medium text-slate-700">{t("没有到期的错题")}</p>
          <p className="mt-1 text-[12px] text-slate-400">
            {totalUpcoming > 0
              ? `${t("还有")} ${totalUpcoming} ${t("道已排期，到期后会出现在这里。")}`
              : t("先去学习关卡，做错的题会自动进入重练。")}
          </p>
        </div>
      ) : (
        <ul className="space-y-2">
          {reviews.slice(0, 8).map((r) => (
            <li key={r.question_id} className="review-card">
              <div className="flex items-start gap-3">
                <span className="mt-0.5 rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-semibold text-red-600">
                  {t("到期")}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[11px] text-slate-500">{r.concept_name}</p>
                  <p className="mt-0.5 line-clamp-2 text-sm text-slate-800">{r.stem}</p>
                </div>
              </div>
            </li>
          ))}
          {reviews.length > 8 && (
            <li className="pt-1 text-center text-[12px] text-slate-400">
              {t("还有")} {reviews.length - 8} {t("道")}… {t("点按钮进入完整列表")}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

/* =========== 错题原因环形图 =========== */
function ErrorCauseChart({ causes }: { causes: { cause: string; count: number }[] }) {
  const { t } = usePrefs();
  const CAUSE_LABEL: Record<string, string> = {
    confuse_conditional_with_joint: "混淆概率",
    numerator_only: "漏除分母",
    add_instead_of_multiply: "加错乘法",
    only_one_branch: "漏一条分支",
    invalid_option: "无效选项",
    confuse_register_addressing: "寄存器寻址",
    confuse_direct_addressing: "直接寻址",
    confuse_cf_zf: "CF / ZF 混淆",
    confuse_sf_zf: "SF / ZF 混淆",
    confuse_cf_of: "CF / OF 混淆",
    confuse_sf_of: "SF / OF 混淆",
    missed_concept: "遗漏概念",
    misconception: "概念偏差",
    other_reason: "其他",
  };
  const sorted = [...causes].sort((a, b) => b.count - a.count).slice(0, 6);
  const total = sorted.reduce((s, c) => s + c.count, 0) || 1;
  const palette = ["#b91c1c", "#dc2626", "#ea580c", "#d97706", "#3d715c", "#5b8b73"];
  let cumulative = 0;
  const arcs = sorted.map((c, i) => {
    const startAngle = (cumulative / total) * 360;
    cumulative += c.count;
    const endAngle = (cumulative / total) * 360;
    return { cause: c.cause, count: c.count, startAngle, endAngle, color: palette[i] };
  });
  const polarToCartesian = (cx: number, cy: number, r: number, angleDeg: number) => {
    const a = ((angleDeg - 90) * Math.PI) / 180;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
  };
  const describeArc = (cx: number, cy: number, rOuter: number, rInner: number, startAngle: number, endAngle: number) => {
    const [x1, y1] = polarToCartesian(cx, cy, rOuter, endAngle);
    const [x2, y2] = polarToCartesian(cx, cy, rOuter, startAngle);
    const [x3, y3] = polarToCartesian(cx, cy, rInner, startAngle);
    const [x4, y4] = polarToCartesian(cx, cy, rInner, endAngle);
    const largeArc = endAngle - startAngle > 180 ? 1 : 0;
    return [
      `M ${x1} ${y1}`,
      `A ${rOuter} ${rOuter} 0 ${largeArc} 0 ${x2} ${y2}`,
      `L ${x3} ${y3}`,
      `A ${rInner} ${rInner} 0 ${largeArc} 1 ${x4} ${y4}`,
      "Z",
    ].join(" ");
  };
  return (
    <div>
      <div className="flex items-baseline gap-2 mb-3">
        <span className="text-lg" aria-hidden="true">🔍</span>
        <h3 className="text-sm font-semibold text-slate-900">{t("错题原因分布")}</h3>
      </div>
      {sorted.length === 0 ? (
        <div className="empty-state">
          <span className="empty-state-emoji">📉</span>
          <p className="mt-2 text-sm font-medium text-slate-700">{t("还没做错任何题")} 🎉</p>
          <p className="mt-1 text-[12px] text-slate-400">{t("继续保持！")}</p>
        </div>
      ) : (
        <div className="mt-2 flex items-center gap-4">
          <svg viewBox="0 0 160 160" className="h-[160px] w-[160px] shrink-0">
            {arcs.map((arc) => (
              <path
                key={arc.cause}
                d={describeArc(80, 80, 66, 40, arc.startAngle, arc.endAngle)}
                fill={arc.color}
                stroke="white"
                strokeWidth={2}
                opacity="0.92"
              ><title>{`${t(CAUSE_LABEL[arc.cause] ?? arc.cause)}：${arc.count} ${t("次")}，${t("占")} ${Math.round((arc.count / total) * 100)}%`}</title></path>
            ))}
            <circle cx="80" cy="80" r="36" fill="#fef2f2" />
            <text x="80" y="74" textAnchor="middle" className="fill-slate-900" fontSize="22" fontWeight="800">
              {total}
            </text>
            <text x="80" y="92" textAnchor="middle" className="fill-slate-500" fontSize="10">{t("错因次数")}</text>
          </svg>
          <ul className="min-w-0 flex-1 space-y-1.5 text-xs">
            {arcs.map((arc) => (
              <li key={arc.cause} className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: arc.color }} />
                <span className="min-w-0 flex-1 truncate text-slate-700">
                  {t(CAUSE_LABEL[arc.cause] ?? arc.cause)}
                </span>
                <span className="font-semibold text-slate-900">{arc.count}</span>
                <span className="text-slate-400">({Math.round((arc.count / total) * 100)}%)</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/* 学习报告：用结算清单承载数据，避免重复的指标卡。 */
function ScoreHero({ report }: { report: { overall: number | null; passed: boolean; goal_type: string; acceptance: string; question_count: number; attempted_questions: number; mastered_questions: number; review_due: number; review_upcoming: number; unresolved_gaps: number; unresolved_gap_names: string[]; missing: string[] } }) {
  const { t } = usePrefs();
  const [scoreOpen, setScoreOpen] = useState(false);
  const gaps = [...report.unresolved_gap_names, ...report.missing].filter((name) => name.trim().length > 0 && name.trim() !== "-");
  return (
    <div className="analytics-report-summary">
      <div className={`analytics-report-score${scoreOpen ? " is-open" : ""}`}>
        <button type="button" className="analytics-report-target-button" aria-expanded={scoreOpen} aria-label={t(scoreOpen ? "隐藏综合评分" : "查看综合评分")} onClick={() => setScoreOpen((value) => !value)}>
          <img className="analytics-report-target" src={new URL("../assets/target-report.png", import.meta.url).href} alt="" />
          <span className="analytics-target-hint">{t(scoreOpen ? "点击收起" : "点击查看综合评分")}</span>
        </button>
        <div className="analytics-score-reveal" role="status" aria-hidden={!scoreOpen}>
          <svg className="analytics-score-ring" viewBox="0 0 120 120" aria-hidden="true">
            <circle className="analytics-score-ring-track" cx="60" cy="60" r="52" />
            <circle className={`analytics-score-ring-fill${report.overall == null ? " is-empty" : ""}`} cx="60" cy="60" r="52" style={{ strokeDashoffset: scoreOpen ? 327 * (1 - Math.max(0, Math.min(100, report.overall ?? 100)) / 100) : 327 }} />
          </svg>
          <div className="analytics-score-ring-label"><span>{t("综合评分")}</span><strong>{report.overall == null ? "—" : Math.round(report.overall)}</strong>{report.overall == null && <small>{t("暂无评分")}</small>}</div>
        </div>
      </div>
      <div className="analytics-report-content">
        <div className="analytics-report-goal"><span>{t("学习目标")}</span><h3>{t(report.goal_type)}</h3><p>{t("验收标准")}：{report.acceptance}</p></div>
        <dl className="analytics-report-facts">
          <div><dt>{t("题目覆盖")}</dt><dd>{report.attempted_questions}<span> / {report.question_count}</span></dd></div>
          <div><dt>{t("独立首答正确")}</dt><dd>{report.mastered_questions}</dd></div>
          <div><dt>{t("未清缺口")}</dt><dd>{report.unresolved_gaps}</dd></div>
          <div><dt>{t("待复习")}</dt><dd>{report.review_due + report.review_upcoming}</dd></div>
        </dl>
        <div className="analytics-report-coverage" role="progressbar" aria-label={t("题目覆盖进度")} aria-valuenow={report.attempted_questions} aria-valuemin={0} aria-valuemax={report.question_count}><span style={{ width: `${report.question_count > 0 ? (report.attempted_questions / report.question_count) * 100 : 0}%` }} /></div>
        {gaps.length > 0 && <details className="analytics-report-gaps"><summary>{t("待补漏")} <strong>{gaps.length} {t("项")}</strong><span>{t("点击查看")}</span></summary><ul>{gaps.map((name, index) => <li key={`${name}-${index}`}>{name}</li>)}</ul></details>}
      </div>
    </div>
  );
}

function ConceptRows({ concepts }: { concepts: { name: string; accuracy: number | null; samples: number }[] }) {
  const { t } = usePrefs();
  const sorted = [...concepts].sort((a, b) => (b.accuracy ?? -1) - (a.accuracy ?? -1));
  return <div className="analytics-concepts">
    <div className="analytics-concepts-heading"><h3>{t("知识点掌握")}</h3><span>{t("近期学习的概念")} · {concepts.length} {t("个")}</span></div>
    {sorted.length === 0 ? <p className="analytics-concepts-empty">{t("暂无学习记录")}</p> : <ul>{sorted.map((concept) => {
      const percent = concept.accuracy == null ? null : Math.round(concept.accuracy * 100);
      return <li key={concept.name} title={`${concept.name}：${percent == null ? t("暂无正确率") : `${percent}%`}，${concept.samples} ${t("次样本")}`}>
        <span className="analytics-concept-name">{concept.name}</span>
        <span className="analytics-concept-track"><span style={{ width: `${percent ?? 0}%` }} /></span>
        <strong>{percent == null ? t("待测") : `${percent}%`}</strong>
        <small>{concept.samples} {t("次样本")}</small>
      </li>;
    })}</ul>}
  </div>;
}
