import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { EventResponse } from "../api/types";
import { usePrefs } from "../prefs";

export default function Reviews() {
  const { courseId } = useParams();
  const id = Number(courseId);
  const navigate = useNavigate();
  const { t, lang } = usePrefs();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<EventResponse | null>(null);
  const [seen, setSeen] = useState<number[]>([]);

  const reviews = useQuery({
    queryKey: ["reviews", id],
    queryFn: () => api.reviews(id),
  });

  const answer = useMutation({
    mutationFn: (optionId: string) =>
      api.event(id, {
        type: "answer",
        question_id: current?.question_id,
        selected: optionId,
        review: true,
      }),
    onSuccess: (res) => setFeedback(res),
  });

  const current = reviews.data?.due.find((item) => !seen.includes(item.question_id));

  const next = () => {
    if (!current) return;
    setSeen((rows) => [...rows, current.question_id]);
    setSelected(null);
    setFeedback(null);
    queryClient.invalidateQueries({ queryKey: ["reviews", id] });
  };

  return (
    <div className="mx-auto min-h-full max-w-[820px] bg-slate-50 px-5 pt-8 pb-12">
      <button onClick={() => navigate(`/courses/${id}`)} className="text-sm text-slate-400">
        {t("← 课程")}
      </button>
      <h1 className="mt-3 text-2xl font-semibold text-slate-900">{t("错题重练")}</h1>
      <p className="mt-1 text-xs text-slate-500">
        {t("错题立即到期，答对后按课程模式的间隔进入下一次复习。只做独立作答。")}
      </p>

      {reviews.isLoading && (
        <p className="mt-8 text-sm text-slate-400">{t("正在读取错题重练…")}</p>
      )}
      {reviews.isError && (
        <p className="mt-8 text-sm text-red-500">{t("错题重练加载失败")}</p>
      )}

      {reviews.data && !current && (
        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 text-center">
          <p className="text-sm font-medium text-slate-700">{t("现在没有到期复习题")}</p>
          <p className="mt-1 text-xs text-slate-400">
            {reviews.data.upcoming
              ? lang === "en"
                ? `${reviews.data.upcoming} reviews scheduled; they'll appear here when due.`
                : `还有 ${reviews.data.upcoming} 道待排期复习题，到期后会出现在这里。`
              : t("先完成当前关卡，做错的题会自动进入这里。")}
          </p>
        </section>
      )}

      {current && (
        <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-slate-400">{current.concept_name}</span>
            <span className="text-[11px] text-slate-400">
              {lang === "en" ? "Due" : "待复习"} {reviews.data?.due.length ?? 0}
            </span>
          </div>
          <h2 className="mt-2 text-base font-medium leading-7 text-slate-900">{current.stem}</h2>

          <div className="mt-4 space-y-2">
            {current.options.map((opt) => {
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

          {!feedback ? (
            <button
              onClick={() => selected && answer.mutate(selected)}
              disabled={!selected || answer.isPending}
              className="mt-4 w-full rounded-xl bg-slate-900 py-3 text-sm font-medium text-white disabled:opacity-40"
            >
              {answer.isPending ? t("提交中…") : t("提交复习")}
            </button>
          ) : (
            <button
              onClick={next}
              className="mt-4 w-full rounded-xl bg-slate-900 py-3 text-sm font-medium text-white"
            >
              {t("下一题")}
            </button>
          )}
          {answer.isError && (
            <p className="mt-2 text-[11px] text-red-500">{t("提交失败，请稍后重试")}</p>
          )}
          {feedback && (
            <div
              className={`mt-4 rounded-xl border p-3 ${
                feedback.correct
                  ? "border-emerald-200 bg-emerald-50"
                  : "border-red-200 bg-red-50"
              }`}
            >
              <p className="text-sm font-medium text-slate-900">
                {feedback.correct ? t("复习通过") : t("还需要再练")}
              </p>
              {feedback.error_cause && (
                <p className="mt-1 text-[11px] text-slate-500">
                  {lang === "en" ? "Cause: " : "错因："}{feedback.error_cause}
                </p>
              )}
              {feedback.remedy && (
                <div className="mt-2 text-[12px] leading-6 text-slate-700">
                  <p className="font-medium">{feedback.remedy.title}</p>
                  <p>{feedback.remedy.text}</p>
                </div>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
