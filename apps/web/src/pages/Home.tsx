import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { IntakeResult, Mode } from "../api/types";

const MODES: { key: Mode; name: string; desc: string }[] = [
  { key: "fast", name: "速成", desc: "只学高频考点与必要先修" },
  { key: "steady", name: "稳扎稳打", desc: "覆盖全部必学点，两道题过关" },
  { key: "deep", name: "厚积薄发", desc: "全部知识点 + 1.2 倍练习与更多复习" },
];

export default function Home() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const showForm = params.get("new") === "1";

  const [subject, setSubject] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [goal, setGoal] = useState("期末备考");
  const [mode, setMode] = useState<Mode>("steady");
  const [days, setDays] = useState(7);
  const [minutes, setMinutes] = useState(30);
  const [draft, setDraft] = useState("");
  const [intake, setIntake] = useState<IntakeResult | null>(null);
  const [parseError, setParseError] = useState("");

  const packs = useQuery({ queryKey: ["packs"], queryFn: () => api.packs() });
  const openForm = () => setParams({ new: "1" });

  const create = useMutation({
    mutationFn: async () => {
      const course = await api.createCourse({
        pack_id: "",
        subject: subject.trim() || "我的主题",
        goal_type: goal,
        mode,
        deadline_days: days,
        daily_minutes: minutes,
      });
      if (file) {
        try {
          await api.upload(course.id, file);
        } catch {
          // 上传失败不阻塞建课，课程页会显示未解析提示
        }
      }
      return course;
    },
    onSuccess: (course) => navigate(`/courses/${course.id}/build`),
  });

  const parseText = useMutation({
    mutationFn: (text: string) => api.parseIntake(text),
    onSuccess: (result, text) => {
      setSubject(result.subject || text);
      setGoal(result.goal_type);
      setMode(result.mode);
      setDays(result.deadline_days);
      setMinutes(result.daily_minutes);
      setIntake(result);
      setParseError("");
      setDraft("");
      openForm();
    },
    onError: (_error, text) => {
      setSubject(text);
      setIntake(null);
      setParseError("智能识别失败，已按原文填入“学什么”，请手动调整。");
      openForm();
    },
  });

  return (
    <div className="mx-auto flex min-h-full max-w-3xl flex-col px-4 pb-4 pt-10">
      {!showForm ? (
        <div className="flex flex-1 flex-col items-center justify-center text-center">
          <h1 className="text-2xl font-semibold text-slate-900">今天想学点什么？</h1>
          <p className="mt-2 text-sm text-slate-500">
            给我目标和时间，我把资料编成一关一关的短课。
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-2">
              {packs.data?.map((p) => (
                <button
                  key={p.id}
                  onClick={() => {
                    setSubject(p.subject);
                    setIntake(null);
                    setParseError("");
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
            <span className="rounded-full bg-slate-900 px-3 py-1 text-[11px] text-white">新主题</span>
            <button
              onClick={() => {
                setParams({});
                setIntake(null);
                setParseError("");
              }}
              className="text-xs text-slate-400"
            >
              取消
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
              {intake.matched_pack && (
                <p className="text-emerald-700">命中预置课包（{intake.matched_pack}），会直接使用校订好的内容。</p>
              )}
              {intake.notes.length > 0 && (
                <p className="text-slate-500">说明：{intake.notes.join("；")}</p>
              )}
            </div>
          )}
          {parseError && (
            <p className="rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-700">{parseError}</p>
          )}

          <label className="block rounded-2xl border border-slate-200 bg-white p-4">
            <span className="text-xs font-medium text-slate-500">学什么</span>
            <input
              autoFocus
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              className="mt-1 w-full bg-transparent text-base outline-none"
              placeholder="例如：线性代数、概率论、Python 入门"
            />
          </label>

          <label className="block rounded-2xl border border-slate-200 bg-white p-4">
            <span className="text-xs font-medium text-slate-500">学到什么程度</span>
            <select
              className="mt-1 w-full bg-transparent text-base outline-none"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
            >
              <option>期末备考</option>
              <option>考研</option>
              <option>补基础</option>
              <option>就业</option>
            </select>
          </label>

          <section>
            <p className="mb-2 px-1 text-xs font-medium text-slate-500">用哪种强度</p>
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
                      <span className="text-base font-medium text-slate-900">{item.name}</span>
                      {active && <span className="text-xs text-blue-600">已选</span>}
                    </div>
                    <p className="mt-1 text-xs text-slate-500">{item.desc}</p>
                  </button>
                );
              })}
            </div>
          </section>

          <div className="grid grid-cols-2 gap-3">
            <label className="rounded-2xl border border-slate-200 bg-white p-4">
              <span className="text-xs font-medium text-slate-500">多久学完（天）</span>
              <input
                type="number"
                min={1}
                className="mt-1 w-full text-base outline-none"
                value={days}
                onChange={(e) => setDays(Number(e.target.value) || 1)}
              />
            </label>
            <label className="rounded-2xl border border-slate-200 bg-white p-4">
              <span className="text-xs font-medium text-slate-500">每天（分钟）</span>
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
            资料可以先不传。系统会用预置课包与公开大纲匹配，缺什么会在覆盖矩阵里标出来。
          </p>

          <label className="block rounded-2xl border border-dashed border-slate-300 bg-white p-4">
            <span className="text-xs font-medium text-slate-600">
              上传你的资料（可选，支持 PPT / PPTX / PDF / MP4 视频）
            </span>
            <p className="mt-1 text-[11px] leading-5 text-slate-400">
              把现有课件、讲义或录播课传进来，系统会解析成文本片段，作为这门课的依据；不传也可以先开始。
            </p>
            <input
              type="file"
              accept=".ppt,.pptx,.pdf,.mp4,.mov,.webm,.mkv"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="mt-2 block w-full text-xs text-slate-500 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-900 file:px-3 file:py-1.5 file:text-[11px] file:text-white"
            />
            {file && (
              <p className="mt-1 text-[11px] text-slate-500">
                已选：{file.name}（{(file.size / 1024 / 1024).toFixed(1)} MB）
              </p>
            )}
          </label>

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
              parseText.mutate(draft.trim());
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
              placeholder="描述你想学什么，例如：概率论期末冲刺，7 天"
              className="max-h-32 flex-1 resize-none bg-transparent px-1 py-2 text-sm outline-none"
            />
            <button
              type="submit"
              disabled={!draft.trim() || parseText.isPending}
              className="rounded-lg bg-slate-900 px-3 py-2 text-xs text-white disabled:opacity-40"
            >
              {parseText.isPending ? "解析中…" : "发送"}
            </button>
          </form>
        ) : (
          <button
            onClick={() => create.mutate()}
            disabled={create.isPending}
            className="w-full rounded-xl bg-slate-900 py-3 text-sm font-medium text-white disabled:opacity-40"
          >
            {create.isPending ? "正在编课…" : "开始"}
          </button>
        )}
      </div>
    </div>
  );
}
