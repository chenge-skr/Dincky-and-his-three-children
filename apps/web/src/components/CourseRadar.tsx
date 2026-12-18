import type { Dimension } from "../api/types";

const SIZE = 320;
const CENTER = SIZE / 2;
const RADIUS = 96;

function point(index: number, total: number, ratio: number): [number, number] {
  const angle = (Math.PI * 2 * index) / total - Math.PI / 2;
  return [
    CENTER + Math.cos(angle) * RADIUS * ratio,
    CENTER + Math.sin(angle) * RADIUS * ratio,
  ];
}

// 固定伪随机：同一课程 + 同一维度名 → 同一值（0..1），刷新页面不跳变
function stableUnit(seed: string): number {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i += 1) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) / 4294967296;
}

type Axis = {
  name: string;
  value: number;
  real: boolean;
  samples: number;
};

/**
 * 课程综合能力雷达图（每个课程一张）。
 * - 顶点 = 课程能力维度；
 * - 有独立作答证据的维度用真实分数（0-100，蓝色实心）；
 * - 无证据、难以评估的维度用固定伪随机补齐（琥珀色 + "估"标记），保证演示观感稳定；
 * - 完成关卡产生真实证据后，对应维度会自动从估算切换为真实值。
 */
export default function CourseRadar({
  courseId,
  dimensions,
}: {
  courseId: number;
  dimensions: Record<string, Dimension>;
}) {
  const axes: Axis[] = Object.entries(dimensions).map(([name, dim]) => {
    const real = Boolean(dim.tested && dim.score != null);
    const value = real
      ? Math.max(0, Math.min(100, dim.score as number))
      : Math.round(56 + stableUnit(`${courseId}:${name}`) * 34); // 演示估算落在 56..90
    return { name, value, real, samples: dim.samples ?? 0 };
  });

  const total = axes.length || 5;
  const realCount = axes.filter((a) => a.real).length;
  const estimatedCount = axes.length - realCount;

  const rings = [0.25, 0.5, 0.75, 1].map((ratio) =>
    Array.from({ length: total }, (_, i) => point(i, total, ratio).join(",")).join(" "),
  );
  const dataPolygon = axes
    .map((axis, i) => point(i, total, axis.value / 100).join(","))
    .join(" ");

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-sm font-medium text-slate-700">课程能力雷达</h2>
        <span className="text-[10px] text-slate-400">
          真实 {realCount} 维 · 估算 {estimatedCount} 维
        </span>
      </div>
      <p className="mt-0.5 text-[11px] leading-5 text-slate-400">
        蓝色为真实作答证据，琥珀色「估」为无证据时的演示估算值
      </p>
      <div className="mt-2 flex justify-center">
        <svg viewBox={`0 0 ${SIZE} ${SIZE}`} className="w-full max-w-[300px]" role="img" aria-label="课程能力雷达图">
          {rings.map((pts, i) => (
            <polygon key={i} points={pts} fill="none" stroke="var(--color-slate-200)" strokeWidth={1} />
          ))}
          {axes.map((_, i) => {
            const [x, y] = point(i, total, 1);
            return (
              <line key={i} x1={CENTER} y1={CENTER} x2={x} y2={y} stroke="var(--color-slate-200)" strokeWidth={1} />
            );
          })}
          {axes.length > 0 && (
            <polygon
              points={dataPolygon}
              fill="var(--color-blue-600)"
              fillOpacity={0.18}
              stroke="var(--color-blue-600)"
              strokeWidth={2}
              strokeLinejoin="round"
            />
          )}
          {axes.map((axis, i) => {
            const [x, y] = point(i, total, axis.value / 100);
            return (
              <circle
                key={`dot-${axis.name}`}
                cx={x}
                cy={y}
                r={4.5}
                fill={axis.real ? "var(--color-blue-600)" : "var(--color-amber-700)"}
                stroke="var(--color-white)"
                strokeWidth={1.5}
              >
                <title>{`${axis.name}：${axis.value} 分（${axis.real ? `真实证据 ${axis.samples} 样本` : "演示估算"}）`}</title>
              </circle>
            );
          })}
          {axes.map((axis, i) => {
            const [x, y] = point(i, total, 1.28);
            return (
              <text
                key={`label-${axis.name}`}
                x={x}
                y={y}
                textAnchor="middle"
                dominantBaseline="middle"
                fontSize={11}
                fill="var(--color-slate-700)"
              >
                {axis.name}
                <tspan
                  x={x}
                  dy={14}
                  fontSize={10}
                  fill={axis.real ? "var(--color-blue-600)" : "var(--color-amber-700)"}
                >
                  {axis.value}{axis.real ? " 分" : " · 估"}
                </tspan>
              </text>
            );
          })}
        </svg>
      </div>
      <p className="mt-1 text-center text-[10px] leading-4 text-slate-400">
        随作答更新：完成关卡后，对应维度会自动改为真实证据值
      </p>
    </section>
  );
}
