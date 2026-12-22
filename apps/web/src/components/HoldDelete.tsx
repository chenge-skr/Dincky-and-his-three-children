/* UI Moments (c) 2026 guanmo-ai, MIT License.
 * Adapted from gallery/originals/index.html#hold-confirm.
 * https://github.com/guanmo-ai/ui-moments/blob/main/LICENSE */
import { useEffect, useRef, useState } from "react";
import "./HoldDelete.css";

export default function HoldDelete({ label, hint, onConfirm, disabled }: { label: string; hint: string; onConfirm: () => void; disabled?: boolean }) {
  const [progress, setProgress] = useState(0);
  const [holding, setHolding] = useState(false);
  const [message, setMessage] = useState("");
  const started = useRef(0);
  const frame = useRef<number | null>(null);
  const done = useRef(false);
  const callback = useRef(onConfirm);
  callback.current = onConfirm;
  useEffect(() => () => { if (frame.current != null) cancelAnimationFrame(frame.current); }, []);
  function stop() {
    if (frame.current != null) cancelAnimationFrame(frame.current);
    frame.current = null;
    if (!done.current) setMessage(hint);
    started.current = 0; setHolding(false); setProgress(0);
  }
  function start() {
    if (disabled || started.current || done.current) return;
    started.current = performance.now(); setMessage(""); setHolding(true);
    const tick = () => {
      const amount = Math.min(1, (performance.now() - started.current) / 880);
      setProgress(amount);
      if (amount >= 1) { done.current = true; setHolding(false); callback.current(); stop(); setTimeout(() => { done.current = false; }, 1000); return; }
      frame.current = requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
  }
  return <span className="hold-delete-wrap"><button type="button" className="hold-delete" aria-label={label} title={hint} disabled={disabled} data-holding={holding} data-near={progress > .78} onPointerDown={(event) => { event.preventDefault(); event.currentTarget.setPointerCapture(event.pointerId); start(); }} onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop} onClick={() => { if (!done.current) setMessage(hint); }} onKeyDown={(event) => { if (event.key === " " || event.key === "Enter") { event.preventDefault(); if (!event.repeat) start(); } }} onKeyUp={(event) => { if (event.key === " " || event.key === "Enter") { event.preventDefault(); stop(); } }} onBlur={stop}>
    <span className="hold-delete-fill" style={{ transform: `scaleX(${progress})` }}/><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 5h14M7 5V3.5h6V5m-8 0 .7 12h8.6L15 5M8 8v6m4-6v6"/></svg>
  </button><span className="hold-delete-hint" data-hint={hint} role="status">{message}</span></span>;
}
