import { useMemo } from "react";
import { usePrefs } from "../prefs";

/**
 * 学习时长热力图（类似 GitHub contribution graph）
 *
 * 输入：daily 数组，每项 { day: "YYYY-MM-DD", minutes: number }
 * 输出：7 周 × N 列的墨绿渐变网格，按分钟分 7 档。
 */

interface HeatmapDay {
  day: string; // "YYYY-MM-DD"
  minutes: number;
}

interface Props {
  days: HeatmapDay[];
  weeks?: number; // 显示多少周（默认 12 ≈ 3 个月）
}

const LEVELS = [0, 10, 30, 60, 120, 240]; // 分钟阈值
const LEVEL_LABELS = ["无", "1–10 分", "11–30 分", "31–60 分", "1–2 时", "2–4 时", "4 时+"];

function classify(minutes: number): number {
  for (let i = LEVELS.length - 1; i >= 0; i--) {
    if (minutes > LEVELS[i]) return i + 1;
  }
  return 0;
}

const DOW = ["一", "二", "三", "四", "五", "六", "日"];

export default function StudyHeatmap({ days, weeks = 16 }: Props) {
  const { t, lang } = usePrefs();
  // 构建 date → minutes 索引
  const lookup = useMemo(() => {
    const m = new Map<string, number>();
    for (const d of days) m.set(d.day, (m.get(d.day) ?? 0) + d.minutes);
    return m;
  }, [days]);

  // 以今天为锚，向前补足 weeks*7 天，按周分列
  const matrix = useMemo(() => {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    // 对齐到周一
    const anchor = new Date(today);
    anchor.setDate(today.getDate() - ((today.getDay() + 6) % 7) - (weeks - 1) * 7);
    const cols: { date: string; minutes: number; level: number }[][] = [];
    for (let w = 0; w < weeks; w++) {
      const col: { date: string; minutes: number; level: number }[] = [];
      for (let dow = 0; dow < 7; dow++) {
        const d = new Date(anchor);
        d.setDate(anchor.getDate() + w * 7 + dow);
        const key = d.toISOString().slice(0, 10);
        const minutes = lookup.get(key) ?? 0;
        // 未来的日子标记为 null（灰色占位）
        const future = d > today;
        col.push({
          date: key,
          minutes: future ? -1 : minutes,
          level: future ? -1 : classify(minutes),
        });
      }
      cols.push(col);
    }
    return cols;
  }, [lookup, weeks]);

  // 周标签：每月取一个样本显示
  const monthLabels = useMemo(() => {
    const labels: { col: number; text: string }[] = [];
    let lastMonth = -1;
    matrix.forEach((col, idx) => {
      const sampleDay = col.find((d) => d.level >= 0);
      if (!sampleDay) return;
      const m = new Date(sampleDay.date).getMonth();
      if (m !== lastMonth) {
        labels.push({ col: idx, text: `${m + 1}月` });
        lastMonth = m;
      }
    });
    return labels;
  }, [matrix]);

  // 热力图 color 类（Tailwind v4 自定义变量）
  const heatBg = (level: number) => {
    if (level < 0) return "bg-slate-100 dark:bg-slate-200"; // 未来
    const map: Record<number, string> = {
      0: "bg-heat-0",
      1: "bg-heat-1",
      2: "bg-heat-2",
      3: "bg-heat-3",
      4: "bg-heat-4",
      5: "bg-heat-5",
      6: "bg-heat-6",
    };
    return map[level] ?? map[0];
  };

  return (
    <div>
      {/* 轻量标题（单行） */}
      <div className="flex items-baseline gap-2 mb-3">
        <h3 className="text-sm font-semibold text-slate-900">{t("学习时长热力图")} · {weeks} {t("周")}</h3>
      </div>

      {/* 月份标签行 */}
      <div className="relative ml-6 mb-1 h-4">
        {monthLabels.map((l) => (
          <span
            key={l.col}
            className="absolute top-0 text-[10px] text-slate-500"
          style={{ left: `${(l.col / weeks) * 100}%` }}
          >
            {lang === "en" ? new Intl.DateTimeFormat("en", { month: "short" }).format(new Date(2026, Number(l.text.replace("月", "")) - 1, 1)) : l.text}
          </span>
        ))}
      </div>

      <div className="flex w-full">
        {/* 星期标签列 */}
        <div className="mr-2 grid w-8 shrink-0 grid-rows-7 gap-[4px] pr-1 text-[11px] text-slate-500">
          {DOW.map((day, index) => <span key={day} className="flex items-center justify-end">{lang === "en" ? ["M", "T", "W", "T", "F", "S", "S"][index] : day}</span>)}
        </div>

        {/* 热力格矩阵（格子放大到 15px） */}
        <div className="grid flex-1 min-w-0 gap-[4px]" style={{ gridTemplateColumns: `repeat(${weeks}, minmax(0, 1fr))` }}>
          {matrix.map((col, ci) => (
            <div key={ci} className="grid min-w-0 gap-[4px]" style={{ gridTemplateRows: "repeat(7, minmax(0, 1fr))" }}>
              {col.map((cell) => {
                return (
                  <div
                    key={cell.date}
                    data-tooltip={`${cell.date}\n${cell.level < 0 ? t("尚未到来") : `${cell.minutes} ${t("分钟")}`}`}
                    data-tip-label={cell.date}
                    data-tip-value={cell.level < 0 ? t("尚未到来") : `${cell.minutes} ${t("分钟")}`}
                    aria-label={`${cell.date}，${cell.level < 0 ? t("尚未到来") : `${t("学习")} ${cell.minutes} ${t("分钟")}`}`}
                    tabIndex={0}
                    className={`analytics-data-tip aspect-square w-full rounded-[3px] transition-opacity hover:opacity-80 ${heatBg(cell.level)} ${cell.level === 0 && cell.minutes >= 0 ? "ring-1 ring-slate-200" : ""}`}
                  />
                );
              })}
            </div>
          ))}
        </div>
      </div>

      {/* 图例（渐变色块，靠右对齐） */}
      <div className="study-heatmap-legend mt-4 flex items-center justify-end gap-1 text-[10px] text-slate-500">
        {LEVEL_LABELS.map((_label, i) => (
          <div key={i} className={`h-[10px] w-[10px] rounded-[2px] ${heatBg(i)}`} />
        ))}
      </div>
    </div>
  );
}
