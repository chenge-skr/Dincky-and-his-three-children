import type { Gender, Lang, Voice } from "../prefs";

let audioCtx: AudioContext | null = null;

/** 短提示音：用 Web Audio 现场合成，不依赖外部音频文件。性别决定音调高低。 */
function playCue(gender: Gender) {
  try {
    const Ctx = window.AudioContext;
    if (!Ctx) return;
    audioCtx ??= new Ctx();
    const ctx = audioCtx;
    if (ctx.state === "suspended") void ctx.resume();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.value = gender === "female" ? 720 : 480;
    gain.gain.setValueAtTime(0.0001, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.07, ctx.currentTime + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.16);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.18);
  } catch {
    /* 浏览器不支持音频时静默降级 */
  }
}

/** 让桌宠"说"一句话：静音 / 提示音 / 语音朗读。 */
export function petSpeak(
  text: string,
  voice: Voice,
  gender: Gender,
  lang: Lang,
) {
  if (voice === "off") return;
  if (voice === "sfx") {
    playCue(gender);
    return;
  }
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = lang === "en" ? "en-US" : "zh-CN";
    u.rate = 1;
    u.pitch = gender === "female" ? 1.2 : 0.9;
    const voices = window.speechSynthesis.getVoices();
    const prefix = lang === "en" ? "en" : "zh";
    const match = voices.find((v) => v.lang.toLowerCase().startsWith(prefix));
    if (match) u.voice = match;
    window.speechSynthesis.speak(u);
  } catch {
    /* 语音不可用时静默降级 */
  }
}
