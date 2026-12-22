import { useNavigate } from "react-router-dom";
import {
  usePrefs,
  type FontSize,
  type Gender,
  type Lang,
  type Theme,
  type Voice,
} from "../prefs";
import "./Preferences.css";

type Option<T extends string> = { value: T; label: string; hint?: string };

const THEMES: Option<Theme>[] = [
  { value: "light", label: "浅色" },
  { value: "dark", label: "深色" },
];

const FONT_SIZES: Option<FontSize>[] = [
  { value: "small", label: "小" },
  { value: "medium", label: "中" },
  { value: "large", label: "大" },
];

const LANGS: Option<Lang>[] = [
  { value: "zh", label: "中文" },
  { value: "en", label: "英文" },
];

const VOICES: Option<Voice>[] = [
  { value: "off", label: "静音" },
  { value: "sfx", label: "提示音" },
  { value: "voice", label: "语音朗读" },
];

const GENDERS: Option<Gender>[] = [
  { value: "female", label: "女" },
  { value: "male", label: "男" },
];

function Segmented<T extends string>({
  options,
  value,
  onChange,
}: {
  options: Option<T>[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="prefs-segments mt-3 grid grid-flow-col auto-cols-fr gap-2">
      {options.map((option) => {
        const active = value === option.value;
        return (
          <button
            key={option.value}
            type="button"
            onClick={() => onChange(option.value)}
            aria-pressed={active}
            className={`rounded-xl border px-3 py-2.5 text-sm transition ${
              active
                ? "border-blue-600 bg-blue-50 font-medium text-blue-700"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

export default function Settings() {
  const navigate = useNavigate();
  const {
    theme,
    fontSize,
    lang,
    voice,
    gender,
    setTheme,
    setFontSize,
    setLang,
    setVoice,
    setGender,
    reset,
    t,
  } = usePrefs();

  return (
    <div className="prefs-page settings-page mx-auto min-h-full max-w-[900px] bg-slate-50 px-5 pt-8 pb-16">
      <button onClick={() => navigate(-1)} className="text-sm text-slate-400">
        {t("← 返回")}
      </button>
      <h1 className="mt-3 text-2xl font-semibold text-slate-900">
        {t("偏好设置")}
      </h1>
      <p className="mt-1 text-xs leading-6 text-slate-500">
        {t("在这里调整外观、字号和界面语言。设置会自动保存在本机。")}
      </p>

      <div className="settings-grid"><section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-base font-medium text-slate-900">{t("外观主题")}</h2>
        <p className="mt-1 text-xs text-slate-500">
          {t("主题与字号立即生效；界面语言会应用到导航和主要页面。")}
        </p>
        <Segmented options={THEMES.map((o) => ({ ...o, label: t(o.label) }))} value={theme} onChange={setTheme} />
      </section>

      <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-base font-medium text-slate-900">{t("字号大小")}</h2>
        <p className="mt-1 text-xs text-slate-500">
          {t("调整全站文字大小，移动端阅读更舒适。")}
        </p>
        <Segmented options={FONT_SIZES.map((o) => ({ ...o, label: t(o.label) }))} value={fontSize} onChange={setFontSize} />
      </section>

      <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-base font-medium text-slate-900">{t("界面语言")}</h2>
        <p className="mt-1 text-xs leading-5 text-slate-500">
          {t("课程内容（题目、资料、AI 生成内容）保持原语言，不受此设置影响。")}
        </p>
        <Segmented options={LANGS.map((o) => ({ ...o, label: o.value === "en" ? "English" : "中文" }))} value={lang} onChange={setLang} />
      </section>

      <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-base font-medium text-slate-900">{t("桌宠声音")}</h2>
        <p className="mt-1 text-xs leading-5 text-slate-500">
          {t("选择墨团书灵的发声方式：静音、提示音或语音朗读（使用浏览器内置语音）。")}
        </p>
        <Segmented
          options={VOICES.map((o) => ({ ...o, label: t(o.label) }))}
          value={voice}
          onChange={setVoice}
        />
      </section>

      <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-base font-medium text-slate-900">{t("桌宠性别")}</h2>
        <p className="mt-1 text-xs leading-5 text-slate-500">
          {t("影响书灵的说话语气与称呼，形象保持一致。")}
        </p>
        <Segmented
          options={GENDERS.map((o) => ({ ...o, label: t(o.label) }))}
          value={gender}
          onChange={setGender}
        />
      </section>
      </div>

      <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-medium text-slate-900">{t("当前设置")}</h2>
            <p className="mt-1 text-xs text-slate-500">
              {t("外观主题")}: {t(theme === "dark" ? "深色" : "浅色")} · {t("字号大小")}:{" "}
              {t(fontSize === "small" ? "小" : fontSize === "large" ? "大" : "中")} ·{" "}
              {t("界面语言")}: {t(lang === "en" ? "英文" : "中文")}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              {t("声音")}: {t(voice === "off" ? "静音" : voice === "voice" ? "语音朗读" : "提示音")} ·{" "}
              {t("性别")}: {t(gender === "male" ? "男" : "女")}
            </p>
          </div>
          <button
            type="button"
            onClick={reset}
            className="shrink-0 rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600 hover:bg-slate-50"
          >
            {t("恢复默认")}
          </button>
        </div>
        <p className="mt-3 flex items-center gap-1 text-xs text-emerald-700">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-emerald-500" />
          {t("设置已保存")}
        </p>
      </section>
    </div>
  );
}
