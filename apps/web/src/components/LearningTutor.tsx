import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Card, MessageItem, QaResponse } from "../api/types";

interface Props {
  courseId: number;
  card: Card;
  concept: string | null;
  assessment: boolean;
  mobileOpen: boolean;
  onClose: () => void;
  onBusy: (busy: boolean) => void;
  online: boolean;
  disabled: boolean;
}

export default function LearningTutor({ courseId, card, concept, assessment, mobileOpen, onClose, onBusy, online, disabled }: Props) {
  const [text, setText] = useState("");
  const [status, setStatus] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState("");
  const [lastReply, setLastReply] = useState<QaResponse | null>(null);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const log = useRef<HTMLDivElement>(null);
  const messages = useQuery({ queryKey: ["messages", courseId], queryFn: () => api.messages(courseId) });

  const send = useMutation({
    mutationFn: (input: { question: string; card_id: number; help_level?: number }) => api.askLearning(courseId, input, setStatus),
    onSuccess: async (result) => {
      setLastReply(result);
      setText("");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["messages", courseId] }),
        queryClient.invalidateQueries({ queryKey: ["coverage", courseId] }),
        queryClient.invalidateQueries({ queryKey: ["stages", courseId] }),
      ]);
    },
    onSettled: () => {
      setStatus("");
      setPendingQuestion("");
      onBusy(false);
    },
  });

  const submit = (question: string, helpLevel?: number) => {
    if (!question.trim() || send.isPending || !online || disabled) return;
    setLastReply(null);
    setPendingQuestion(question.trim());
    setStatus("正在理解你的问题…");
    onBusy(true);
    send.mutate({ question: question.trim(), card_id: card.id, help_level: helpLevel });
  };

  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages.data, pendingQuestion, lastReply, mobileOpen]);

  const history = messages.data ?? [];
  const received = lastReply && history.some((message) => message.role === "assistant" && message.content === lastReply.answer && message.meta?.card_id === lastReply.card_id);
  const visible: MessageItem[] = [...history];
  if (lastReply && !received) {
    visible.push({ id: -2, role: "user", content: lastReply.question, meta: {}, created_at: "" });
    visible.push({ id: -1, role: "assistant", content: lastReply.answer, meta: { declined: lastReply.declined, citations: lastReply.citations, help_level: lastReply.help_level }, created_at: "" });
  }

  const suggestions = assessment
    ? [{ text: "给我一点提示", level: 1 }, { text: "请分步引导我", level: 2 }, { text: "请完整讲解这道题", level: 3 }]
    : [{ text: "这里的知识点是什么？" }, { text: "能换个简单例子吗？" }, { text: "我没懂这一步，请再解释一下" }];

  return (
    <aside className={`${mobileOpen ? "fixed inset-x-3 bottom-[calc(5rem+env(safe-area-inset-bottom))] top-[max(3.75rem,env(safe-area-inset-top))] z-40 flex shadow-2xl" : "hidden"} flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white xl:sticky xl:inset-auto xl:top-5 xl:z-auto xl:flex xl:h-[calc(100dvh-3rem)] xl:min-h-[420px] xl:shadow-sm`} aria-label="学习助教">
      <header className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-900 text-[10px] font-semibold text-white">AI</span>
            <h2 className="font-semibold text-slate-900">学习助教</h2>
          </div>
          <p className="mt-2 truncate text-xs text-slate-500" title={concept ?? "当前卡片"}>正在学习 · {concept ?? "当前卡片"}</p>
        </div>
        <button type="button" onClick={onClose} className="rounded-lg px-3 py-1 text-sm text-slate-500 hover:bg-slate-100 xl:hidden" aria-label="收起学习助教">收起</button>
      </header>

      <div ref={log} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-4" role="log" aria-label="助教对话">
        {messages.isLoading && <p className="text-xs text-slate-500">正在加载之前的对话…</p>}
        {messages.isError && <button onClick={() => messages.refetch()} className="text-xs text-red-600">对话加载失败，点击重试</button>}
        <div className="rounded-xl bg-slate-50 px-3 py-3 text-sm leading-6 text-slate-600">
          你好！你可以就当前讲解、公式、例题或不懂的地方直接提问。
          {assessment && <p className="mt-2 text-xs text-amber-700">测评中的提问会计为使用帮助。</p>}
        </div>
        {visible.map((message) => {
          const user = message.role === "user";
          const citations = Array.isArray(message.meta?.citations) ? message.meta.citations as QaResponse["citations"] : [];
          return <div key={message.id} className={`flex ${user ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[94%] rounded-2xl px-3 py-2.5 text-[13px] leading-6 ${user ? "rounded-tr-sm bg-slate-900 text-white" : message.meta?.declined ? "rounded-tl-sm bg-amber-50 text-amber-800" : "rounded-tl-sm bg-slate-50 text-slate-700"}`}>
              <p className="whitespace-pre-wrap break-words">{message.content}</p>
              {!user && Number(message.meta?.help_level ?? 0) > 0 && <p className="mt-1 text-[11px] text-amber-700">本题已记录助教帮助</p>}
              {!!citations.length && <div className="mt-2 flex flex-wrap gap-1">
                {citations.map((citation, index) => <button key={`${citation.evidence_id}-${index}`} onClick={() => navigate(`/courses/${courseId}/evidence/${citation.evidence_id}`)} className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] text-blue-700">[{index + 1}] {citation.page != null ? `第 ${citation.page} 页` : citation.t_start != null ? `${Math.round(citation.t_start / 1000)} 秒` : "查看依据"}</button>)}
              </div>}
              {!user && message.meta?.mode === "preset" && <p className="mt-1 text-[10px] text-slate-400">资料摘录 / 课程提示</p>}
            </div>
          </div>;
        })}
        {pendingQuestion && !lastReply && <div className="flex justify-end"><p className="max-w-[94%] rounded-2xl rounded-tr-sm bg-slate-900 px-3 py-2 text-[13px] leading-6 text-white">{pendingQuestion}</p></div>}
        {status && <p role="status" className="animate-pulse rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-500">{status}</p>}
        {send.isError && <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-xs text-red-700">{send.error instanceof Error ? send.error.message : "发送失败，请重试。"}</p>}
      </div>

      <div className="border-t border-slate-200 p-3">
        <div className="mb-2 flex flex-wrap gap-1.5">
          {suggestions.map((item) => <button key={item.text} type="button" onClick={() => submit(item.text, "level" in item ? item.level : undefined)} disabled={send.isPending || !online || disabled} className="rounded-full border border-slate-200 px-2.5 py-1 text-[11px] text-slate-600 hover:bg-slate-50 disabled:opacity-40">{item.text}</button>)}
        </div>
        <form onSubmit={(event) => { event.preventDefault(); submit(text); }} className="rounded-xl border border-slate-200 px-3 py-2 focus-within:border-slate-500">
          <textarea value={text} onChange={(event) => setText(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(text); } }} placeholder="哪里没懂？直接问我…" aria-label="输入学习问题" maxLength={300} rows={3} className="w-full resize-none bg-transparent text-sm leading-6 outline-none" />
          <div className="flex items-center justify-between">
            <span className="text-[10px] text-slate-400">{!online ? "离线中" : `${text.length}/300`}</span>
            <button type="submit" disabled={!text.trim() || send.isPending || !online || disabled} className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-medium text-white disabled:opacity-40">{send.isPending ? "回答中" : "发送"}</button>
          </div>
        </form>
      </div>
    </aside>
  );
}
