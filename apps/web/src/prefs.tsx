import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { DICT } from "./i18n/dict";

export type Theme = "light" | "dark";
export type FontSize = "small" | "medium" | "large";
export type Lang = "zh" | "en";

export interface Prefs {
  theme: Theme;
  fontSize: FontSize;
  lang: Lang;
}

interface PrefsContextValue extends Prefs {
  setTheme: (value: Theme) => void;
  setFontSize: (value: FontSize) => void;
  setLang: (value: Lang) => void;
  reset: () => void;
  t: (text: string) => string;
}

const STORAGE_KEY = "learning-channel-prefs";

const DEFAULT_PREFS: Prefs = {
  theme: "light",
  fontSize: "medium",
  lang: "zh",
};

const FONT_RATIO: Record<FontSize, number> = {
  small: 0.9,
  medium: 1,
  large: 1.15,
};

const PrefsContext = createContext<PrefsContextValue | null>(null);

function readPrefs(): Prefs {
  if (typeof window === "undefined") return DEFAULT_PREFS;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_PREFS;
    const parsed = JSON.parse(raw) as Partial<Prefs>;
    return {
      theme: parsed.theme === "dark" ? "dark" : "light",
      fontSize:
        parsed.fontSize === "small" || parsed.fontSize === "large"
          ? parsed.fontSize
          : "medium",
      lang: parsed.lang === "en" ? "en" : "zh",
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

function applyPrefs(prefs: Prefs) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = prefs.theme;
  root.dataset.fontSize = prefs.fontSize;
  root.style.setProperty("--app-font-ratio", String(FONT_RATIO[prefs.fontSize]));
  root.lang = prefs.lang === "en" ? "en" : "zh-CN";
}

export function PrefsProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState<Prefs>(readPrefs);

  useEffect(() => {
    applyPrefs(prefs);
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch {
      /* 隐私模式下 localStorage 可能不可写，忽略 */
    }
  }, [prefs]);

  const value = useMemo<PrefsContextValue>(
    () => ({
      ...prefs,
      setTheme: (theme) => setPrefs((p) => ({ ...p, theme })),
      setFontSize: (fontSize) => setPrefs((p) => ({ ...p, fontSize })),
      setLang: (lang) => setPrefs((p) => ({ ...p, lang })),
      reset: () => setPrefs(DEFAULT_PREFS),
      t: (text) => (prefs.lang === "en" ? DICT[text] ?? text : text),
    }),
    [prefs],
  );

  return <PrefsContext.Provider value={value}>{children}</PrefsContext.Provider>;
}

export function usePrefs(): PrefsContextValue {
  const ctx = useContext(PrefsContext);
  if (!ctx) throw new Error("usePrefs 必须在 PrefsProvider 内使用");
  return ctx;
}
