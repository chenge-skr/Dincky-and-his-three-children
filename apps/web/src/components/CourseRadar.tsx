import type { Dimension } from "../api/types";
import { usePrefs } from "../prefs";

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
  const { t } = usePrefs();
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
    <div className="course-radar">
      {realCount === 0 && <p className="course-radar-empty">{t("完成关卡中的独立作答后，这里会出现你的能力轮廓。")}</p>}
      <svg viewBox={`0 0 ${SIZE} ${SIZE}`} className="course-radar-chart" role="img" aria-label={t("课程能力雷达图")}>
          <defs>
            <linearGradient id="radarTerrain" x1="0%" y1="0%" x2="75%" y2="100%">
              <stop stopColor="#a7cfaa" stopOpacity=".86" />
              <stop offset="1" stopColor="#3b8667" stopOpacity=".48" />
            </linearGradient>
            <filter id="radarDepth" x="-40%" y="-40%" width="180%" height="180%">
              <feDropShadow dx="0" dy="9" stdDeviation="7" floodColor="#1a5137" floodOpacity=".22" />
            </filter>
          </defs>
          {rings.map((pts, i) => (
            <polygon key={i} points={pts} fill={i === 3 ? "#f3f8f0" : "none"} stroke={i === 3 ? "#9fbea6" : "#d4dfd1"} strokeWidth={i === 3 ? 1.5 : 1} />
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
                stroke={axis.real ? "#d4dfd1" : "#acb8a9"}
                strokeWidth={1}
                strokeDasharray={axis.real ? undefined : "4 4"}
              />
            );
          })}
          {dataPolygon && (
            <polygon
              points={dataPolygon}
              fill="url(#radarTerrain)"
              stroke="#2d6748"
              strokeWidth={2.5}
              strokeLinejoin="round"
              filter="url(#radarDepth)"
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
                fill="#2d6748"
                stroke="var(--color-white)"
                strokeWidth={1.5}
              />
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
            />
          )}
          {axes.map((axis) => {
            const [x, y] = point(axis.index, total, 1.34);
            return (
              <text
                key={`label-${axis.name}`}
                x={x}
                y={y}
                textAnchor="middle"
                dominantBaseline="middle"
                fontSize={11}
                fontWeight={600}
                fill="#263f30"
              >
                {t(axis.name)}
                <tspan
                  x={x}
                  dy={14}
                  fontSize={10}
                  fill={axis.real ? "#2d6748" : "#78877b"}
                >
                  {axis.real ? `${axis.value} ${t("分")}` : t("暂无数据")}
                </tspan>
              </text>
            );
          })}
        </svg>
        <div className="course-radar-legend">
          {axes.map((axis) => <span key={axis.name} className="analytics-data-tip" tabIndex={0} data-tooltip={`${t(axis.name)}：${axis.real ? `${axis.value} ${t("分")} · ${axis.samples} ${t("次证据")}` : t("暂无作答证据")}`}><i />{t(axis.name)}<strong>{axis.real ? `${axis.value} ${t("分")}` : t("待测")}</strong></span>)}
        </div>
    </div>
  );
}
