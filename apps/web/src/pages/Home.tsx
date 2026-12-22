import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { IntakeResult, Mode } from "../api/types";
import { usePrefs } from "../prefs";
import OdometerStepper from "../components/OdometerStepper";
import "./Home.css";

function CourseGlobe({ courses, onSelect }: { courses: { id: number; subject: string }[]; onSelect: (id: number) => void }) {
  const [angle, setAngle] = useState(0);
  const drag = useRef<{ x: number; angle: number; moved: boolean } | null>(null);
  useEffect(() => {
    const timer = window.setInterval(() => { if (!drag.current) setAngle((value) => (value + .3) % 360); }, 30);
    return () => window.clearInterval(timer);
  }, []);
  return <div className="home-globe-wrap">
    <div className="home-globe-scene" onPointerDown={(event) => { if ((event.target as HTMLElement).closest('button')) return; drag.current = { x: event.clientX, angle, moved: false }; event.currentTarget.setPointerCapture(event.pointerId); }} onPointerMove={(event) => { if (!drag.current) return; const distance = event.clientX - drag.current.x; if (Math.abs(distance) > 3) drag.current.moved = true; setAngle(drag.current.angle + distance * .65); }} onPointerUp={() => { window.setTimeout(() => { drag.current = null; }, 0); }} onPointerCancel={() => { drag.current = null; }}>
      <div className="home-globe-sphere" style={{ backgroundPositionX: `${angle * 1.3}px` }} aria-hidden="true"><span className="home-globe-continent one"/><span className="home-globe-continent two"/><span className="home-globe-continent three"/></div>
      {courses.map((course, index) => { const theta = ((index * 360 / courses.length + angle) % 360 + 360) % 360; const rad = theta * Math.PI / 180; const depth = Math.cos(rad); if (depth < .86) return null; const x = 50 + Math.sin(rad) * 37; const y = 48 + Math.sin(index * 2.4) * 27; return <button key={course.id} type="button" className="home-globe-pin" style={{ left: `${x}%`, top: `${y}%`, opacity: .45 + depth * .55, zIndex: Math.round(depth * 10) }} onClick={() => { if (!drag.current?.moved) onSelect(course.id); }} title={course.subject}><span className="home-globe-pin-dot"/><span className="home-globe-pin-label">{course.subject}</span></button>; })}
    </div>
  </div>;
}

const MODES: { key: Mode; name: string; desc: string }[] = [
  { key: "fast", name: "速成", desc: "只学高频考点与必要先修" },
  { key: "steady", name: "稳扎稳打", desc: "覆盖全部必学点，两道题过关" },
  { key: "deep", name: "厚积薄发", desc: "全部知识点 + 1.2 倍练习与更多复习" },
];
const HOME_LINES = ["今天想学点什么？", "不积跬步，无以至千里。", "下一关，从现在开始。", "每天一点，走得更远。"];

// 建课选项的中文name/desc经 t() 翻译，保持字典 key 与原值一致。

export default function Home() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { t, lang } = usePrefs();
  const [lineIndex, setLineIndex] = useState(0);
  const [lineLength, setLineLength] = useState(0);
  const [linePhase, setLinePhase] = useState<"typing" | "hold" | "deleting" | "blink">("typing");
  const currentLine = t(HOME_LINES[lineIndex]);
  useEffect(() => { setLineIndex(0); setLineLength(0); setLinePhase("typing"); }, [lang]);
  useEffect(() => {
    const delay = linePhase === "typing" ? (lang === "zh" ? 120 : 52) : linePhase === "deleting" ? (lang === "zh" ? 65 : 28) : linePhase === "hold" ? 4000 : 850;
    const timer = window.setTimeout(() => {
      if (linePhase === "typing") { if (lineLength < currentLine.length) setLineLength(lineLength + 1); else setLinePhase("hold"); }
      else if (linePhase === "hold") setLinePhase("deleting");
      else if (linePhase === "deleting") { if (lineLength > 0) setLineLength(lineLength - 1); else setLinePhase("blink"); }
      else { setLineIndex((value) => (value + 1) % HOME_LINES.length); setLinePhase("typing"); }
    }, delay);
    return () => window.clearTimeout(timer);
  }, [currentLine, lang, lineLength, linePhase]);
  const [params, setParams] = useSearchParams();
  const showForm = params.get("new") === "1";

  const [subject, setSubject] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [textMaterials, setTextMaterials] = useState<
    { id: string; title: string; text: string }[]
  >([]);
  const [textTitle, setTextTitle] = useState("");
  const [textBody, setTextBody] = useState("");
  const [createProgress, setCreateProgress] = useState("");
  const [pendingCourseId, setPendingCourseId] = useState<number | null>(null);
  const [goal, setGoal] = useState("期末备考");
  const [goalOpen, setGoalOpen] = useState(false);
  const goalOpenTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const goalCloseTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [mode, setMode] = useState<Mode>("steady");
  const [modeDrag, setModeDrag] = useState(1);
  const [learningMode, setLearningMode] = useState<"source" | "assist">("source");
  const [days, setDays] = useState(7);
  const [minutes, setMinutes] = useState(30);
  const [draft, setDraft] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const [clarifyDraft, setClarifyDraft] = useState("");
  const [intake, setIntake] = useState<IntakeResult | null>(null);
  const [parseError, setParseError] = useState("");

  const packs = useQuery({ queryKey: ["packs"], queryFn: () => api.packs() });
  const courses = useQuery({ queryKey: ["courses"], queryFn: () => api.courses() });
  const lastCourseId = Number(window.localStorage.getItem("last-course-id"));
  const mapCourseId = courses.data?.find((course) => course.id === lastCourseId)?.id ?? courses.data?.[0]?.id;
  const openForm = () => setParams({ new: "1" });

  const addFiles = (selected: File[]) => {
    if (!selected.length) return;
    setFiles((previous) => {
      const seen = new Set(
        previous.map((item) => `${item.name}|${item.size}|${item.lastModified}`),
      );
      const next = [...previous];
      for (const item of selected) {
        const key = `${item.name}|${item.size}|${item.lastModified}`;
        if (seen.has(key)) continue;
        seen.add(key);
        next.push(item);
      }
      return next;
    });
  };

  const removeFile = (index: number) => {
    setFiles((previous) => previous.filter((_, i) => i !== index));
  };

  const totalFileBytes = files.reduce((sum, item) => sum + item.size, 0);
  const hasMaterials = files.length > 0 || textMaterials.length > 0;

  const addTextMaterial = () => {
    const text = textBody.trim();
    if (!text) return;
    const title = textTitle.trim() || "文字资料";
    setTextMaterials((previous) => [
      ...previous,
      { id: `${Date.now()}-${previous.length}`, title, text },
    ]);
    setTextTitle("");
    setTextBody("");
  };

  const create = useMutation({
    mutationFn: async () => {
      setCreateProgress("正在创建课程…");
      const course = pendingCourseId != null && hasMaterials ? await api.course(pendingCourseId) : await api.createCourse({
        pack_id: "",
        subject: subject.trim() || "我的主题",
        goal_type: goal,
        mode,
        learning_mode: learningMode,
        deadline_days: days,
        daily_minutes: minutes,
        async_build: !hasMaterials,
        force_custom: hasMaterials,
        await_materials: hasMaterials,
      });
      if (hasMaterials) {
        setPendingCourseId(course.id);
        if (textMaterials.length) {
          setCreateProgress(`正在提交 ${textMaterials.length} 份文字资料…`);
          for (const item of textMaterials) {
            await api.addTextMaterial(course.id, { title: item.title, text: item.text });
          }
        }
        if (files.length) {
          setCreateProgress(`正在提交 ${files.length} 份资料，解析将在后台进行…`);
          try {
            await api.compileMaterials(course.id, files);
          } catch (error) {
            const state = await api.build(course.id).catch(() => null);
            if (state?.status !== "building" && state?.job_status !== "done") throw error;
          }
        }
      }
      setCreateProgress("");
      return course;
    },
    onSuccess: (course) => {
      setPendingCourseId(null);
      queryClient.invalidateQueries({ queryKey: ["courses"] });
      navigate(`/courses/${course.id}/build`);
    },
    onError: () => setCreateProgress(""),
  });

  const parseText = useMutation({
    mutationFn: (vars: { text: string; history?: string[] }) =>
      api.parseIntake(vars.text, vars.history ?? []),
    onSuccess: (result, vars) => {
      setSubject(result.subject || "");
      setGoal(result.goal_type);
      setMode(result.mode);
      setDays(result.deadline_days);
      setMinutes(result.daily_minutes);
      setIntake(result);
      setParseError("");
      if (result.needs_clarification) {
        setHistory([...(vars.history ?? []), vars.text]);
        setClarifyDraft("");
      } else {
        setHistory([]);
        setDraft("");
        setClarifyDraft("");
      }
      openForm();
    },
    onError: (_error, vars) => {
      if (!intake) setSubject(vars.text);
      setIntake(null);
      setHistory([]);
      setClarifyDraft("");
      setParseError("智能识别失败，已按原文填入“学什么”，请手动调整。");
      openForm();
    },
  });

  return (
    <div className={`home-page mx-auto flex min-h-full max-w-3xl flex-col px-4 pb-4 pt-10 ${showForm ? "is-creating" : ""}`}>
      {!showForm ? (
        <div className="flex flex-1 flex-col items-center justify-center text-center">
          {courses.data && courses.data.length > 0 && <CourseGlobe courses={courses.data} onSelect={(courseId) => navigate(`/courses/${courseId}`)} />}
          <h1 className="home-typewriter text-2xl font-semibold text-slate-900" aria-label={currentLine}><span aria-hidden="true">{currentLine.slice(0, lineLength)}</span><span className={`home-typewriter-cursor ${linePhase === "blink" ? "is-blinking" : ""}`} aria-hidden="true" /></h1>
          <p className="mt-2 text-sm text-slate-500">
            {t("给我目标和时间，我把资料编成一关一关的短课。")}
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-2">
              {packs.data?.filter((p) => !["汇编语言", "概率论"].includes(p.subject)).map((p) => (
                <button
                  key={p.id}
                  onClick={() => {
                    setSubject(p.subject);
                    setIntake(null);
                    setParseError("");
                    setHistory([]);
                    setClarifyDraft("");
                    openForm();
                  }}
                className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-600 hover:border-slate-300"
              >
                {p.subject}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="home-new-form flex-1 space-y-4">
          <div className="home-new-header flex items-center justify-between">
            <div><span className="home-new-kicker">{t("新学习计划")}</span><h1>{t("新主题")}</h1></div>
            <div className="home-new-actions"><button
              onClick={() => {
                setParams({});
                setIntake(null);
                setParseError("");
                setHistory([]);
                setClarifyDraft("");
                setPendingCourseId(null);
              }}
              className="text-xs text-slate-400"
            >
              {t("首页")}
            </button><button type="button" disabled={!mapCourseId} onClick={() => mapCourseId && navigate(`/courses/${mapCourseId}/analytics`)}>{t("学情地图")}</button></div>
          </div>

          {intake && (
            <div className="rounded-2xl border border-blue-100 bg-blue-50 p-3 text-[11px] leading-5 text-slate-600">
              <p className="font-medium text-blue-700">已识别你的要求，下面可以修改</p>
              <p className="mt-0.5">
                学什么：{intake.subject || "待填写"} · 程度：{intake.goal_type} · 强度：
                {intake.mode === "fast" ? "速成" : intake.mode === "deep" ? "厚积薄发" : "稳扎稳打"} ·{" "}
                {intake.deadline_days} 天 · 每天 {intake.daily_minutes} 分钟
              </p>
              {intake.matched_pack && !hasMaterials && (
                <p className="text-emerald-700">命中预置课包（{intake.matched_pack}），会直接使用校订好的内容。</p>
              )}
              {hasMaterials && (
                <p className="text-emerald-700">已选择资料：按你的资料生成，不加载预置课包。</p>
              )}
              {intake.notes.length > 0 && (
                <p className="text-slate-500">说明：{intake.notes.join("；")}</p>
              )}
            </div>
          )}
          {parseError && (
            <p className="rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-700">{parseError}</p>
          )}

          {intake?.needs_clarification && (
            <div className="rounded-2xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-800">
              <p className="font-medium">还需要你补充一点</p>
              {(intake.clarifying_questions ?? []).map((question) => (
                <p key={question} className="mt-1">
                  {question}
                </p>
              ))}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!clarifyDraft.trim() || parseText.isPending) return;
                  parseText.mutate({ text: clarifyDraft.trim(), history });
                }}
                className="mt-2 flex gap-2"
              >
                <input
                  value={clarifyDraft}
                  onChange={(e) => setClarifyDraft(e.target.value)}
                  placeholder="例如：线性代数"
                  className="min-w-0 flex-1 rounded-lg border border-amber-200 bg-white px-3 py-2 text-xs outline-none"
                />
                <button
                  type="submit"
                  disabled={!clarifyDraft.trim() || parseText.isPending}
                  className="shrink-0 rounded-lg bg-slate-900 px-3 py-2 text-[11px] text-white disabled:opacity-40"
                >
                  {parseText.isPending ? "解析中…" : "补充"}
                </button>
              </form>
              <p className="mt-2 text-[10px] text-amber-700">
                也可以直接在下面手动填写“学什么”；补充的内容会结合上一轮重新解析。
              </p>
            </div>
          )}

          <div className="home-form-pair">
          <label className="block rounded-2xl border border-slate-200 bg-white p-4">
            <span className="text-xs font-medium text-slate-500">{t("学什么")}</span>
            <input
              autoFocus
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              className="mt-1 w-full bg-transparent text-base outline-none"
              placeholder={t("例如：线性代数、概率论、Python 入门")}
            />
          </label>

          <div className="home-goal-field rounded-2xl border border-slate-200 bg-white p-4" onMouseEnter={() => { if (goalCloseTimer.current) clearTimeout(goalCloseTimer.current); goalOpenTimer.current = setTimeout(() => setGoalOpen(true), 120); }} onMouseLeave={() => { if (goalOpenTimer.current) clearTimeout(goalOpenTimer.current); goalCloseTimer.current = setTimeout(() => setGoalOpen(false), 300); }} onKeyDown={(event) => { if (event.key === 'Escape') setGoalOpen(false); }}>
            <span className="text-xs font-medium text-slate-500">{t("学到什么程度")}</span>
            <button type="button" className="home-goal-trigger" aria-expanded={goalOpen} onClick={() => setGoalOpen((value) => !value)} onFocus={() => setGoalOpen(true)}>{t(goal)}<span aria-hidden="true">⌄</span></button>
            <div className={`home-goal-menu ${goalOpen ? 'is-open' : ''}`} role="listbox" aria-label="学习目标">
              {["期末备考", "考研", "补基础", "就业"].map((option) => <button type="button" role="option" aria-selected={goal === option} key={option} onMouseEnter={() => setGoal(option)} onFocus={() => setGoal(option)} onClick={() => { setGoal(option); setGoalOpen(false); }}>{t(option)}</button>)}
            </div>
          </div>

          </div>

          <div className="home-form-pair home-choice-pair"><section>
            <p className="mb-2 px-1 text-xs font-medium text-slate-500">{t("用哪种强度")}</p>
            <div className="home-mode-meter" onMouseMove={(event) => { const rect = event.currentTarget.getBoundingClientRect(); const value = Math.max(0, Math.min(2, ((event.clientX - rect.left) / rect.width) * 2)); setModeDrag(value); setMode(MODES[Math.round(value)].key); }} onMouseLeave={() => setModeDrag(MODES.findIndex((item) => item.key === mode))}>
              <div className="home-mode-bars" aria-hidden="true">{Array.from({length: 31}, (_, index) => <i key={index} style={{ height: `${8 + 25 * Math.max(0, 1 - Math.abs(index / 15 - modeDrag) / .55)}px`, opacity: .35 + .65 * Math.max(0, 1 - Math.abs(index / 15 - modeDrag) / .8) }} />)}</div>
              <input aria-label="学习强度" type="range" min="0" max="2" step="0.01" value={modeDrag} onChange={(event) => { const value = Number(event.target.value); setModeDrag(value); setMode(MODES[Math.round(value)].key); }} onPointerUp={() => setModeDrag(MODES.findIndex((item) => item.key === mode))} onKeyUp={() => setModeDrag(MODES.findIndex((item) => item.key === mode))} />
              <div className="home-mode-labels">{MODES.map((item, index) => <button type="button" key={item.key} className={mode === item.key ? 'is-active' : ''} onClick={() => { setMode(item.key); setModeDrag(index); }}>{t(item.name)}</button>)}</div>
              <p>{t(MODES.find((item) => item.key === mode)?.desc ?? '')}</p>
            </div>
          </section>

          <section>
            <p className="mb-2 px-1 text-xs font-medium text-slate-500">{t("内容方式")}</p>
            <div className={`home-learning-switch ${learningMode === 'assist' ? 'is-assist' : ''}`}>
              {([
                ["source", "资料优先", "原文摘录 + 规则题，无 Key 也能完整学习"],
                ["assist", "AI 增强", "AI 精讲与变体题，引用仍须核验"],
              ] as const).map(([key, name, desc]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setLearningMode(key)}
                  className={`home-learning-option ${learningMode === key ? "is-active" : ""}`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-medium text-slate-900">{t(name)}</span>
                    {learningMode === key && <span className="text-[11px] text-blue-600">{t("已选")}</span>}
                  </div>
                  <p className="mt-1 text-[11px] leading-5 text-slate-500">{t(desc)}</p>
                </button>
              ))}
            </div>
          </section>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <OdometerStepper value={days} onChange={setDays} min={1} max={99} label={t("多久学完")} unit={t("天")} decreaseLabel={t("减少学习天数")} increaseLabel={t("增加学习天数")} />
            <OdometerStepper value={minutes} onChange={setMinutes} min={5} max={995} step={5} label={t("每天学习")} unit={t("分钟")} decreaseLabel={t("减少每日分钟")} increaseLabel={t("增加每日分钟")} />
          </div>

          <p className="px-1 text-xs leading-relaxed text-slate-400">{t("资料可以先不传；也可以上传文件或直接粘贴文字资料。系统会用预置课包与公开大纲匹配，自动整理知识点与关卡。")}</p>

          <div className="home-material-pair"><div className="home-material-card home-upload-card block rounded-2xl border border-dashed border-slate-300 bg-white p-4">
            <div className="home-material-heading"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M10 16V9h18l8 8v22H10V16Z"/><path d="M28 9v8h8M17 26h12M17 31h14M17 36h8"/><path d="m5 17 4-4 4 4"/></svg><div><strong>{t("上传资料")}</strong><small>{t("课件、文档、表格或视频 · 可分次添加")}</small></div></div>
            <label className="home-file-picker">
            <input
              type="file"
              multiple
              accept=".pdf,.doc,.docx,.ppt,.pptx,.md,.markdown,.txt,.html,.htm,.csv,.xlsx,.xls,.mp4,.mov,.webm,.mkv"
              onChange={(e) => {
                addFiles(Array.from(e.target.files ?? []));
                e.target.value = "";
              }}
              className="home-file-picker-input"
            />
            <span className="home-file-picker-button">{t("选择文件")}</span>
            <span className="home-file-picker-status">{files.length ? `${t("已选")} ${files.length} ${t("份资料")}` : t("未选择文件")}</span>
            </label>
            {files.length > 0 && (
              <div className="mt-3">
                <div className="flex items-center justify-between">
                  <p className="text-[11px] text-slate-500">
                    {t("已选")} {files.length} {t("份资料")}，{t("共")} {(totalFileBytes / 1024 / 1024).toFixed(1)} MB
                  </p>
                  <button
                    type="button"
                    onClick={() => setFiles([])}
                    className="text-[11px] text-slate-400 hover:text-rose-500"
                  >
                    {t("清空")}
                  </button>
                </div>
                <div className="mt-2 space-y-1.5">
                  {files.map((item, index) => (
                    <div
                      key={`${item.name}-${item.size}-${item.lastModified}-${index}`}
                      className="flex items-center gap-2 rounded-lg bg-slate-50 px-2 py-1.5 text-[11px]"
                    >
                      <span className="min-w-0 flex-1 truncate text-slate-600">{item.name}</span>
                      <span className="shrink-0 text-slate-400">
                        {(item.size / 1024 / 1024).toFixed(1)} MB
                      </span>
                      <button
                        type="button"
                        onClick={() => removeFile(index)}
                        className="shrink-0 text-slate-400 hover:text-rose-500"
                      >
                        {t("移除")}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="home-material-card home-notebook-card rounded-2xl border border-slate-200 bg-white p-4">
            <div className="home-material-heading"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M11 7h27v34H11zM17 7v34M7 13h8M7 21h8M7 29h8M7 37h8M22 16h10M22 22h10M22 28h7"/></svg><div><strong>{t("文字笔记")}</strong><small>{t("直接粘贴内容，按标题自动分节")}</small></div></div>
            <input
              value={textTitle}
              onChange={(e) => setTextTitle(e.target.value)}
              placeholder={t("资料标题（可选，例如：条件概率笔记）")}
              maxLength={80}
              className="mt-2 w-full rounded-lg border border-slate-200 px-2.5 py-2 text-xs outline-none focus:border-slate-500"
            />
            <textarea
              value={textBody}
              onChange={(e) => setTextBody(e.target.value)}
              rows={5}
              maxLength={200000}
              placeholder={t("粘贴文字资料，例如：\n# 条件概率\n\n条件概率公式与乘法公式……\n\n# 全概率\n\n全概率公式……")}
              className="mt-2 w-full resize-y rounded-lg border border-slate-200 px-2.5 py-2 text-xs leading-5 outline-none focus:border-slate-500"
            />
            <div className="mt-2 flex items-center justify-between gap-2">
              <span className="text-[11px] text-slate-400">
                {textBody.trim().length} {t("字")}
              </span>
              <button
                type="button"
                onClick={addTextMaterial}
                disabled={!textBody.trim()}
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] text-white disabled:opacity-40"
              >
                {t("添加为文字资料")}
              </button>
            </div>
            {textMaterials.length > 0 && (
              <div className="mt-3 space-y-1.5">
                {textMaterials.map((item, index) => (
                  <div
                    key={item.id}
                    className="flex items-center gap-2 rounded-lg bg-slate-50 px-2 py-1.5 text-[11px]"
                  >
                    <span className="min-w-0 flex-1 truncate text-slate-600">
                      {item.title}
                    </span>
                    <span className="shrink-0 text-slate-400">
                      {item.text.length} {t("字")}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setTextMaterials((previous) => previous.filter((_, i) => i !== index))
                      }
                      className="shrink-0 text-slate-400 hover:text-rose-500"
                    >
                      {t("移除")}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          </div>

          {create.isError && (
            <p className="rounded-xl bg-red-50 px-3 py-2 text-xs text-red-600">
              建课失败：{String(create.error)}
            </p>
          )}
        </div>
      )}

      <div className="sticky bottom-3 mt-2 bg-slate-50/95 pt-3">
        {!showForm ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!draft.trim() || parseText.isPending) return;
              parseText.mutate({ text: draft.trim(), history: [] });
            }}
            className="flex items-end gap-2 rounded-2xl border border-slate-200 bg-white p-2 shadow-sm"
          >
            <button
              type="button"
              onClick={openForm}
              className="rounded-lg px-2 py-2 text-lg leading-none text-slate-400"
              aria-label="新主题"
            >
              ＋
            </button>
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              rows={1}
              placeholder={t("描述你想学什么，例如：概率论期末冲刺，7 天")}
              className="max-h-32 flex-1 resize-none bg-transparent px-1 py-2 text-sm outline-none"
            />
            <button
              type="submit"
              disabled={!draft.trim() || parseText.isPending}
              className="rounded-lg bg-slate-900 px-3 py-2 text-xs text-white disabled:opacity-40"
            >
              {parseText.isPending ? t("解析中…") : t("发送")}
            </button>
          </form>
        ) : (
          <button
            onClick={() => create.mutate()}
            disabled={create.isPending}
            className="w-full rounded-xl bg-slate-900 py-3 text-sm font-medium text-white disabled:opacity-40"
          >
            {create.isPending ? createProgress || t("正在编课…") : t("开始")}
          </button>
        )}
      </div>
    </div>
  );
}
