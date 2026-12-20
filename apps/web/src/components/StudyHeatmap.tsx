import { useMemo } from "react";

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

const DOW = ["日", "一", "二", "三", "四", "五", "六"];

export default function StudyHeatmap({ days, weeks = 16 }: Props) {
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
    // 对齐到周日
    const anchor = new Date(today);
    anchor.setDate(today.getDate() - today.getDay());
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

  // 最近 7 天的统计
  const recentStats = useMemo(() => {
    const last7 = [];
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    for (let i = 6; i >= 0; i--) {
      const d = new Date(today);
      d.setDate(today.getDate() - i);
      const key = d.toISOString().slice(0, 10);
      last7.push({ date: key, minutes: lookup.get(key) ?? 0 });
    }
    const total = last7.reduce((s, x) => s + x.minutes, 0);
    const activeDays = last7.filter((x) => x.minutes > 0).length;
    return { last7, total, activeDays };
  }, [lookup]);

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
    <div className="panel-card p-5">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="panel-label">学习时长热力图 · {weeks} 周</p>
          <h3 className="mt-0.5 text-base font-semibold text-slate-900">
            按周分布的学习分钟数
          </h3>
        </div>
        <div className="flex gap-4 text-right">
          <div>
            <p className="text-[11px] text-slate-500">近 7 天累计</p>
            <p className="text-lg font-semibold text-slate-900">
              {recentStats.total} 分
              <span className="ml-1 text-xs font-normal text-slate-400">
                ({Math.round(recentStats.total / 60 * 10) / 10} 时)
              </span>
            </p>
          </div>
          <div>
            <p className="text-[11px] text-slate-500">活跃天数</p>
            <p className="text-lg font-semibold text-slate-900">
              {recentStats.activeDays}
              <span className="ml-1 text-xs font-normal text-slate-400">/ 7</span>
            </p>
          </div>
        </div>
      </div>

      {/* 矩阵 */}
      <div className="overflow-x-auto">
        <div className="inline-block min-w-full">
          {/* 月份标签行 */}
          <div className="relative ml-5 mb-1 h-4">
            {monthLabels.map((l) => (
              <span
                key={l.col}
                className="absolute top-0 text-[10px] text-slate-500"
                style={{ left: `${l.col * 13}px` }}
              >
                {l.text}
              </span>
            ))}
          </div>

          <div className="flex">
            {/* 星期标签列 */}
            <div className="mr-1 flex flex-col justify-between py-0.5 pr-1 text-[10px] text-slate-500">
              <span>{DOW[0]}</span>
              <span />
              <span>{DOW[2]}</span>
              <span />
              <span>{DOW[4]}</span>
              <span />
              <span>{DOW[6]}</span>
            </div>

            {/* 热力格矩阵 */}
            <div className="flex gap-[3px]">
              {matrix.map((col, ci) => (
                <div key={ci} className="flex flex-col gap-[3px]">
                  {col.map((cell) => {
                    const tooltip =
                      cell.level < 0
                        ? cell.date
                        : `${cell.date} · ${cell.minutes} 分钟${
                            cell.minutes > 0
                              ? ` · ${Math.round((cell.minutes / 60) * 10) / 10} 时`
                              : ""
                          }`;
                    return (
                      <div
                        key={cell.date}
                        title={tooltip}
                        className={`h-[11px] w-[11px] rounded-[2px] transition-opacity hover:opacity-80 ${heatBg(cell.level)} ${
                          cell.level === 0 && cell.minutes >= 0
                            ? "ring-1 ring-slate-200"
                            : ""
                        }`}
                      />
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* 图例 */}
      <div className="mt-4 flex items-center justify-between text-[10px] text-slate-500">
        <span>少</span>
        <div className="flex items-center gap-1">
          {LEVEL_LABELS.map((_label, i) => (
            <div key={i} className="flex items-center gap-1">
              <div className={`h-[10px] w-[10px] rounded-[2px] ${heatBg(i)}`} />
            </div>
          ))}
        </div>
        <span>多</span>
      </div>
    </div>
  );
}
