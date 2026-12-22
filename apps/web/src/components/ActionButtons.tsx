/* UI Moments (c) 2026 guanmo-ai, MIT License.
 * Adapted from gallery/originals/actions.html: copy-morph and download-ring.
 * https://github.com/guanmo-ai/ui-moments/blob/main/LICENSE */
import { useEffect, useRef, useState } from "react";
import "./ActionButtons.css";

export function CopyButton({ text, label, copied, failed }: { text: string; label: string; copied: string; failed: string }) {
  const [state, setState] = useState<"idle" | "done" | "error">("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("done");
    } catch { setState("error"); }
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), 1800);
  }
  return <button type="button" className="moment-copy" data-state={state} onClick={copy} aria-label={state === "done" ? copied : state === "error" ? failed : label}>
    <span className="moment-copy-icon" aria-hidden="true"><svg className="clip" viewBox="0 0 20 20"><rect x="6.5" y="6.5" width="10" height="10" rx="2.5"/><path d="M13.5 6.5V5A1.5 1.5 0 0 0 12 3.5H5A1.5 1.5 0 0 0 3.5 5v7A1.5 1.5 0 0 0 5 13.5h1.5"/></svg><svg className="check" viewBox="0 0 20 20"><path d="m4.5 10.5 3.5 3.5 7.5-8"/></svg></span>
    <span className="moment-copy-swap"><span>{label}</span><span aria-hidden="true">{state === "error" ? failed : copied}</span></span>
    <span className="sr-only" aria-live="polite">{state === "done" ? copied : state === "error" ? failed : ""}</span>
  </button>;
}

export function DownloadRing({ content, filename, label, complete, canceled }: { content: string; filename: string; label: string; complete: string; canceled: string }) {
  const [state, setState] = useState<"idle" | "loading" | "done">("idle");
  const [progress, setProgress] = useState(0);
  const [message, setMessage] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const token = useRef(0);
  useEffect(() => () => { token.current++; if (timer.current) clearTimeout(timer.current); }, []);
  function activate() {
    if (state === "loading") { token.current++; if (timer.current) clearTimeout(timer.current); setState("idle"); setProgress(0); setMessage(canceled); return; }
    if (state === "done") return;
    const current = ++token.current;
    setState("loading"); setProgress(0); setMessage(label);
    const started = performance.now();
    const duration = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 720;
    const tick = () => {
      if (token.current !== current) return;
      const fraction = duration ? Math.min(1, (performance.now() - started) / duration) : 1;
      setProgress(fraction);
      if (fraction < 1) { timer.current = setTimeout(tick, 32); return; }
      const url = URL.createObjectURL(new Blob([content], { type: "text/markdown;charset=utf-8" }));
      const link = document.createElement("a"); link.href = url; link.download = filename; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setState("done"); setMessage(complete);
      timer.current = setTimeout(() => { if (token.current === current) { setState("idle"); setMessage(""); } }, 1700);
    };
    timer.current = setTimeout(tick, 32);
  }
  return <button type="button" className="moment-download" data-state={state} onClick={activate} aria-label={state === "loading" ? `${label} · ${canceled}` : state === "done" ? complete : label}>
    <span className="moment-download-label"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3v10m0 0-4-4m4 4 4-4M4 16.5h12"/></svg>{label}</span>
    <svg className="moment-download-ring" viewBox="0 0 32 32" aria-hidden="true"><circle className="track" cx="16" cy="16" r="13"/><circle className="bar" cx="16" cy="16" r="13" style={{ strokeDashoffset: 81.7 * (1 - progress) }}/></svg>
    <svg className="moment-download-check" viewBox="0 0 20 20" aria-hidden="true"><path d="m4.5 10.5 3.5 3.5 7.5-8"/></svg>
    <span className="sr-only" aria-live="polite">{message}</span>
  </button>;
}

export function PrintButton({ label, complete, canceled }: { label: string; complete: string; canceled: string }) {
  const [state, setState] = useState<"idle" | "loading" | "done">("idle");
  const [progress, setProgress] = useState(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  function activate() {
    if (state === "loading") { if (timer.current) clearTimeout(timer.current); setState("idle"); setProgress(0); return; }
    if (state === "done") return;
    setState("loading"); setProgress(0);
    const started = performance.now();
    const duration = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 600;
    const tick = () => {
      const fraction = duration ? Math.min(1, (performance.now() - started) / duration) : 1;
      setProgress(fraction);
      if (fraction < 1) { timer.current = setTimeout(tick, 32); return; }
      setState("done");
      window.print();
      timer.current = setTimeout(() => setState("idle"), 1700);
    };
    timer.current = setTimeout(tick, 32);
  }
  return <button type="button" className="moment-download moment-print" data-state={state} onClick={activate} aria-label={state === "loading" ? `${label} · ${canceled}` : state === "done" ? complete : label}>
    <span className="moment-download-label"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 7V3.5h10V7M5 14H3.5V8.5h13V14H15M5 12h10v5H5z"/></svg>{label}</span>
    <svg className="moment-download-ring" viewBox="0 0 32 32" aria-hidden="true"><circle className="track" cx="16" cy="16" r="13"/><circle className="bar" cx="16" cy="16" r="13" style={{ strokeDashoffset: 81.7 * (1 - progress) }}/></svg>
    <svg className="moment-download-check" viewBox="0 0 20 20" aria-hidden="true"><path d="m4.5 10.5 3.5 3.5 7.5-8"/></svg>
    <span className="sr-only" aria-live="polite">{state === "done" ? complete : ""}</span>
  </button>;
}
