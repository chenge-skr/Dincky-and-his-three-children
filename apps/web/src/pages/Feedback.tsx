import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { FeedbackType } from "../api/types";
import { usePrefs } from "../prefs";
import "./Preferences.css";

const CLIENT_KEY = "learning-channel-client-id";
const MAX_IMAGES = 3;
const MAX_IMAGE_BYTES = 2 * 1024 * 1024;

function getClientId(): string {
  try {
    let id = window.localStorage.getItem(CLIENT_KEY);
    if (!id) {
      id =
        typeof crypto !== "undefined" && "randomUUID" in crypto
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      window.localStorage.setItem(CLIENT_KEY, id);
    }
    return id;
  } catch {
    return `anon-${Date.now()}`;
  }
}

const TYPES: { value: FeedbackType; label: string }[] = [
  { value: "issue", label: "问题反馈" },
  { value: "suggest", label: "功能建议" },
  { value: "other", label: "其他" },
];

function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("read failed"));
    reader.readAsDataURL(file);
  });
}

function formatTime(value: string): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

export default function Feedback() {
  const { t, lang } = usePrefs();
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [clientId] = useState(getClientId);

  const [type, setType] = useState<FeedbackType>("issue");
  const [rating, setRating] = useState(0);
  const [hoverRating, setHoverRating] = useState(0);
  const [content, setContent] = useState("");
  const [images, setImages] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  const mine = useQuery({
    queryKey: ["my-feedback", clientId],
    queryFn: () => api.myFeedback(clientId),
  });

  const submit = useMutation({
    mutationFn: () =>
      api.createFeedback({ client_id: clientId, type, rating, content: content.trim(), images }),
    onSuccess: () => {
      setContent("");
      setRating(0);
      setImages([]);
      setError("");
      setDone(true);
      queryClient.invalidateQueries({ queryKey: ["my-feedback", clientId] });
      window.setTimeout(() => setDone(false), 4000);
    },
    onError: (err) => setError((err as Error).message),
  });

  useEffect(() => {
    if (error) setError("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [type, rating, content]);

  const onPickFiles = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!files.length) return;
    const room = MAX_IMAGES - images.length;
    if (room <= 0) {
      setError(t("最多上传 3 张截图"));
      return;
    }
    const picked: string[] = [];
    for (const file of files.slice(0, room)) {
      if (file.size > MAX_IMAGE_BYTES) {
        setError(t("单张截图不能超过 2MB"));
        continue;
      }
      try {
        picked.push(await fileToDataUrl(file));
      } catch {
        setError(t("截图读取失败，请重试"));
      }
    }
    if (picked.length) setImages((prev) => [...prev, ...picked].slice(0, MAX_IMAGES));
  };

  const canSubmit = content.trim().length > 0 && !submit.isPending;

  return (
    <div className="prefs-page feedback-page mx-auto min-h-full max-w-[820px] bg-slate-50 px-5 pt-8 pb-16">
      <h1 className="text-2xl font-semibold text-slate-900">{t("意见反馈")}</h1>
      <p className="mt-1 text-xs leading-6 text-slate-500">
        {t("遇到问题或有点子？告诉我们，帮助把学习通道做得更好。")}
      </p>

      <section className="feedback-compose mt-6 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-medium text-slate-800">{t("反馈类型")}</h2>
        <div className="mt-3 grid grid-flow-col auto-cols-fr gap-2">
          {TYPES.map((item) => {
            const active = type === item.value;
            return (
              <button
                key={item.value}
                type="button"
                onClick={() => setType(item.value)}
                aria-pressed={active}
                className={`rounded-xl border px-2 py-2 text-sm transition ${
                  active
                    ? "border-blue-600 bg-blue-50 font-medium text-blue-700"
                    : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                }`}
              >
                {t(item.label)}
              </button>
            );
          })}
        </div>

        <h2 className="mt-6 text-sm font-medium text-slate-800">{t("整体体验")}</h2>
        <div className="mt-2 flex items-center gap-1" onMouseLeave={() => setHoverRating(0)}>
          {[1, 2, 3, 4, 5].map((star) => {
            const filled = star <= (hoverRating || rating);
            return (
              <button
                key={star}
                type="button"
                onMouseEnter={() => setHoverRating(star)}
                onClick={() => setRating(rating === star ? 0 : star)}
                aria-label={`${star} ${t("星")}`}
                className="px-0.5 text-2xl leading-none transition"
                style={{ color: filled ? "#e0a20a" : undefined }}
              >
                <span className={filled ? "" : "text-slate-300"}>★</span>
              </button>
            );
          })}
          <span className="ml-2 text-xs text-slate-400">
            {rating ? `${rating} / 5` : t("未评分")}
          </span>
        </div>

        <h2 className="mt-6 text-sm font-medium text-slate-800">{t("详细描述")}</h2>
        <textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          maxLength={1000}
          rows={5}
          placeholder={t("请描述你遇到的问题或想提的建议…")}
          className="mt-2 w-full resize-y rounded-xl border border-slate-200 bg-white p-3 text-sm outline-none focus:border-blue-500"
        />
        <p className="mt-1 text-right text-[11px] text-slate-400">{content.length} / 1000</p>

        <h2 className="mt-4 text-sm font-medium text-slate-800">
          {t("截图")} <span className="text-xs font-normal text-slate-400">{t("（选填，最多 3 张）")}</span>
        </h2>
        <div className="mt-2 flex flex-wrap gap-2">
          {images.map((src, index) => (
            <div key={index} className="relative">
              <img src={src} alt={`screenshot ${index + 1}`} className="h-16 w-16 rounded-lg border border-slate-200 object-cover" />
              <button
                type="button"
                onClick={() => setImages((prev) => prev.filter((_, i) => i !== index))}
                className="absolute -right-1.5 -top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-slate-800 text-[11px] text-white"
                aria-label={t("移除截图")}
              >
                ✕
              </button>
            </div>
          ))}
          {images.length < MAX_IMAGES && (
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="flex h-16 w-16 items-center justify-center rounded-lg border border-dashed border-slate-300 text-2xl text-slate-400 hover:border-blue-400 hover:text-blue-500"
              aria-label={t("添加截图")}
            >
              +
            </button>
          )}
          <input ref={fileRef} type="file" accept="image/*" multiple hidden onChange={onPickFiles} />
        </div>

        {error && <p className="mt-3 text-xs text-red-500">{error}</p>}
        {done && <p className="mt-3 text-xs text-emerald-600">{t("提交成功，感谢你的反馈！")}</p>}

        <button
          type="button"
          disabled={!canSubmit}
          onClick={() => submit.mutate()}
          className="mt-6 w-full rounded-xl bg-slate-900 py-3 text-sm font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {submit.isPending ? t("提交中…") : t("提交反馈")}
        </button>
      </section>

      <section className="feedback-history mt-8">
        <h2 className="text-base font-medium text-slate-900">{t("我的反馈")}</h2>
        <p className="mt-1 text-xs text-slate-500">
          {t("只有你能看到自己提交的反馈（按本机匿名标识区分）。")}
        </p>

        {mine.isLoading && <p className="mt-4 text-sm text-slate-400">{t("加载中…")}</p>}
        {mine.isError && <p className="mt-4 text-sm text-red-500">{t("反馈列表加载失败")}</p>}
        {mine.data?.total === 0 && (
          <p className="mt-4 rounded-xl border border-dashed border-slate-200 py-8 text-center text-sm text-slate-400">
            {t("还没有提交过反馈")}
          </p>
        )}

        <div className="mt-3 space-y-3">
          {mine.data?.items.map((item) => (
            <div key={item.id} className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">
                    {t(TYPES.find((x) => x.value === item.type)?.label ?? item.type)}
                  </span>
                  {item.rating > 0 && (
                    <span className="text-xs text-amber-600">{"★".repeat(item.rating)}</span>
                  )}
                </div>
                <span
                  className={`rounded-full px-2 py-0.5 text-[11px] ${
                    item.status === "resolved"
                      ? "bg-emerald-50 text-emerald-700"
                      : "bg-amber-50 text-amber-700"
                  }`}
                >
                  {item.status === "resolved" ? t("已处理") : t("待处理")}
                </span>
              </div>
              <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-slate-700">{item.content}</p>
              {item.images.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-2">
                  {item.images.map((src, i) => (
                    <a key={i} href={src} target="_blank" rel="noreferrer">
                      <img src={src} alt={`screenshot ${i + 1}`} className="h-14 w-14 rounded-md border border-slate-200 object-cover" />
                    </a>
                  ))}
                </div>
              )}
              <p className="mt-2 text-[11px] text-slate-400">
                {formatTime(item.created_at)} · {lang === "en" ? "ID" : "编号"} #{item.id}
              </p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
