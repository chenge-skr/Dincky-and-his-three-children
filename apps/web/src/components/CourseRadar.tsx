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

type Axis = {
  name: string;
  index: number;
  value: number;
  real: boolean;
  samples: number;
};

/**
 * 课程综合能力雷达图（每个课程一张）。
 * - 顶点 = 课程能力维度；
 * - 只使用真实作答证据：后端 mastery 有证据的维度取真实平均分（蓝色实心）；
 * - 无证据维度用灰色虚线轴 + 空心点标「暂无数据」，不参与数据多边形、不计入能力评价；
 * - 不包含任何随机数或估算值。
 */
export default function CourseRadar(props: {
  courseId: number;
  dimensions: Record<string, Dimension>;
}) {
  const { dimensions } = props;

  const axes: Axis[] = Object.entries(dimensions).map(([name, dim], index) => {
    const real = Boolean(dim.tested && dim.score != null);
    return {
      name,
      index,
      value: real ? Math.max(0, Math.min(100, dim.score as number)) : 0,
      real,
      samples: dim.samples ?? 0,
    };
  });

  const total = axes.length || 5;
  const realAxes = axes.filter((a) => a.real);
  const realCount = realAxes.length;
  const missingCount = axes.length - realCount;

  const rings = [0.25, 0.5, 0.75, 1].map((ratio) =>
    Array.from({ length: total }, (_, i) => point(i, total, ratio).join(",")).join(" "),
  );
  // 数据多边形只连接有真实证据的维度；无证据维度不参与，避免被误读成 0 分
  const dataPolygon =
    realAxes.length >= 2
      ? realAxes.map((a) => point(a.index, total, a.value / 100).join(",")).join(" ")
      : null;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-sm font-medium text-slate-700">课程能力雷达</h2>
        <span className="text-[10px] text-slate-400">
          真实 {realCount} 维 · 暂无数据 {missingCount} 维
        </span>
      </div>
      <p className="mt-0.5 text-[11px] leading-5 text-slate-400">
        蓝色为真实作答证据；灰色虚线为暂无数据，不计入能力评价
      </p>
      <div className="mt-2 flex justify-center">
        <svg viewBox={`0 0 ${SIZE} ${SIZE}`} className="w-full max-w-[300px]" role="img" aria-label="课程能力雷达图">
          {rings.map((pts, i) => (
            <polygon key={i} points={pts} fill="none" stroke="var(--color-slate-200)" strokeWidth={1} />
          ))}
          {axes.map((axis) => {
            const [x, y] = point(axis.index, total, 1);
            return (
              <line
                key={`axis-${axis.name}`}
                x1={CENTER}
                y1={CENTER}
                x2={x}
                y2={y}
                stroke={axis.real ? "var(--color-slate-200)" : "var(--color-slate-500)"}
                strokeWidth={1}
                strokeDasharray={axis.real ? undefined : "4 4"}
              />
            );
          })}
          {dataPolygon && (
            <polygon
              points={dataPolygon}
              fill="var(--color-blue-600)"
              fillOpacity={0.18}
              stroke="var(--color-blue-600)"
              strokeWidth={2}
              strokeLinejoin="round"
            />
          )}
          {axes.map((axis) => {
            if (!axis.real) return null;
            const [x, y] = point(axis.index, total, axis.value / 100);
            return (
              <circle
                key={`dot-${axis.name}`}
                cx={x}
                cy={y}
                r={4.5}
                fill="var(--color-blue-600)"
                stroke="var(--color-white)"
                strokeWidth={1.5}
              >
                <title>{`${axis.name}：${axis.value} 分（真实证据 ${axis.samples} 样本）`}</title>
              </circle>
            );
          })}
          {missingCount > 0 && (
            <circle
              cx={CENTER}
              cy={CENTER}
              r={4.5}
              fill="var(--color-white)"
              stroke="var(--color-slate-500)"
              strokeWidth={1.5}
            >
              <title>{`暂无数据：${axes.filter((a) => !a.real).map((a) => a.name).join("、")}`}</title>
            </circle>
          )}
          {axes.map((axis) => {
            const [x, y] = point(axis.index, total, 1.28);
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
                  fill={axis.real ? "var(--color-blue-600)" : "var(--color-slate-500)"}
                >
                  {axis.real ? `${axis.value} 分` : "暂无数据"}
                </tspan>
              </text>
            );
          })}
        </svg>
      </div>
      <p className="mt-1 text-center text-[10px] leading-4 text-slate-400">
        随作答更新：完成关卡后，对应维度会显示真实分数
      </p>
    </section>
  );
}
