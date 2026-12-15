import type { Dimension } from "../api/types";

const SIZE = 260;
const CENTER = SIZE / 2;
const RADIUS = 92;

function point(index: number, total: number, ratio: number) {
  const angle = (Math.PI * 2 * index) / total - Math.PI / 2;
  return [CENTER + Math.cos(angle) * RADIUS * ratio, CENTER + Math.sin(angle) * RADIUS * ratio];
}

export default function Radar({
  dimensions,
  selected,
  onSelect,
}: {
  dimensions: Record<string, Dimension>;
  selected?: string;
  onSelect?: (name: string) => void;
}) {
  const entries = Object.entries(dimensions);
  const total = entries.length || 5;
  const allTested = entries.length > 0 && entries.every(([, dim]) => dim.tested);

  const rings = [1, 0.66, 0.33].map((ratio) =>
    entries
      .map((_, i) => point(i, total, ratio).join(","))
      .join(" "),
  );

  const valuePoints = entries.map(([, dim], i) =>
    point(i, total, dim.score === null ? 0 : dim.score / 100),
  );

  return (
    <svg viewBox={`0 0 ${SIZE} ${SIZE}`} className="w-full max-w-[300px]">
      {rings.map((points, i) => (
        <polygon
          key={i}
          points={points}
          fill="none"
          stroke="#e2e8f0"
          strokeWidth={1}
        />
      ))}
      {entries.map((_, i) => {
        const [x, y] = point(i, total, 1);
        return <line key={i} x1={CENTER} y1={CENTER} x2={x} y2={y} stroke="#e2e8f0" />;
      })}
      {allTested && (
        <polygon
          points={valuePoints.map((p) => p.join(",")).join(" ")}
          fill="rgba(37, 99, 235, 0.16)"
          stroke="#2563eb"
          strokeWidth={2}
        />
      )}
      {entries.map(([name, dim], i) => {
        const [x, y] = point(i, total, 1.22);
        const valueLabel = !dim.tested
          ? "未测"
          : dim.samples === 1
            ? `${dim.score} 暂定`
            : `${dim.score} · 样本${dim.samples}`;
        return (
          <text
            key={name}
            x={x}
            y={y}
            textAnchor="middle"
            dominantBaseline="middle"
            fontSize={11}
            fill={selected === name ? "#1d4ed8" : dim.tested ? "#0f172a" : "#94a3b8"}
            style={{ cursor: onSelect ? "pointer" : "default" }}
            onClick={() => onSelect?.(name)}
          >
            {name}
            <tspan
              x={x}
              dy={13}
              fontSize={10}
              fill={selected === name ? "#1d4ed8" : dim.tested ? "#2563eb" : "#cbd5e1"}
            >
              {valueLabel}
            </tspan>
          </text>
        );
      })}
    </svg>
  );
}

