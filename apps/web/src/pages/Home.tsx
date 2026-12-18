import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { IntakeResult, Mode } from "../api/types";
import { usePrefs } from "../prefs";

const MODES: { key: Mode; name: string; desc: string }[] = [
  { key: "fast", name: "速成", desc: "只学高频考点与必要先修" },
  { key: "steady", name: "稳扎稳打", desc: "覆盖全部必学点，两道题过关" },
  { key: "deep", name: "厚积薄发", desc: "全部知识点 + 1.2 倍练习与更多复习" },
];

// 建课选项的中文name/desc经 t() 翻译，保持字典 key 与原值一致。

export default function Home() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { t } = usePrefs();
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
  const [mode, setMode] = useState<Mode>("steady");
  const [learningMode, setLearningMode] = useState<"source" | "assist">("source");
  const [days, setDays] = useState(7);
  const [minutes, setMinutes] = useState(30);
  const [draft, setDraft] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const [clarifyDraft, setClarifyDraft] = useState("");
  const [intake, setIntake] = useState<IntakeResult | null>(null);
  const [parseError, setParseError] = useState("");

  const packs = useQuery({ queryKey: ["packs"], queryFn: () => api.packs() });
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
    <div className="mx-auto flex min-h-full max-w-3xl flex-col px-4 pb-4 pt-10">
      {!showForm ? (
        <div className="flex flex-1 flex-col items-center justify-center text-center">
          <h1 className="text-2xl font-semibold text-slate-900">{t("今天想学点什么？")}</h1>
          <p className="mt-2 text-sm text-slate-500">
            {t("给我目标和时间，我把资料编成一关一关的短课。")}
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-2">
              {packs.data?.map((p) => (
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
        <div className="flex-1 space-y-4">
          <div className="flex items-center justify-between">
            <span className="rounded-full bg-slate-900 px-3 py-1 text-[11px] text-white">{t("新主题")}</span>
            <button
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
              {t("取消")}
            </button>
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

          <label className="block rounded-2xl border border-slate-200 bg-white p-4">
            <span className="text-xs font-medium text-slate-500">{t("学到什么程度")}</span>
            <select
              className="mt-1 w-full bg-transparent text-base outline-none"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
            >
              <option value="期末备考">{t("期末备考")}</option>
              <option value="考研">{t("考研")}</option>
              <option value="补基础">{t("补基础")}</option>
              <option value="就业">{t("就业")}</option>
            </select>
          </label>

          <section>
            <p className="mb-2 px-1 text-xs font-medium text-slate-500">{t("用哪种强度")}</p>
            <div className="space-y-2">
              {MODES.map((item) => {
                const active = mode === item.key;
                return (
                  <button
                    key={item.key}
                    onClick={() => setMode(item.key)}
                    className={`w-full rounded-2xl border p-4 text-left transition ${
                      active ? "border-blue-600 bg-blue-50" : "border-slate-200 bg-white"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-base font-medium text-slate-900">{t(item.name)}</span>
                      {active && <span className="text-xs text-blue-600">{t("已选")}</span>}
                    </div>
                    <p className="mt-1 text-xs text-slate-500">{t(item.desc)}</p>
                  </button>
                );
              })}
            </div>
          </section>

          <section>
            <p className="mb-2 px-1 text-xs font-medium text-slate-500">{t("内容方式")}</p>
            <div className="grid grid-cols-2 gap-2">
              {([
                ["source", "资料优先", "原文摘录 + 规则题，无 Key 也能完整学习"],
                ["assist", "AI 增强", "AI 精讲与变体题，引用仍须核验"],
              ] as const).map(([key, name, desc]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setLearningMode(key)}
                  className={`rounded-2xl border p-3 text-left transition ${learningMode === key ? "border-blue-600 bg-blue-50" : "border-slate-200 bg-white"}`}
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

          <div className="grid grid-cols-2 gap-3">
            <label className="rounded-2xl border border-slate-200 bg-white p-4">
              <span className="text-xs font-medium text-slate-500">{t("多久学完（天）")}</span>
              <input
                type="number"
                min={1}
                className="mt-1 w-full text-base outline-none"
                value={days}
                onChange={(e) => setDays(Number(e.target.value) || 1)}
              />
            </label>
            <label className="rounded-2xl border border-slate-200 bg-white p-4">
              <span className="text-xs font-medium text-slate-500">{t("每天（分钟）")}</span>
              <input
                type="number"
                min={5}
                step={5}
                className="mt-1 w-full text-base outline-none"
                value={minutes}
                onChange={(e) => setMinutes(Number(e.target.value) || 5)}
              />
            </label>
          </div>

          <p className="px-1 text-xs leading-relaxed text-slate-400">
            资料可以先不传；也可以上传文件或直接粘贴文字资料。系统会用预置课包与公开大纲匹配，自动整理知识点与关卡。
          </p>

          <div className="block rounded-2xl border border-dashed border-slate-300 bg-white p-4">
            <span className="text-xs font-medium text-slate-600">
              上传你的资料（可选，可多选；支持常见学习资料格式和视频）
            </span>
            <p className="mt-1 text-[11px] leading-5 text-slate-400">
              PDF / Word（doc、docx）/ PPT（ppt、pptx）/ Markdown / TXT / HTML / CSV / Excel（xls、xlsx）和视频均可；一次可选多个，也能分几次追加。
            </p>
            <input
              type="file"
              multiple
              accept=".pdf,.doc,.docx,.ppt,.pptx,.md,.markdown,.txt,.html,.htm,.csv,.xlsx,.xls,.mp4,.mov,.webm,.mkv"
              onChange={(e) => {
                addFiles(Array.from(e.target.files ?? []));
                e.target.value = "";
              }}
              className="mt-2 block w-full text-xs text-slate-500 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-900 file:px-3 file:py-1.5 file:text-xs file:text-white"
            />
            {files.length > 0 && (
              <div className="mt-3">
                <div className="flex items-center justify-between">
                  <p className="text-[11px] text-slate-500">
                    已选 {files.length} 份资料，共 {(totalFileBytes / 1024 / 1024).toFixed(1)} MB
                  </p>
                  <button
                    type="button"
                    onClick={() => setFiles([])}
                    className="text-[11px] text-slate-400 hover:text-rose-500"
                  >
                    清空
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
                        移除
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="text-xs font-medium text-slate-600">或者直接输入文字资料</span>
              <span className="text-[11px] text-slate-400">
                支持 “# 标题”、第1章、1.1 等结构自动分节
              </span>
            </div>
            <input
              value={textTitle}
              onChange={(e) => setTextTitle(e.target.value)}
              placeholder="资料标题（可选，例如：条件概率笔记）"
              maxLength={80}
              className="mt-2 w-full rounded-lg border border-slate-200 px-2.5 py-2 text-xs outline-none focus:border-slate-500"
            />
            <textarea
              value={textBody}
              onChange={(e) => setTextBody(e.target.value)}
              rows={5}
              maxLength={200000}
              placeholder={"粘贴文字资料，例如：\n# 条件概率\n\n条件概率公式与乘法公式……\n\n# 全概率\n\n全概率公式……"}
              className="mt-2 w-full resize-y rounded-lg border border-slate-200 px-2.5 py-2 text-xs leading-5 outline-none focus:border-slate-500"
            />
            <div className="mt-2 flex items-center justify-between gap-2">
              <span className="text-[11px] text-slate-400">
                {textBody.trim().length} 字
              </span>
              <button
                type="button"
                onClick={addTextMaterial}
                disabled={!textBody.trim()}
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] text-white disabled:opacity-40"
              >
                添加为文字资料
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
                      {item.text.length} 字
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setTextMaterials((previous) => previous.filter((_, i) => i !== index))
                      }
                      className="shrink-0 text-slate-400 hover:text-rose-500"
                    >
                      移除
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {create.isError && (
            <p className="rounded-xl bg-red-50 px-3 py-2 text-xs text-red-600">
              建课失败：{String(create.error)}
            </p>
          )}
        </div>
      )}

      <div className="sticky bottom-0 mt-4 bg-slate-50/95 pt-3">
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
