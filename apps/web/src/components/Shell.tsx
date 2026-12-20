import { useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { usePrefs } from "../prefs";
import Pet from "../pet/Pet";

const MODE_DOT: Record<string, string> = {
  fast: "bg-amber-400",
  steady: "bg-blue-500",
  deep: "bg-emerald-500",
};

const COURSE_QUERY_KEYS = new Set([
  "course",
  "goal",
  "plan",
  "stages",
  "mastery",
  "resources",
  "today",
  "diffs",
  "messages",
  "evidence",
  "summary",
  "build",
  "traces",
  "current",
  "reviews",
  "report",
]);

export default function Shell() {
  const [open, setOpen] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const { t } = usePrefs();
  const match = location.pathname.match(/^\/courses\/(\d+)/);
  const cid = match ? Number(match[1]) : null;
  const courses = useQuery({ queryKey: ["courses"], queryFn: () => api.courses() });
  const active = courses.data?.find((c) => c.id === cid);

  const removeCourse = useMutation({
    mutationFn: (id: number) => api.deleteCourse(id),
    onSuccess: (result, id) => {
      setDeletingId(null);
      queryClient.removeQueries({
        predicate: (query) => {
          const [name, keyId] = query.queryKey;
          return (
            typeof name === "string" &&
            COURSE_QUERY_KEYS.has(name) &&
            keyId === id
          );
        },
      });
      queryClient.invalidateQueries({ queryKey: ["courses"] });
      if (cid === id) navigate("/", { replace: true });
      if (!result.files_deleted) {
        window.alert("主题数据已删除，但部分上传缓存未能清理，请稍后检查 data/uploads 目录。");
      }
    },
    onError: (error) => {
      setDeletingId(null);
      window.alert(`删除失败：${(error as Error).message}`);
    },
  });

  const requestDelete = (id: number, subject: string) => {
    if (removeCourse.isPending) return;
    const confirmed = window.confirm(
      `删除主题「${subject}」？\n\n主题下的资料、关卡、题目、作答记录、构建轨迹和上传缓存都会删除，且不能恢复。`,
    );
    if (!confirmed) return;
    setDeletingId(id);
    removeCourse.mutate(id);
  };

  const go = (to: string) => {
    navigate(to);
    setOpen(false);
  };

  const functions = cid
    ? [
        { label: t("学情地图"), to: `/courses/${cid}/analytics` },
        { label: t("学习总览"), to: `/courses/${cid}` },
        { label: t("错题重练"), to: `/courses/${cid}/reviews` },
        { label: t("学习报告"), to: `/courses/${cid}/report` },
      ]
    : [];

  return (
    <div className="flex h-full bg-slate-50">
      <Pet />
      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-[248px] shrink-0 flex-col border-r border-slate-200 bg-white transition-transform md:static md:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between px-4 pb-3 pt-5">
          <span className="text-sm font-semibold text-slate-900">学习通道</span>
          <button onClick={() => setOpen(false)} className="text-slate-400 md:hidden">
            ✕
          </button>
        </div>

        <div className="px-3">
          <button
            onClick={() => go("/?new=1")}
            className="flex w-full items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"
          >
            <span className="text-base leading-none">＋</span> {t("新主题")}
          </button>
        </div>

        <div className="mt-4 flex-1 overflow-y-auto px-3 pb-4">
          <p className="px-1 pb-1 text-[11px] text-slate-400">{t("主题")}</p>
          <div className="space-y-1">
            {courses.data?.map((c) => (
              <div key={c.id} className="flex items-center gap-0.5">
                <button
                  onClick={() => go(`/courses/${c.id}`)}
                  className={`flex min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-2 text-left text-[13px] ${
                    cid === c.id ? "bg-slate-100 text-slate-900" : "text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${MODE_DOT[c.mode] ?? "bg-slate-400"}`} />
                  <span className="truncate">{c.subject}</span>
                </button>
                <button
                  type="button"
                  onClick={() => requestDelete(c.id, c.subject)}
                  disabled={deletingId === c.id || removeCourse.isPending}
                  title="删除主题及其后台缓存"
                  aria-label={`删除主题 ${c.subject}`}
                  className="shrink-0 rounded-md p-2 text-slate-400 transition hover:bg-red-50 hover:text-red-600 disabled:cursor-wait disabled:opacity-40"
                >
                  {deletingId === c.id ? (
                    <span className="text-[11px] leading-none">…</span>
                  ) : (
                    <svg
                      viewBox="0 0 24 24"
                      className="h-3.5 w-3.5"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="M3 6h18" />
                      <path d="M8 6V4h8v2" />
                      <path d="M19 6l-1 14H6L5 6" />
                      <path d="M10 11v5M14 11v5" />
                    </svg>
                  )}
                </button>
              </div>
            ))}
            {courses.data?.length === 0 && (
              <p className="px-2 text-[11px] text-slate-400">{t("还没有主题")}</p>
            )}
          </div>

          {functions.length > 0 && (
            <>
              <p className="mt-5 px-1 pb-1 text-[11px] text-slate-400">
                {t("功能")} · {active?.subject ?? ""}
              </p>
              <div className="space-y-0.5">
                {functions.map((f) => (
                  <button
                    key={f.to}
                    onClick={() => go(f.to)}
                    className={`block w-full rounded-lg px-2 py-1.5 text-left text-[13px] ${
                      location.pathname === f.to
                        ? "bg-slate-100 text-slate-900"
                        : "text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </>
          )}

          <div className="mt-5 border-t border-slate-200 pt-3">
            <button
              onClick={() => go("/settings")}
              className={`flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-[13px] ${
                location.pathname === "/settings"
                  ? "bg-slate-100 text-slate-900"
                  : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              <svg
                viewBox="0 0 24 24"
                className="h-4 w-4 shrink-0"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <circle cx="12" cy="12" r="3" />
                <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.88l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.88-.34 1.7 1.7 0 0 0-1.03 1.56V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1.11-1.56 1.7 1.7 0 0 0-1.88.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.7 1.7 0 0 0 .34-1.88 1.7 1.7 0 0 0-1.56-1.03H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.65 8.9a1.7 1.7 0 0 0-.34-1.88l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.7 1.7 0 0 0 1.88.34H9a1.7 1.7 0 0 0 1.03-1.56V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1.03 1.56 1.7 1.7 0 0 0 1.88-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.88V9a1.7 1.7 0 0 0 1.56 1.03H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.51 1.03z" />
              </svg>
              {t("设置")}
            </button>
            <button
              onClick={() => go("/feedback")}
              className={`mt-1 flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-[13px] ${
                location.pathname === "/feedback"
                  ? "bg-slate-100 text-slate-900"
                  : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              <svg
                viewBox="0 0 24 24"
                className="h-4 w-4 shrink-0"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
              </svg>
              {t("意见反馈")}
            </button>
          </div>
        </div>
      </aside>

      {open && (
        <div
          className="fixed inset-0 z-20 bg-black/30 md:hidden"
          onClick={() => setOpen(false)}
        />
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-3 md:hidden">
          <button onClick={() => setOpen(true)} className="text-slate-600">
            ☰
          </button>
          <span className="text-sm font-medium text-slate-800">
            {active?.subject ?? "学习通道"}
          </span>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto">
          <Outlet />
        </div>
      </div>
    </div>
  );
}
