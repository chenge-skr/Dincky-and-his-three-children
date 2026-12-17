import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

export default function Evidence() {
  const { courseId, evidenceId } = useParams();
  const id = Number(courseId);
  const eid = Number(evidenceId);
  const navigate = useNavigate();
  const evidence = useQuery({
    queryKey: ["evidence", id, eid],
    queryFn: () => api.evidence(id, eid),
  });

  if (evidence.isLoading) return <p className="p-8 text-center text-sm text-slate-400">加载中…</p>;
  if (!evidence.data) return <p className="p-8 text-center text-sm text-red-500">证据不存在</p>;
  const ev = evidence.data;
  const pageW = ev.page_w ?? 595;
  const pageH = ev.page_h ?? 842;
  const locator = ev.locator ?? {};
  const isWeb = locator.kind === "web";
  const isVideo = locator.kind === "video_frame" || locator.kind === "video_cue";
  const isDocument = !isWeb && !isVideo && ev.page == null && Boolean(locator.kind);
  const documentKind: Record<string, string> = {
    docx: "Word 文档",
    doc: "Word 文档",
    markdown: "Markdown 文档",
    text: "文本资料",
    html: "HTML 文档",
    csv: "CSV 表格",
    xlsx: "Excel 表格",
  };
  const quote = String(locator.quote ?? "");
  const hasQuote = Boolean(quote) && ev.text.includes(quote);
  const [before, after] = hasQuote ? ev.text.split(quote, 2) : ["", ""];

  return (
    <div className="mx-auto min-h-full max-w-[430px] bg-slate-100 px-4 pt-8 pb-12">
      <button onClick={() => navigate(-1)} className="text-sm text-slate-500">
        ← 返回
      </button>
      <h1 className="mt-3 text-lg font-semibold text-slate-900">{isVideo ? "视频证据定位" : "讲义原文定位"}</h1>
      <p className="mt-1 text-xs text-slate-500">
        {isVideo ? `视频来源 · ${((ev.t_start ?? 0) / 1000).toFixed(1)} 秒` : isWeb
          ? "网页来源 · 引用定位到句子锚点"
          : ev.page != null
            ? `第 ${ev.page} 页 · 引用已经定位到页内那一块`
            : isDocument
              ? "文档来源 · 引用定位到章节/段落/表格"
              : "来源定位"}
      </p>

      {isVideo ? (
        <div className="mt-4 rounded-xl border border-slate-200 bg-white p-3">
          <p className="text-xs text-slate-600">{ev.resource_title}</p>
          {ev.image_url && <div className="relative mt-3"><img src={ev.image_url} alt="视频原始画面" className="block w-full" />
            {ev.bbox?.length === 4 && <div className="absolute border-2 border-blue-600 bg-blue-400/10" style={{ left: `${ev.bbox[0] * 100}%`, top: `${ev.bbox[1] * 100}%`, width: `${(ev.bbox[2] - ev.bbox[0]) * 100}%`, height: `${(ev.bbox[3] - ev.bbox[1]) * 100}%` }} />}</div>}
          {ev.resource_url && <video controls playsInline preload="metadata" src={`${ev.resource_url}#t=${(ev.t_start ?? 0) / 1000}`} className="mt-3 w-full rounded-lg" />}
        </div>
      ) : isWeb ? (
        <div className="mt-4 rounded-2xl border border-slate-200 bg-white p-4 shadow">
          <p className="text-[11px] text-slate-400">来源</p>
          <p className="mt-1 text-sm font-medium text-slate-800">
            {ev.resource_title || String(locator.title ?? "") || "网页来源"}
          </p>
          {ev.resource_url && (
            <a
              href={ev.resource_url}
              target="_blank"
              rel="noreferrer"
              className="mt-1 block break-all text-[11px] text-blue-600"
            >
              {ev.resource_url}
            </a>
          )}
        </div>
      ) : isDocument ? (
        <div className="mt-4 rounded-2xl border border-slate-200 bg-white p-4 shadow">
          <p className="text-[11px] text-slate-400">文档来源</p>
          <p className="mt-1 text-sm font-medium text-slate-800">
            {ev.resource_title || "文档资料"}
          </p>
          <p className="mt-1 text-[11px] leading-5 text-slate-500">
            {documentKind[locator.kind ?? ""] ?? "文档"}
            {locator.section != null ? ` · 第 ${locator.section} 节` : ""}
            {locator.paragraph != null ? ` · 段落 ${locator.paragraph}` : ""}
            {locator.table != null ? ` · 表格 ${locator.table}` : ""}
            {locator.sheet ? ` · 工作表「${locator.sheet}」` : ""}
            {locator.heading ? ` · ${locator.heading}` : ""}
          </p>
        </div>
      ) : ev.image_url ? (
        <div
          className="relative mt-4 w-full overflow-hidden rounded-xl bg-white shadow"
          style={{ aspectRatio: `${pageW} / ${pageH}` }}
        >
          <img src={ev.image_url} alt="讲义页" className="absolute inset-0 h-full w-full" />
          {ev.bbox && ev.bbox.length === 4 && (
            <div
              className="absolute rounded border-2 border-blue-600 bg-blue-400/20"
              style={{
                left: `${(ev.bbox[0] / pageW) * 100}%`,
                top: `${(ev.bbox[1] / pageH) * 100}%`,
                width: `${((ev.bbox[2] - ev.bbox[0]) / pageW) * 100}%`,
                height: `${((ev.bbox[3] - ev.bbox[1]) / pageH) * 100}%`,
              }}
            />
          )}
        </div>
      ) : (
        <p className="mt-4 rounded-xl bg-white p-4 text-xs text-slate-500">
          这份资料没有页面图像（上传的 PDF 目前只抽文本）。
        </p>
      )}

      <div className="mt-4 rounded-2xl border border-slate-200 bg-white p-4">
        <p className="text-[11px] text-slate-400">这段证据的原文</p>
        <p className="mt-1 text-[13px] leading-6 text-slate-700">
          {hasQuote ? (
            <>
              {before}
              <mark className="rounded bg-amber-200/70 px-0.5">{quote}</mark>
              {after}
            </>
          ) : (
            ev.text
          )}
        </p>
      </div>
    </div>
  );
}
