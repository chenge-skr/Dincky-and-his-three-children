import { useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

const MODE_DOT: Record<string, string> = {
  fast: "bg-amber-400",
  steady: "bg-blue-500",
  deep: "bg-emerald-500",
};

export default function Shell() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const match = location.pathname.match(/^\/courses\/(\d+)/);
  const cid = match ? Number(match[1]) : null;
  const courses = useQuery({ queryKey: ["courses"], queryFn: () => api.courses() });
  const active = courses.data?.find((c) => c.id === cid);

  const go = (to: string) => {
    navigate(to);
    setOpen(false);
  };

  const functions = cid
    ? [
        { label: "学习总览", to: `/courses/${cid}` },
        { label: "课内问答", to: `/courses/${cid}/chat` },
        { label: "课程质检", to: `/courses/${cid}/qc` },
        { label: "推导批改", to: `/courses/${cid}/derive` },
        { label: "题库校准", to: `/courses/${cid}/calibration` },
        { label: "双语术语", to: `/courses/${cid}/terms` },
      ]
    : [];

  return (
    <div className="flex h-full bg-slate-50">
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
            <span className="text-base leading-none">＋</span> 新主题
          </button>
        </div>

        <div className="mt-4 flex-1 overflow-y-auto px-3 pb-4">
          <p className="px-1 pb-1 text-[11px] text-slate-400">主题</p>
          <div className="space-y-1">
            {courses.data?.map((c) => (
              <button
                key={c.id}
                onClick={() => go(`/courses/${c.id}/chat`)}
                className={`flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-[13px] ${
                  cid === c.id ? "bg-slate-100 text-slate-900" : "text-slate-600 hover:bg-slate-50"
                }`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${MODE_DOT[c.mode] ?? "bg-slate-400"}`} />
                <span className="truncate">{c.subject}</span>
              </button>
            ))}
            {courses.data?.length === 0 && (
              <p className="px-2 text-[11px] text-slate-400">还没有主题</p>
            )}
          </div>

          {functions.length > 0 && (
            <>
              <p className="mt-5 px-1 pb-1 text-[11px] text-slate-400">
                功能 · {active?.subject ?? ""}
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
