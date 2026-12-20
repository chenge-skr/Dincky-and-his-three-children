import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import StudyHeatmap from "../components/StudyHeatmap";
import CourseRadar from "../components/CourseRadar";
import OfflineBanner from "../components/OfflineBanner";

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
  { key: "overview", label: "学习总览", pin: "🏝️" },
  { key: "reviews", label: "错题重练", pin: "🎯" },
  { key: "report", label: "学习报告", pin: "📜" },
  { key: "materials", label: "我的资料", pin: "📚" },
];

export default function Analytics() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();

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
      <MapBackground />

      <OfflineBanner />

      {/* ===== 右侧固定浮窗（不再 sticky，保持浮动不动） ===== */}
      <nav className="analytics-sidenav" aria-label="学情分析区块导航">
        <div className="analytics-sidenav-title">
          <CompassIcon />
          <span>学情地图</span>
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
                <span>{item.label}</span>
              </button>
              {idx < NAV_ITEMS.length - 1 && (
                <span className="analytics-sidenav-connector" aria-hidden />
              )}
            </li>
          ))}
        </ul>
        {/* 课程选择器（下拉切换） */}
        <div className="analytics-sidenav-meta">
          <p className="text-[11px] text-slate-400">当前课程</p>
          <select
            value={id}
            onChange={(e) => navigate(`/courses/${e.target.value}/analytics`)}
            className="mt-1 w-full rounded-md border border-slate-200 bg-white px-2 py-1.5 text-[12px] font-semibold text-slate-800 focus:border-blue-500 focus:outline-none"
          >
            {(courses.data ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.subject}
              </option>
            ))}
          </select>
        </div>
      </nav>

      <main className="analytics-main">
        {/* ===== 区块一：学习总览 ===== */}
        <section id="overview" ref={refs.overview} className="analytics-block analytics-block-blue">
          <BlockHeader
            pin="🏝️"
            title="学习总览"
            sub={
              data
                ? `活跃 ${data.active_days} 天 · 连打卡 ${data.streak_days} 天 · 共 ${data.study_minutes} 分 / ${data.study_cards} 张卡`
                : "你的学习岛屿"
            }
            highlight={active === "overview"}
          />

          {/* 热力图 + 近 7 天柱状图 左右并列 */}
          {data ? (
            <div className="two-col two-col-wide">
              <div className="panel-card panel-card-accent panel-block-blue p-4">
                <p className="panel-label">近 7 天 · 作答 × 时长</p>
                <DailyBars daily={data.daily.slice(-7)} />
              </div>
              <div className="panel-card panel-card-accent panel-block-blue p-4">
                <p className="panel-label">学习时长热力图 · 近 16 周</p>
                <div className="mt-2">
                  {heatDays.length > 0 ? (
                    <StudyHeatmap days={heatDays} weeks={16} />
                  ) : (
                    <EmptyHeatmapHint />
                  )}
                </div>
              </div>
            </div>
          ) : (
            <div className="panel-card panel-card-accent panel-block-blue p-5">
              <p className="panel-label">学习时长热力图 · 近 16 周</p>
              <div className="mt-3">
                <EmptyHeatmapHint />
              </div>
            </div>
          )}

          {/* 迷你可视化指标 4 个 */}
          {data && (
            <div className="vis-grid">
              <MiniDonut
                label="综合正确率"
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
                hint={`${data.attempt_count} 次作答`}
              />
              <MiniRing
                label="今日目标"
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
              <MiniDonut
                label="首答正确率"
                value={
                  data.first_attempt_accuracy != null
                    ? Math.round(data.first_attempt_accuracy * 100)
                    : 0
                }
                tone="emerald"
                hint={`含求助后的首次正确`}
              />
              <MiniDonut
                label="独立正确率"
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
                hint={`${data.independent_questions}/${data.attempted_questions} 题独立作答`}
              />
            </div>
          )}

          {/* 雷达图 + 关卡列表 双列 */}
          {data && (
            <div className="two-col two-col-wide">
              <div className="panel-card panel-block-blue p-5">
                <p className="panel-label">能力画像</p>
                <h3 className="mt-0.5 text-base font-semibold text-slate-900">
                  各维度掌握雷达
                </h3>
                <div className="mt-3 flex justify-center">
                  {mastery.data?.dimensions ? (
                    <CourseRadar
                      courseId={id}
                      dimensions={mastery.data.dimensions}
                    />
                  ) : (
                    <p className="py-10 text-sm text-slate-400">暂无能力画像数据</p>
                  )}
                </div>
              </div>
              <div className="panel-card panel-block-blue p-5">
                <p className="panel-label">关卡进度</p>
                <h3 className="mt-0.5 text-base font-semibold text-slate-900">
                  已完成 {stages.data?.stages.filter((s) => s.status === "done").length ?? 0}/{stages.data?.stages.length ?? 0} 关卡
                </h3>
                <StageList
                  stages={stages.data?.stages ?? []}
                  onOpen={(sid) => navigate(`/courses/${id}/stages/${sid}`)}
                />
              </div>
            </div>
          )}
        </section>

        {/* ===== 区块二：错题重练 ===== */}
        <section id="reviews" ref={refs.reviews} className="analytics-block analytics-block-red">
          <BlockHeader
            pin="🎯"
            title="错题重练"
            sub={`到期 ${reviews.data?.due.length ?? 0} 道 · 已排期 ${reviews.data?.upcoming ?? 0} 道`}
            highlight={active === "reviews"}
          />

          <div className="two-col two-col-wide">
            <div className="panel-card panel-block-red p-5">
              <ReviewDueList
                reviews={reviews.data?.due ?? []}
                totalUpcoming={reviews.data?.upcoming ?? 0}
                onStart={() => navigate(`/courses/${id}/reviews`)}
              />
            </div>
            <div className="panel-card panel-block-red p-5">
              <ErrorCauseChart causes={data?.error_causes ?? []} />
            </div>
          </div>
        </section>

        {/* ===== 区块三：学习报告 ===== */}
        <section id="report" ref={refs.report} className="analytics-block analytics-block-amber">
          <BlockHeader
            pin="📜"
            title="学习报告"
            sub={
              data
                ? `综合 ${Math.round(data.overall ?? 0)} 分 · ${data.passed ? "✅ 已通过" : "⏳ 未达"}`
                : ""
            }
            highlight={active === "report"}
          />

          {data && (
            <>
              <div className="panel-card panel-card-accent panel-block-amber p-6">
                <ScoreHero report={data} />
              </div>
              <div className="panel-card panel-block-amber p-5 mt-5">
                <ConceptRows concepts={data.concepts.slice(0, 20)} />
              </div>
            </>
          )}
        </section>

        {/* ===== 区块四：我的资料 ===== */}
        <section id="materials" ref={refs.materials} className="analytics-block analytics-block-purple">
          <BlockHeader
            pin="📚"
            title="我的资料"
            sub={`${resources.data?.length ?? 0} 份资料 · 预置课包 + 自上传`}
            highlight={active === "materials"}
          />
          <div className="panel-card panel-block-purple p-5">
            <MaterialGrid resources={resources.data ?? []} />
          </div>
        </section>

        <footer className="analytics-footer">
          <p className="text-xs text-slate-400">— 已探索全部区块 🎉 —</p>
        </footer>
      </main>
    </div>
  );
}

/* =========== 地图背景（SVG 升级：更大岛屿 + 波浪 + 路线） =========== */
function MapBackground() {
  return (
    <svg
      className="analytics-bg"
      viewBox="0 0 1600 1000"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
    >
      <defs>
        <radialGradient id="islandGlow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="rgba(46, 90, 73, 0.2)" />
          <stop offset="100%" stopColor="rgba(46, 90, 73, 0)" />
        </radialGradient>
        <pattern id="wavePat" width="40" height="14" patternUnits="userSpaceOnUse">
          <path d="M0 7 Q10 0 20 7 T40 7" stroke="rgba(91, 139, 115, 0.18)" strokeWidth="1" fill="none" />
        </pattern>
      </defs>

      {/* 海面波纹（淡，只在边缘） */}
      <rect width="1600" height="1000" fill="url(#wavePat)" opacity="0.5" />

      {/* 左下角大岛屿 */}
      <g opacity="0.9">
        <ellipse cx="180" cy="760" rx="200" ry="110" fill="url(#islandGlow)" />
        <path
          d="M40 760 Q80 690 140 700 Q190 660 260 680 Q320 660 360 720 Q390 780 340 830 Q260 860 160 840 Q60 820 40 760 Z"
          fill="#3d715c"
          opacity="0.18"
          stroke="#2e5a49"
          strokeWidth="1.5"
          strokeLinejoin="round"
        />
        <path
          d="M60 750 Q100 720 150 725 Q200 705 250 720"
          fill="none" stroke="#2e5a49" strokeWidth="1" opacity="0.35"
        />
        {/* 岛上装饰 */}
        <text x="130" y="755" fontSize="22">🌿</text>
        <text x="230" y="780" fontSize="18">🌴</text>
        <text x="170" y="810" fontSize="14" opacity="0.7">⛰️</text>
      </g>

      {/* 右上角小岛 */}
      <g opacity="0.8">
        <ellipse cx="1460" cy="140" rx="140" ry="70" fill="url(#islandGlow)" />
        <path
          d="M1360 140 Q1400 90 1450 100 Q1500 85 1540 130 Q1560 170 1520 185 Q1450 195 1390 175 Q1360 160 1360 140 Z"
          fill="#3d715c"
          opacity="0.15"
          stroke="#2e5a49"
          strokeWidth="1.2"
          strokeLinejoin="round"
        />
        <text x="1430" y="150" fontSize="14">⛰️</text>
        <text x="1470" y="170" fontSize="12" opacity="0.7">🌴</text>
      </g>

      {/* 中央小岛屿（锚点罗盘） */}
      <g opacity="0.5">
        <circle cx="800" cy="180" r="40" fill="url(#islandGlow)" />
        <circle cx="800" cy="180" r="28" fill="#2e5a49" opacity="0.12" stroke="#2e5a49" strokeWidth="1" />
      </g>

      {/* 罗盘水印（中央，更清楚） */}
      <g opacity="0.1" transform="translate(800, 500)">
        <circle r="180" fill="none" stroke="#1b372d" strokeWidth="1.5" />
        <circle r="130" fill="none" stroke="#1b372d" strokeWidth="1" />
        <circle r="80" fill="none" stroke="#1b372d" strokeWidth="0.8" />
        <circle r="30" fill="none" stroke="#1b372d" strokeWidth="0.6" />
        <text y="-185" textAnchor="middle" fill="#1b372d" fontSize="18" fontWeight="700">N</text>
        <text y="205" textAnchor="middle" fill="#1b372d" fontSize="14">S</text>
        <text x="-195" y="5" textAnchor="middle" fill="#1b372d" fontSize="14">W</text>
        <text x="195" y="5" textAnchor="middle" fill="#1b372d" fontSize="14">E</text>
        {/* 罗盘指针 */}
        <polygon points="0,-165 12,0 0,165 -12,0" fill="#3d715c" opacity="0.35" />
        <circle r="5" fill="#1b372d" />
      </g>

      {/* 虚线航行路线（左上岛 → 中央 → 右上岛） */}
      <path
        d="M 260 700 Q 500 400 750 200 Q 1000 100 1380 130"
        stroke="#2e5a49"
        strokeWidth="1.5"
        strokeDasharray="6 8"
        fill="none"
        opacity="0.25"
      />
      <path
        d="M 260 700 Q 500 400 750 200"
        stroke="#5b8b73"
        strokeWidth="2"
        strokeDasharray="2 10"
        fill="none"
        opacity="0.4"
      />
    </svg>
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
  return (
    <div className={`block-header ${highlight ? "block-header-active" : ""}`}>
      <div className="block-header-pin">{pin}</div>
      <div className="block-header-line">
        <span className="block-header-dot" />
        <span className="block-header-dot" />
        <span className="block-header-dot" />
      </div>
      <div className="block-header-text">
        <h2 className="block-header-title">{title}</h2>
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

/* =========== 迷你可视化指标 =========== */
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
  const toneColor = { emerald: "#2e7d52", blue: "#3d715c", red: "#dc2626", amber: "#d97706" }[tone];
  const R = 26;
  const C = 2 * Math.PI * R;
  const offset = C - (Math.min(100, value) / 100) * C;
  return (
    <div className="panel-card panel-card-compact p-4">
      <p className="panel-label">{label}</p>
      <div className="mt-3 flex items-center gap-3">
        <svg viewBox="0 0 64 64" className="h-[64px] w-[64px] shrink-0">
          <circle cx="32" cy="32" r={R} fill="none" stroke="#e2e5e8" strokeWidth="6" />
          <circle
            cx="32" cy="32" r={R}
            fill="none"
            stroke={toneColor}
            strokeWidth="6"
            strokeLinecap="round"
            strokeDasharray={C}
            strokeDashoffset={offset}
            transform="rotate(-90 32 32)"
            style={{ transition: "stroke-dashoffset 0.8s ease-out" }}
          />
        </svg>
        <div className="min-w-0">
          <p className="text-2xl font-bold tracking-tight text-slate-900">
            {value}
            <span className="ml-0.5 text-sm font-medium text-slate-500">{unit}</span>
          </p>
          {hint && <p className="text-[11px] text-slate-500">{hint}</p>}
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
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0;
  const toneColor = { emerald: "#2e7d52", blue: "#3d715c", red: "#dc2626", amber: "#d97706" }[tone];
  const R = 26;
  const C = 2 * Math.PI * R;
  const offset = C - (pct / 100) * C;
  return (
    <div className="panel-card panel-card-compact p-4">
      <p className="panel-label">{label}</p>
      <div className="mt-3 flex items-center gap-3">
        <svg viewBox="0 0 64 64" className="h-[64px] w-[64px] shrink-0">
          <circle cx="32" cy="32" r={R} fill="none" stroke="#e2e5e8" strokeWidth="6" />
          <circle
            cx="32" cy="32" r={R}
            fill="none"
            stroke={toneColor}
            strokeWidth="6"
            strokeLinecap="round"
            strokeDasharray={C}
            strokeDashoffset={offset}
            transform="rotate(-90 32 32)"
            style={{ transition: "stroke-dashoffset 0.8s ease-out" }}
          />
        </svg>
        <div className="min-w-0">
          <p className="text-2xl font-bold tracking-tight text-slate-900">
            {value}
            <span className="ml-0.5 text-sm font-medium text-slate-500">/ {max} 分</span>
          </p>
          <p className="text-[11px] text-slate-500">{pct}% 完成</p>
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
  if (stages.length === 0) return <p className="py-10 text-center text-sm text-slate-400">暂无关卡数据</p>;
  const STATUS_TONE: Record<string, { bg: string; text: string; icon: string; label: string }> = {
    done: { bg: "bg-emerald-100", text: "text-emerald-700", icon: "✅", label: "已完成" },
    current: { bg: "bg-blue-100", text: "text-blue-700", icon: "▶️", label: "进行中" },
    open: { bg: "bg-slate-100", text: "text-slate-600", icon: "🔓", label: "可学习" },
  };
  return (
    <ul className="mt-3 space-y-1.5">
      {stages.map((s, i) => {
        const tone = STATUS_TONE[s.status] ?? STATUS_TONE.open;
        const pct = s.total_cards > 0 ? Math.round((s.done_cards / s.total_cards) * 100) : 0;
        return (
          <li key={s.stage_id}>
            <button
              onClick={() => onOpen(s.stage_id)}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-left transition hover:border-blue-300 hover:shadow-sm"
            >
              <div className="flex items-center gap-2">
                <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[11px] font-semibold text-slate-500">
                  {i + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[13px] font-medium text-slate-800">{s.concept_name}</p>
                  <p className="text-[11px] text-slate-400">
                    {s.done_cards}/{s.total_cards} 张卡 · {pct}%
                  </p>
                </div>
                <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold ${tone.bg} ${tone.text}`}>
                  {tone.icon} {tone.label}
                </span>
              </div>
              {s.total_cards > 0 && (
                <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className={`h-full rounded-full transition-all ${
                      s.status === "done" ? "bg-emerald-500" : "bg-blue-500"
                    }`}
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
  if (resources.length === 0) {
    return (
      <div className="empty-state">
        <span className="empty-state-emoji">📚</span>
        <p className="mt-2 text-sm font-medium text-slate-700">还没有资料</p>
        <p className="mt-1 text-[12px] text-slate-400">输入文字资料或上传文件，开始你的学习旅程</p>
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
                {r.kind === "video" ? "视频" : r.kind === "text" ? "文字" : r.kind === "url" ? "链接" : "文件"}
              </span>
              <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                {r.evidences} 条证据
              </span>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

/* =========== 近 7 天 · 作答 × 时长柱状图 =========== */
function DailyBars({ daily }: { daily: { day: string; attempts: number; correct: number; minutes: number; accuracy: number | null }[] }) {
  const maxAttempts = Math.max(1, ...daily.map((d) => d.attempts));
  const maxMinutes = Math.max(1, ...daily.map((d) => d.minutes));
  const weekdays = ["日", "一", "二", "三", "四", "五", "六"];
  if (daily.length === 0) {
    return (
      <div className="py-8 text-center">
        <span className="empty-state-emoji">📊</span>
        <p className="mt-2 text-xs text-slate-400">暂无近 7 天数据</p>
      </div>
    );
  }
  return (
    <div>
      <div className="mb-2 flex items-end justify-between">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">近 7 天 · 作答 × 时长</h3>
        </div>
        <div className="flex gap-2.5 text-[10px] text-slate-500">
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-sm bg-blue-500" /> 作答
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-sm bg-amber-400" /> 时长
          </span>
        </div>
      </div>
      <div className="flex h-[160px] items-end gap-1.5">
        {daily.map((d) => {
          const attH = (d.attempts / maxAttempts) * 100;
          const minH = (d.minutes / maxMinutes) * 100;
          const dow = weekdays[new Date(`${d.day}T00:00:00`).getDay()];
          const accent = d.accuracy != null && d.accuracy >= 0.7 ? "emerald" : d.accuracy != null && d.accuracy >= 0.4 ? "blue" : "amber";
          return (
            <div key={d.day} className="flex flex-1 flex-col items-center gap-1">
              <div className="flex h-[120px] w-full items-end justify-center gap-1">
                <div className={`bar-soft bg-${accent}-500`} style={{ height: `${attH}%` }} title={`作答 ${d.attempts} 次，正确 ${d.correct}`} />
                <div className="bar-soft bg-amber-400" style={{ height: `${minH}%` }} title={`学习 ${d.minutes} 分钟`} />
              </div>
              <span className="text-[10px] text-slate-400">{d.day.slice(5)}</span>
              <span className="text-[10px] font-medium text-slate-600">周{dow}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/* =========== 热力图空状态 =========== */
function EmptyHeatmapHint() {
  return (
    <div className="empty-state empty-state-large">
      <span className="empty-state-emoji" style={{ fontSize: "48px" }}>🗺️</span>
      <p className="mt-3 text-base font-medium text-slate-700">
        热力图在你学习后自动点亮
      </p>
      <p className="mt-1 text-xs text-slate-500">
        去"关卡学习"做几道题，这里会出现 16 周 × 7 天的绿色矩阵 —— 越深 = 学得越久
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
  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <div>
          <p className="panel-label">到期复习</p>
          <h3 className="mt-0.5 text-base font-semibold text-slate-900">
            {reviews.length > 0 ? "以下错题到期了，点进去立即作答" : "现在没有到期的错题"}
          </h3>
        </div>
        {reviews.length > 0 && (
          <button onClick={onStart} className="btn-soft btn-soft-primary">
            开始复习（{reviews.length} 题）
          </button>
        )}
      </div>
      {reviews.length === 0 ? (
        <div className="empty-state">
          <span className="empty-state-emoji">🎣</span>
          <p className="mt-2 text-sm font-medium text-slate-700">没有到期的复习题</p>
          <p className="mt-1 text-[12px] text-slate-400">
            {totalUpcoming > 0
              ? `还有 ${totalUpcoming} 道已排期，到期后会出现在这里。`
              : "先去学习关卡，做错的题会自动进入重练。"}
          </p>
        </div>
      ) : (
        <ul className="space-y-2">
          {reviews.slice(0, 8).map((r) => (
            <li key={r.question_id} className="review-card">
              <div className="flex items-start gap-3">
                <span className="mt-0.5 rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-semibold text-red-600">
                  到期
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
              还有 {reviews.length - 8} 道… 点按钮进入完整列表
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

/* =========== 错题原因环形图 =========== */
function ErrorCauseChart({ causes }: { causes: { cause: string; count: number }[] }) {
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
  const palette = ["#3d715c", "#5b8b73", "#8eaaa0", "#b6c9bf", "#b91c1c", "#e8cf7a"];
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
      <p className="panel-label">主要错因</p>
      <h3 className="mt-0.5 text-base font-semibold text-slate-900">错题原因分布</h3>
      {sorted.length === 0 ? (
        <p className="py-10 text-center text-sm text-slate-400">暂无错因数据</p>
      ) : (
        <div className="mt-3 flex items-center gap-4">
          <svg viewBox="0 0 140 140" className="h-[140px] w-[140px] shrink-0">
            {arcs.map((arc) => (
              <path
                key={arc.cause}
                d={describeArc(70, 70, 58, 34, arc.startAngle, arc.endAngle)}
                fill={arc.color}
                stroke="white"
                strokeWidth={2}
              />
            ))}
            <text x="70" y="66" textAnchor="middle" className="fill-slate-900" fontSize="16" fontWeight="700">
              {total}
            </text>
            <text x="70" y="82" textAnchor="middle" className="fill-slate-500" fontSize="10">次</text>
          </svg>
          <ul className="min-w-0 flex-1 space-y-1.5 text-xs">
            {arcs.map((arc) => (
              <li key={arc.cause} className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: arc.color }} />
                <span className="min-w-0 flex-1 truncate text-slate-700">
                  {CAUSE_LABEL[arc.cause] ?? arc.cause}
                </span>
                <span className="font-medium text-slate-900">{arc.count}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/* =========== 分数英雄卡 =========== */
function ScoreHero({
  report,
}: {
  report: { overall: number | null; passed: boolean; goal_type: string; acceptance: string; question_count: number; attempted_questions: number; mastered_questions: number; review_due: number; review_upcoming: number; unresolved_gaps: number; unresolved_gap_names: string[]; missing: string[] };
}) {
  const score = report.overall ?? 0;
  const scorePct = Math.min(100, Math.round(score));
  const R = 70;
  const C = 2 * Math.PI * R;
  const offset = C - (scorePct / 100) * C;
  const tone = report.passed ? "#2e7d52" : "#dc2626";
  return (
    <div className="flex flex-wrap items-center gap-6">
      <div className="relative">
        <svg width="180" height="180" className="-rotate-90">
          <circle cx="90" cy="90" r={R} fill="none" stroke="#e2e5e8" strokeWidth="10" />
          <circle
            cx="90" cy="90" r={R}
            fill="none"
            stroke={tone}
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray={C}
            strokeDashoffset={offset}
            style={{ transition: "stroke-dashoffset 0.8s ease-out" }}
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-[11px] text-slate-500">综合评分</span>
          <span className="text-3xl font-bold tracking-tight text-slate-900">{Math.round(score)}</span>
          <span className={`mt-0.5 rounded-full px-2 py-0.5 text-[10px] font-semibold ${report.passed ? "bg-emerald-50 text-emerald-700" : "bg-red-50 text-red-700"}`}>
            {report.passed ? "✅ 已通过" : "⏳ 未达"}
          </span>
        </div>
      </div>
      <div className="flex-1 min-w-[260px]">
        <p className="panel-label">学习目标</p>
        <h3 className="mt-0.5 text-base font-semibold text-slate-900">{report.goal_type}</h3>
        <p className="mt-1 text-xs text-slate-500">验收标准：{report.acceptance}</p>
        <div className="mt-4 grid grid-cols-2 gap-3">
          <MiniFact label="题目覆盖" value={`${report.attempted_questions}/${report.question_count}`} />
          <MiniFact label="独立首答正确" value={`${report.mastered_questions}`} />
          <MiniFact label="未清缺口" value={`${report.unresolved_gaps}`} />
          <MiniFact label="待复习" value={`${report.review_due + report.review_upcoming}`} />
        </div>
        {(report.unresolved_gap_names.length > 0 || report.missing.length > 0) && (
          <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3">
            <p className="text-[11px] font-semibold text-amber-800">⚠️ 待补漏</p>
            <ul className="mt-1 space-y-0.5 text-[11px] text-amber-900">
              {report.unresolved_gap_names.slice(0, 4).map((n) => <li key={n}>· {n}</li>)}
              {report.missing.slice(0, 4).map((n) => <li key={n}>· {n}</li>)}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}

function MiniFact({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2">
      <p className="text-[10px] text-slate-500">{label}</p>
      <p className="mt-0.5 text-base font-semibold text-slate-900">{value}</p>
    </div>
  );
}

/* =========== 概念掌握排行 =========== */
function ConceptRows({ concepts }: { concepts: { name: string; accuracy: number | null; samples: number }[] }) {
  const sorted = [...concepts].sort((a, b) => {
    const av = a.accuracy ?? -1;
    const bv = b.accuracy ?? -1;
    return bv - av;
  });
  const ACCENT = [
    { bg: "from-emerald-50 to-white", ring: "border-emerald-200", dot: "bg-emerald-500", emoji: "✅", tone: "emerald" },
    { bg: "from-blue-50 to-white", ring: "border-blue-200", dot: "bg-blue-500", emoji: "📘", tone: "blue" },
    { bg: "from-amber-50 to-white", ring: "border-amber-200", dot: "bg-amber-500", emoji: "⚠️", tone: "amber" },
    { bg: "from-purple-50 to-white", ring: "border-purple-200", dot: "bg-purple-500", emoji: "🧠", tone: "purple" },
  ];
  return (
    <>
      <p className="panel-label">知识点掌握</p>
      <h3 className="mt-0.5 text-base font-semibold text-slate-900">
        近期学习的概念（{concepts.length} 个）
      </h3>
      {concepts.length === 0 ? (
        <p className="py-10 text-center text-sm text-slate-400">暂无学习记录</p>
      ) : (
        <ul className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {sorted.map((c) => {
            const pct = c.accuracy != null ? Math.round(c.accuracy * 100) : -1;
            // 按正确率选主题色
            const accent = pct < 0 ? ACCENT[3] : pct >= 80 ? ACCENT[0] : pct >= 50 ? ACCENT[1] : ACCENT[2];
            const toneHex = { emerald: "#10b981", blue: "#3b82f6", amber: "#f59e0b", purple: "#8b5cf6" }[accent.tone];
            // 环形进度
            const R = 18, C = 2 * Math.PI * R;
            const offset = C - (Math.max(0, pct) / 100) * C;
            return (
              <li
                key={c.name}
                className={`concept-card rounded-xl border border-slate-200 bg-gradient-to-br ${accent.bg} p-3 transition hover:-translate-y-0.5 hover:shadow-md`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[13px] font-semibold text-slate-900">{c.name}</p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      <span className={`inline-block h-1.5 w-1.5 rounded-full ${accent.dot} mr-1 align-middle`} />
                      样本 {c.samples} 次
                    </p>
                  </div>
                  <span className="text-xl" aria-hidden="true">{accent.emoji}</span>
                </div>
                {/* 环形正确率 */}
                <div className="mt-2.5 flex items-center gap-2">
                  <svg viewBox="0 0 44 44" className="h-[44px] w-[44px] shrink-0">
                    <circle cx="22" cy="22" r={R} fill="none" stroke="#e2e5e8" strokeWidth="4" />
                    {pct >= 0 && (
                      <circle
                        cx="22" cy="22" r={R}
                        fill="none"
                        stroke={toneHex}
                        strokeWidth="4"
                        strokeLinecap="round"
                        strokeDasharray={C}
                        strokeDashoffset={offset}
                        transform="rotate(-90 22 22)"
                        style={{ transition: "stroke-dashoffset 0.6s ease-out" }}
                      />
                    )}
                  </svg>
                  <div className="min-w-0">
                    <p className="text-[10px] uppercase tracking-wide text-slate-400">正确率</p>
                    <p className="text-lg font-bold leading-tight text-slate-900">
                      {pct < 0 ? "—" : `${pct}%`}
                    </p>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}


