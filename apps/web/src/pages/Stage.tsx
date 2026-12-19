import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { EventResponse } from "../api/types";
import VideoPlayer from "../components/VideoPlayer";
import OfflineBanner from "../components/OfflineBanner";
import LearningTutor from "../components/LearningTutor";
import Pet from "../pet/Pet";
import { useOnline } from "../hooks/useOnline";

const TYPE_LABEL: Record<string, string> = {
  goal: "本关目标",
  lecture: "短讲",
  example: "例题",
  video: "课内视频",
  prereq: "前置补讲",
  remedy: "补救",
  summary: "本关小结",
};

export default function Stage() {
  const { courseId, stageId } = useParams();
  const id = Number(courseId);
  const sid = Number(stageId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const online = useOnline();

  const current = useQuery({ queryKey: ["current", id], queryFn: () => api.current(id), refetchInterval: (query) => query.state.data?.progress.waiting_for_materials ? 1500 : false });
  const today = useQuery({ queryKey: ["today", id], queryFn: () => api.today(id) });
  const card = current.data?.card ?? null;

  useEffect(() => {
    const actualStageId = current.data?.stage_id;
    if (actualStageId && actualStageId !== sid) {
      navigate(`/courses/${id}/stage/${actualStageId}`, { replace: true });
    }
  }, [current.data?.stage_id, id, sid, navigate]);

  const summary = useQuery({
    queryKey: ["summary", id, sid],
    queryFn: () => api.summary(id, sid),
    enabled: card?.type === "summary",
  });

  const [selected, setSelected] = useState<string | null>(null);
  const [tutorOpen, setTutorOpen] = useState(false);
  const [tutorBusy, setTutorBusy] = useState(false);
  const [feedback, setFeedback] = useState<EventResponse | null>(null);
  const [helpPanel, setHelpPanel] = useState<{ level: number; title: string; content: string } | null>(
    null,
  );

  const refreshLearningStats = () => {
    for (const key of ["today", "reviews", "mastery"]) {
      queryClient.invalidateQueries({ queryKey: [key, id] });
    }
  };

  const reset = () => {
    setSelected(null);
    setFeedback(null);
    setHelpPanel(null);
  };

  const refresh = () => {
    reset();
    queryClient.invalidateQueries({ queryKey: ["current", id] });
  };

  const answer = useMutation({
    mutationFn: (optionId: string) =>
      api.event(id, {
        type: "answer",
        question_id: card?.payload.question_id,
        selected: optionId,
      }),
    onSuccess: (res) => {
      setFeedback(res);
      refreshLearningStats();
    },
  });

  const help = useMutation({
    mutationFn: (level: number) =>
      api.event(id, {
        type: "help",
        question_id: card?.payload.question_id,
        help_level: level,
      }),
    onSuccess: (res) => res.help && setHelpPanel(res.help),
  });

  const skip = useMutation({
    mutationFn: () => api.event(id, { type: "skip" }),
    onSuccess: () => {
      refreshLearningStats();
      refresh();
    },
  });

  const back = useMutation({
    mutationFn: () => api.backCard(id),
    onSuccess: () => {
      reset();
      queryClient.invalidateQueries({ queryKey: ["current", id] });
      queryClient.invalidateQueries({ queryKey: ["stages", id] });
    },
  });

  const onContinue = () => {
    if (feedback) {
      refresh();
      return;
    }
    skip.mutate();
  };

  if (current.isLoading) {
    return <p className="p-8 text-center text-sm text-slate-400">加载中…</p>;
  }
  if (current.isError) {
    return <p className="p-8 text-center text-sm text-red-500">关卡加载失败</p>;
  }

  if (current.data?.progress.waiting_for_materials) {
    return <div className="mx-auto flex min-h-full max-w-[430px] flex-col items-center justify-center gap-4 px-6 text-center">
      <p className="font-medium text-slate-900">下一关仍在编排中</p>
      <p className="text-sm text-slate-500">关卡就绪后将自动显示，你也可以查看后台进度。</p>
      <button onClick={() => navigate(`/courses/${id}/build`)} className="rounded-xl bg-slate-900 px-4 py-2 text-sm text-white">查看编课进度</button>
    </div>;
  }

  if (current.data?.finished || !card) {
    return (
      <div className="mx-auto flex min-h-full max-w-[430px] flex-col items-center justify-center gap-4 bg-slate-50 px-8">
        <p className="text-lg font-medium text-slate-900">这门课学完了</p>
        <p className="text-center text-sm text-slate-500">回课程页继续学习，或到学习报告查看能力证据。</p>
        <button
          onClick={() => navigate(`/courses/${id}`)}
          className="rounded-xl bg-slate-900 px-6 py-3 text-sm text-white"
        >
          回课程页
        </button>
      </div>
    );
  }

  const isQuestion = card.type === "question";
  const authoredBy = card.payload.authored_by;
  const sourceLabel =
    authoredBy === "llm" ? (isQuestion ? "AI 题" : "AI 精讲") : authoredBy === "rules" ? (isQuestion ? "规则题" : "资料摘录") : null;
  const progress = current.data!.progress;
  const canContinue = isQuestion ? Boolean(feedback) : true;

  return (
    <div className="mx-auto min-h-full max-w-[430px] xl:grid xl:max-w-[1200px] xl:grid-cols-[minmax(0,1fr)_360px] xl:items-start xl:gap-6 xl:px-6 xl:py-5">
    <div className="flex min-h-full min-w-0 flex-col bg-slate-50 pb-28 xl:pb-3">
      <header className="px-5 pt-8 pb-2">
        <div className="flex items-center justify-between">
          <button onClick={() => navigate(`/courses/${id}`)} className="text-sm text-slate-400">
            ← 课程
          </button>
          <span className="text-[11px] text-slate-400">
            第 {progress.cursor + 1}/{progress.total} 张
          </span>
        </div>
        <div className="mt-3 h-1 overflow-hidden rounded-full bg-slate-200">
          <div
            className="h-full rounded-full bg-blue-600"
            style={{ width: `${Math.min(100, (progress.cursor / Math.max(1, progress.total)) * 100)}%` }}
          />
        </div>
        <p className="mt-2 text-[11px] text-slate-400">{current.data!.concept}</p>
        <div className="mt-3">
          <Pet inLesson answerFeedback={feedback} />
        </div>
      </header>

      <main className="flex-1 px-5 pt-2">
        <OfflineBanner />
        {today.data?.exhausted && (
          <p className="mb-3 rounded-xl bg-amber-50 px-3 py-2 text-[11px] text-amber-700">
            今日 {today.data.daily_minutes} 分钟预算已用完，建议在这张卡停下；下次回来会从同一位置继续。
          </p>
        )}
        <article className="rounded-2xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-[11px] tracking-wider text-slate-400">
              {TYPE_LABEL[card.type] ?? "卡片"}
            </p>
            {sourceLabel && (
              <span className="rounded-full bg-slate-50 px-2 py-0.5 text-[10px] text-slate-500">
                {sourceLabel}
              </span>
            )}
          </div>

          {card.payload.title && (
            <h2 className="mt-2 text-base font-medium text-slate-900">{card.payload.title}</h2>
          )}

          {card.payload.text && (
            <p className="mt-2 whitespace-pre-wrap text-[15px] leading-7 text-slate-700">
              {card.payload.text}
            </p>
          )}

          {card.payload.citations && card.payload.citations.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {card.payload.citations.map((c, i) => (
                <button
                  key={i}
                  disabled={!c.evidence_id}
                  onClick={() =>
                    c.evidence_id && navigate(`/courses/${id}/evidence/${c.evidence_id}`)
                  }
                  className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] text-blue-700 disabled:opacity-40"
                >
                  引用{typeof c.page === "number" ? ` · 第 ${c.page} 页` : ""}
                </button>
              ))}
            </div>
          )}

          {card.type === "video" && card.payload.resource_id && (
            <VideoPlayer
              courseId={id}
              resourceId={card.payload.resource_id}
              title={card.payload.title ?? "课内视频"}
              src={card.payload.src}
              startMs={card.payload.start_ms ?? 0}
              endMs={card.payload.end_ms ?? 0}
            />
          )}

          {isQuestion && (
            <>
              <h2 className="mt-1 text-[15px] font-medium leading-7 text-slate-900">
                {card.payload.stem}
              </h2>
              {card.payload.retest_of && (
                <p className="mt-1 text-[11px] text-amber-600">这是一道复测题，用来确认真的学会了。</p>
              )}

              <div className="mt-4 space-y-2">
                {card.payload.options?.map((opt) => {
                  const active = selected === opt.id;
                  const showState = feedback !== null;
                  const isRight = feedback?.correct_option_id === opt.id;
                  return (
                    <button
                      key={opt.id}
                      disabled={showState}
                      onClick={() => setSelected(opt.id)}
                      className={`w-full rounded-xl border px-4 py-3 text-left text-sm transition ${
                        showState
                          ? isRight
                            ? "border-emerald-400 bg-emerald-50 text-emerald-900"
                            : active
                              ? "border-red-300 bg-red-50 text-red-900"
                              : "border-slate-200 bg-white text-slate-400"
                          : active
                            ? "border-blue-600 bg-blue-50 text-slate-900"
                            : "border-slate-200 bg-white text-slate-700"
                      }`}
                    >
                      <span className="mr-2 text-xs text-slate-400">{opt.id.toUpperCase()}</span>
                      {opt.text}
                    </button>
                  );
                })}
              </div>

              {!feedback && (
                <div className="mt-4 flex gap-2">
                  {[
                    { level: 1, label: "一点提示" },
                    { level: 2, label: "分步引导" },
                    { level: 3, label: "完整讲解" },
                  ].map((item) => (
                    <button
                      key={item.level}
                      onClick={() => help.mutate(item.level)}
                      disabled={tutorBusy || help.isPending || answer.isPending || !online}
                      className="flex-1 rounded-lg border border-slate-200 py-2 text-[11px] text-slate-500"
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              )}

              {helpPanel && !feedback && (
                <div className="mt-3 rounded-xl bg-amber-50 px-4 py-3">
                  <p className="text-[11px] font-medium text-amber-700">
                    {helpPanel.title}（用了帮助，这题答对记“辅助完成”）
                  </p>
                  <p className="mt-1 whitespace-pre-wrap text-[13px] leading-6 text-amber-900">
                    {helpPanel.content}
                  </p>
                </div>
              )}
            </>
          )}

          {card.type === "summary" && summary.data && (
            <div className="mt-3 space-y-1 text-sm text-slate-600">
              <p>
                本关正确率：
                {summary.data.accuracy === null ? "未测" : `${summary.data.accuracy} 分`}
              </p>
              <p>独立证据：{summary.data.evidence_count} 条</p>
              {summary.data.mastery_probability != null && (
                <p>
                  BKT 掌握概率：{Math.round(summary.data.mastery_probability * 100)}%
                  {summary.data.mastery_label ? `（${summary.data.mastery_label}）` : ""}
                </p>
              )}
              <div className="mt-2 grid grid-cols-2 gap-1">
                {Object.entries(summary.data.dimensions)
                  .filter(([, dim]) => dim.tested)
                  .map(([name, dim]) => (
                    <p key={name} className="text-[10px] text-slate-500">
                      {name}：{dim.score}
                      {dim.provisional ? "（暂定）" : `（样本${dim.samples}）`}
                    </p>
                  ))}
              </div>
            </div>
          )}
        </article>

        {feedback && (
          <section
            className={`mt-3 rounded-2xl border p-4 ${
              feedback.correct
                ? "border-emerald-200 bg-emerald-50"
                : "border-red-200 bg-red-50"
            }`}
          >
            <p className={`text-sm font-medium ${feedback.correct ? "text-emerald-800" : "text-red-800"}`}>
              {feedback.correct ? "答对了" : "这一步没对"}
              {feedback.independent === false && " · 记辅助完成"}
            </p>
            {!feedback.correct && feedback.error_cause && (
              <p className="mt-1 text-[11px] text-red-500">
                错因：{feedback.error_cause_label ?? feedback.error_cause}
              </p>
            )}
            {feedback.retest && (
              <p className={`mt-1 text-[11px] ${feedback.retest.passed ? "text-emerald-700" : "text-red-500"}`}>
                {feedback.retest.passed ? "本次复测通过" : "本次复测未通过，已继续安排补救"}
              </p>
            )}
            {feedback.descent && (
              <p className="mt-1 text-[12px] text-amber-700">
                连续两轮没过：先退到更小的前置点，原关已标待复测
              </p>
            )}
            {feedback.prerequisite && (
              <div className="mt-2 rounded-xl bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-800">
                <p className="font-medium">
                  {feedback.prerequisite.title}（约 {feedback.prerequisite.minutes} 分钟，可跳过）
                </p>
                <p>{feedback.prerequisite.text}</p>
              </div>
            )}
            {feedback.ability && (
              <p className="mt-1 text-[11px] text-slate-500">
                能力 θ {feedback.ability.theta_before} → {feedback.ability.theta_after}
                {" · "}本题难度 b {feedback.ability.difficulty_before} →{" "}
                {feedback.ability.difficulty_after}
              </p>
            )}
            {feedback.knowledge && (
              <p className="mt-1 text-[11px] text-slate-500">
                BKT 掌握概率 {Math.round((feedback.knowledge.probability ?? 0) * 100)}%
                {" · "}{feedback.knowledge.label}
                {" · "}独立证据 {feedback.knowledge.evidence_count} 题
              </p>
            )}
            {feedback.remedy && (
              <div className="mt-2">
                <p className="text-[13px] font-medium text-slate-800">{feedback.remedy.title}</p>
                <p className="mt-1 whitespace-pre-wrap text-[13px] leading-6 text-slate-600">{feedback.remedy.text}</p>
                {feedback.remedy.citations && feedback.remedy.citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {feedback.remedy.citations.map((citation, index) => (
                      <button
                        key={`${citation.evidence_id}-${index}`}
                        type="button"
                        disabled={!citation.evidence_id}
                        onClick={() =>
                          citation.evidence_id && navigate(`/courses/${id}/evidence/${citation.evidence_id}`)
                        }
                        className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] text-blue-700 disabled:opacity-40"
                      >
                        回看依据{citation.page ? ` · 第 ${citation.page} 页` : ""}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
        )}
      </main>

      <div className="fixed inset-x-0 bottom-0 mx-auto flex max-w-[430px] gap-2 border-t border-slate-200 bg-white/95 px-5 py-3 backdrop-blur xl:sticky xl:inset-x-auto xl:mx-0 xl:mt-4 xl:max-w-none xl:rounded-xl xl:px-3">
        <button type="button" onClick={() => setTutorOpen(!tutorOpen)} aria-expanded={tutorOpen} className="shrink-0 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-medium text-slate-800 xl:hidden">
          {tutorOpen ? "收起助教" : "AI 提问"}
        </button>
        <button
          type="button"
          onClick={() => back.mutate()}
          disabled={!current.data?.progress.can_back || back.isPending || answer.isPending}
          aria-label="返回上一张卡片"
          className="shrink-0 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-medium text-slate-700 disabled:opacity-40"
        >
          {back.isPending ? "回退中…" : "上一张"}
        </button>
        {isQuestion && !feedback ? (
          <button
            disabled={!selected || answer.isPending || help.isPending || tutorBusy || !online}
            onClick={() => selected && answer.mutate(selected)}
            className="w-full rounded-xl bg-slate-900 py-3 text-base font-medium text-white disabled:opacity-40"
          >
            {answer.isPending ? "判分中…" : online ? "提交" : "离线中（需联网作答）"}
          </button>
        ) : (
          <button
            onClick={onContinue}
            disabled={!canContinue || skip.isPending || tutorBusy}
            className="w-full rounded-xl bg-slate-900 py-3 text-base font-medium text-white disabled:opacity-40"
          >
            继续
          </button>
        )}
      </div>
    </div>
    <LearningTutor
      key={id}
      courseId={id}
      card={card}
      concept={current.data!.concept}
      assessment={isQuestion && !feedback}
      mobileOpen={tutorOpen}
      onClose={() => setTutorOpen(false)}
      onBusy={setTutorBusy}
      online={online}
      disabled={answer.isPending || help.isPending || skip.isPending}
    />
    </div>
  );
}
