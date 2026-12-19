import type { Mood } from "./talk";

/** 墨团书灵：一只圆润的墨色小狐狸，用表情和形变表达情绪。 */
export default function MochiSprite({
  mood,
  size = 96,
}: {
  mood: Mood;
  size?: number;
}) {
  const shape: Record<Mood, { sx: number; sy: number; tilt: number }> = {
    idle: { sx: 1, sy: 1, tilt: 0 },
    happy: { sx: 1.04, sy: 0.94, tilt: -2 },
    thinking: { sx: 0.97, sy: 1.02, tilt: 4 },
    encourage: { sx: 1, sy: 1, tilt: 0 },
    celebrate: { sx: 1.06, sy: 0.92, tilt: 0 },
    sleepy: { sx: 1.03, sy: 0.9, tilt: 5 },
  };
  const s = shape[mood];
  const fur = "var(--color-slate-800)";
  const cream = "var(--color-white)";
  const line = "var(--color-slate-950)";
  const blush = "var(--color-blue-300)";
  const spark = "var(--color-amber-700)";

  const eyes = () => {
    if (mood === "sleepy") {
      return (
        <>
          <path d="M31 52 q7 6 14 0" fill="none" stroke={line} strokeWidth="2.2" strokeLinecap="round" />
          <path d="M55 52 q7 6 14 0" fill="none" stroke={line} strokeWidth="2.2" strokeLinecap="round" />
        </>
      );
    }
    if (mood === "happy" || mood === "celebrate") {
      return (
        <>
          <path d="M31 54 q7 -9 14 0" fill="none" stroke={line} strokeWidth="2.4" strokeLinecap="round" />
          <path d="M55 54 q7 -9 14 0" fill="none" stroke={line} strokeWidth="2.4" strokeLinecap="round" />
        </>
      );
    }
    return (
      <>
        <ellipse cx="38" cy="52" rx="7.5" ry="8.5" fill={cream} />
        <ellipse cx="62" cy="52" rx="7.5" ry="8.5" fill={cream} />
        <circle cx={mood === "thinking" ? 40 : 39} cy="53" r="4.2" fill={line} />
        <circle cx="63" cy="53" r="4.2" fill={line} />
        <circle cx="41" cy="50" r="1.7" fill={cream} />
        <circle cx="65" cy="50" r="1.7" fill={cream} />
      </>
    );
  };

  const mouth = () => {
    switch (mood) {
      case "happy":
      case "celebrate":
        return <path d="M43 70 q7 9 14 0 z" fill={line} />;
      case "sleepy":
        return <ellipse cx="50" cy="72" rx="3" ry="2.4" fill={line} />;
      case "thinking":
        return <path d="M45 72 q5 -3 10 0" fill="none" stroke={line} strokeWidth="1.9" strokeLinecap="round" />;
      default:
        return <path d="M50 70 q-4 5 -8 1 M50 70 q4 5 8 1" fill="none" stroke={line} strokeWidth="1.9" strokeLinecap="round" />;
    }
  };

  return (
    <svg
      viewBox="0 0 100 100"
      width={size}
      height={size}
      role="img"
      aria-label={`mood: ${mood}`}
      className="mochi-sprite"
    >
      <g transform={`translate(50 52) scale(${s.sx} ${s.sy}) rotate(${s.tilt}) translate(-50 -52)`}>
        {/* 蓬松大尾巴 */}
        <path d="M70 66 C 94 68, 98 36, 78 30 C 88 44, 84 58, 66 56 Z" fill={fur} />
        <path d="M78 30 C 83 36, 86 44, 85 52 C 80 45, 75 38, 71 35 Z" fill={cream} />
        {/* 尖耳朵 */}
        <path d="M22 34 L17 9 L45 27 Z" fill={fur} />
        <path d="M25 30 L21 15 L38 28 Z" fill={cream} opacity="0.75" />
        <path d="M78 34 L83 9 L55 27 Z" fill={fur} />
        <path d="M75 30 L79 15 L62 28 Z" fill={cream} opacity="0.75" />
        {/* 圆润狐狸头 */}
        <path d="M50 18 C 76 18, 90 36, 88 56 C 87 71, 68 89, 50 92 C 32 89, 13 71, 12 56 C 10 36, 24 18, 50 18 Z" fill={fur} />
        {/* 白色口鼻 */}
        <ellipse cx="50" cy="70" rx="27" ry="18" fill={cream} />
        {/* 腮红 */}
        <circle cx="26" cy="60" r="6" fill={blush} opacity="0.5" />
        <circle cx="74" cy="60" r="6" fill={blush} opacity="0.5" />
        {/* 眼睛 */}
        {eyes()}
        {/* 鼻子 */}
        <path d="M46 65 L54 65 L50 70 Z" fill={line} />
        {/* 嘴 */}
        {mouth()}
        {/* 头顶小书页，呼应"书灵" */}
        <path d="M39 15 Q50 9 61 15 L61 21 Q50 15 39 21 Z" fill={cream} />
        <line x1="50" y1="13" x2="50" y2="19" stroke={fur} strokeWidth="1" opacity="0.6" />
        {/* 庆祝星星 */}
        {mood === "celebrate" && (
          <>
            <path d="M14 26 l2 -5 l2 5 l5 2 l-5 2 l-2 5 l-2 -5 l-5 -2 z" fill={spark} />
            <path d="M86 22 l1.5 -4 l1.5 4 l4 1.5 l-4 1.5 l-1.5 4 l-1.5 -4 l-4 -1.5 z" fill={spark} />
          </>
        )}
        {/* 鼓励闪光 */}
        {mood === "encourage" && (
          <>
            <path d="M20 40 l1.5 -4 l1.5 4 l4 1.5 l-4 1.5 l-1.5 4 l-1.5 -4 l-4 -1.5 z" fill={spark} />
            <path d="M80 40 l1.5 -4 l1.5 4 l4 1.5 l-4 1.5 l-1.5 4 l-1.5 -4 l-4 -1.5 z" fill={spark} />
          </>
        )}
        {/* 困倦 z */}
        {mood === "sleepy" && (
          <>
            <text x="72" y="30" fontSize="11" fill={blush} fontWeight="500">z</text>
            <text x="80" y="22" fontSize="8" fill={blush} fontWeight="500">z</text>
          </>
        )}
      </g>
    </svg>
  );
}
