/* UI Moments (c) 2026 guanmo-ai, MIT License.
 * Adapted from gallery/originals/index.html#odometer-stepper.
 * https://github.com/guanmo-ai/ui-moments/blob/main/LICENSE */
import { useEffect, useRef, useState } from "react";
import "./OdometerStepper.css";

export default function OdometerStepper({ value, onChange, min, max, step = 1, label, unit, decreaseLabel, increaseLabel }: { value: number; onChange: (value: number) => void; min: number; max: number; step?: number; label: string; unit: string; decreaseLabel: string; increaseLabel: string }) {
  const [previous, setPrevious] = useState(value);
  const [direction, setDirection] = useState(1);
  const last = useRef(value);
  const callback = useRef(onChange);
  const current = useRef(value);
  const repeat = useRef<ReturnType<typeof setTimeout> | null>(null);
  const delay = useRef<ReturnType<typeof setTimeout> | null>(null);
  const held = useRef(false);
  const bumped = useRef(false);
  callback.current = onChange;
  current.current = value;
  useEffect(() => { if (last.current !== value) { setPrevious(last.current); setDirection(value > last.current ? 1 : -1); last.current = value; } }, [value]);
  useEffect(() => () => { if (repeat.current) clearTimeout(repeat.current); if (delay.current) clearTimeout(delay.current); }, []);
  function change(delta: number) {
    const next = Math.max(min, Math.min(max, current.current + delta));
    if (next === current.current) { bumped.current = true; setTimeout(() => { bumped.current = false; }, 300); stop(); return; }
    current.current = next; callback.current(next);
  }
  function stop() { held.current = false; if (repeat.current) clearTimeout(repeat.current); if (delay.current) clearTimeout(delay.current); }
  function start(delta: number) {
    stop(); held.current = true; change(delta);
    let interval = 150;
    const tick = () => { if (!held.current) return; change(delta); interval = Math.max(55, interval * .86); repeat.current = setTimeout(tick, interval); };
    delay.current = setTimeout(tick, 420);
  }
  function keydown(event: React.KeyboardEvent) {
    const moves: Record<string, number> = { ArrowUp: step, ArrowRight: step, ArrowDown: -step, ArrowLeft: -step, PageUp: step * 10, PageDown: -step * 10 };
    if (event.key === "Home" || event.key === "End") { event.preventDefault(); callback.current(event.key === "Home" ? min : max); return; }
    if (moves[event.key] !== undefined) { event.preventDefault(); change(moves[event.key]); }
  }
  const renderDigits = (number: number) => String(Math.max(0, number)).padStart(3, "0").split("");
  return <div className="odometer-field">
    <span className="odometer-label">{label}</span>
    <div className="odometer-control">
      <button type="button" aria-label={decreaseLabel} aria-disabled={value <= min} onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); start(-step); }} onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop} onClick={(e) => { if (e.detail === 0) change(-step); }}>−</button>
      <div className={`odometer-reels ${bumped.current ? "is-bumped" : ""}`} role="spinbutton" tabIndex={0} aria-label={label} aria-valuemin={min} aria-valuemax={max} aria-valuenow={value} aria-valuetext={`${value} ${unit}`} onKeyDown={keydown}>
        {renderDigits(value).map((digit, index) => <span className="odometer-digit" key={index}><span key={`${value}-${index}`} className={`odometer-digit-current ${direction > 0 ? "is-up" : "is-down"}`}>{digit}</span>{previous !== value && <span className={`odometer-digit-old ${direction > 0 ? "is-up" : "is-down"}`}>{renderDigits(previous)[index]}</span>}</span>)}
      </div>
      <button type="button" aria-label={increaseLabel} aria-disabled={value >= max} onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); start(step); }} onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop} onClick={(e) => { if (e.detail === 0) change(step); }}>+</button>
      <span className="odometer-unit">{unit}</span>
    </div>
  </div>;
}
