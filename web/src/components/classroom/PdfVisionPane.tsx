import { ChevronLeft, ChevronRight, Minus, Plus } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type PointerEvent } from "react";
import { request } from "../../app/connection";
import "../../whiteboard/pdf-vision.css";

type Bbox = [number, number, number, number];
type Point = [number, number];
type PdfMeta = { title: string; page_count: number; pages: { page: number; width: number; height: number }[] };
type PdfCrop = { snapshot_id: string; image_url: string; page: number; bbox: Bbox };

export type PdfRegionQuestion = {
  docId: string;
  page: number;
  bbox: Bbox;
  snapshotId: string;
  imageUrl: string;
  quoteLabel: string;
};
export type PdfReadingPosition = { page: number; zoom: number; top: number; left: number };

type PdfVisionPaneProps = {
  docId: string;
  apiBaseUrl?: string;
  initialPage?: number;
  citationKey?: string;
  position?: PdfReadingPosition;
  onReading?: (position: PdfReadingPosition, moved: boolean) => void;
  onAskRegion: (region: PdfRegionQuestion) => void | Promise<void>;
};

const limit = (value: number, min: number, max: number) => Math.max(min, Math.min(value, max));
const errorText = (error: unknown) => error instanceof Error ? error.message : "请稍后再试。";

function positionOnPage(event: PointerEvent<HTMLDivElement>): Point {
  const bounds = event.currentTarget.getBoundingClientRect();
  return [limit((event.clientX - bounds.left) / bounds.width, 0, 1),
    limit((event.clientY - bounds.top) / bounds.height, 0, 1)];
}

function boundsBetween(start: Point, end: Point): Bbox {
  return [Math.min(start[0], end[0]), Math.min(start[1], end[1]),
    Math.max(start[0], end[0]), Math.max(start[1], end[1])];
}

export function PdfVisionPane({ apiBaseUrl = "", ...props }: PdfVisionPaneProps) {
  const apiBase = apiBaseUrl.replace(/\/+$/, "");
  const pdfPath = apiBase + "/api/grounding/" + encodeURIComponent(props.docId) + "/pdf";
  return <PdfReader key={pdfPath} {...props} apiBase={apiBase} pdfPath={pdfPath} />;
}

function PdfReader({ docId, initialPage = 1, citationKey, position, onReading, onAskRegion, apiBase, pdfPath }: Omit<PdfVisionPaneProps, "apiBaseUrl"> & {
  apiBase: string; pdfPath: string;
}) {
  const hintId = useId();
  const pageErrorId = useId();
  const [meta, setMeta] = useState<PdfMeta>();
  const [metaError, setMetaError] = useState("");
  const [wantedPage, setPage] = useState(Math.max(1, position?.page ?? initialPage));
  const page = meta && wantedPage > meta.page_count ? 1 : wantedPage;
  const [jumpDraft, setJumpDraft] = useState<string>();
  const [jumpError, setJumpError] = useState("");
  const [zoom, setZoom] = useState(position?.zoom ?? 100);
  const initialPosition = useRef(position);
  const previousCitation = useRef(citationKey);
  const [imageResult, setImageResult] = useState<{ page: number; ok: boolean }>();
  const [region, setRegion] = useState<{ bbox: Bbox; selected: boolean }>();
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState("");
  const drag = useRef<{ start: Point; pointerId: number }>(null);
  const readerRef = useRef<HTMLDivElement>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLDivElement>(null);
  const actionsRef = useRef<HTMLDivElement>(null);
  const askRef = useRef<HTMLButtonElement>(null);
  const cropRequest = useRef<AbortController>(null);
  const selectedBbox = region?.selected ? region.bbox : undefined;
  const pageImage = imageResult?.page === page ? imageResult : undefined;

  useLayoutEffect(() => {
    if (meta && initialPosition.current) {
      scrollerRef.current?.scrollTo(initialPosition.current);
      initialPosition.current = undefined;
    }
  }, [meta]);

  useLayoutEffect(() => {
    const previous = previousCitation.current;
    previousCitation.current = citationKey;
    if (citationKey && previous !== citationKey) {
      initialPosition.current = undefined;
      changePage(initialPage, false);
    }
  }, [citationKey, initialPage]);

  useEffect(() => {
    const abort = new AbortController();
    void request<PdfMeta>(pdfPath + "/meta", { signal: abort.signal }).then(setMeta)
      .catch(error => { if (!abort.signal.aborted) setMetaError(errorText(error)); });
    return () => {
      abort.abort();
      cropRequest.current?.abort();
    };
  }, [pdfPath]);

  useLayoutEffect(() => {
    if (!selectedBbox) return;
    const view = scrollerRef.current!;
    const reader = readerRef.current!;
    const paper = pageRef.current!;
    const actions = actionsRef.current!;
    if (getComputedStyle(actions).position === "static") {
      askRef.current?.focus({ preventScroll: true });
      return;
    }
    const [x0, y0, x1, y1] = selectedBbox;
    function placeActions() {
      const viewport = view.getBoundingClientRect();
      const pageBounds = paper.getBoundingClientRect();
      const left = pageBounds.left - viewport.left + x0 * pageBounds.width;
      const right = pageBounds.left - viewport.left + x1 * pageBounds.width;
      const top = pageBounds.top - viewport.top + y0 * pageBounds.height;
      const bottom = pageBounds.top - viewport.top + y1 * pageBounds.height;
      const visible = right > 0 && left < view.clientWidth && bottom > 0 && top < view.clientHeight;
      const gap = 8;
      const maxTop = view.clientHeight - actions.offsetHeight - gap;
      actions.style.visibility = visible ? "visible" : "hidden";
      actions.style.left = limit(left, gap, view.clientWidth - actions.offsetWidth - gap) + "px";
      actions.style.top = limit(bottom + gap <= maxTop ? bottom + gap : top - actions.offsetHeight - gap,
        gap, maxTop) + "px";
    }
    placeActions();
    askRef.current?.focus({ preventScroll: true });
    const resize = new ResizeObserver(placeActions);
    resize.observe(reader);
    resize.observe(paper);
    resize.observe(actions);
    view.addEventListener("scroll", placeActions, { passive: true });
    return () => {
      resize.disconnect();
      view.removeEventListener("scroll", placeActions);
    };
  }, [selectedBbox]);

  function clearRegion() {
    drag.current = null;
    setRegion(undefined);
    setAskError("");
  }

  function changePage(nextPage: number, moved = true) {
    setJumpDraft(undefined);
    setJumpError("");
    if (nextPage === page) {
      if (!moved) {
        scrollerRef.current?.scrollTo({ top: 0, left: 0 });
        onReading?.({ page, zoom, top: 0, left: 0 }, false);
      }
      return;
    }
    clearRegion();
    setImageResult(undefined);
    setPage(nextPage);
    scrollerRef.current?.scrollTo({ top: 0, left: 0 });
    onReading?.({ page: nextPage, zoom, top: 0, left: 0 }, moved);
  }

  function changeZoom(nextZoom: number) {
    setZoom(nextZoom);
    rememberPosition(true, nextZoom);
  }

  function rememberPosition(moved: boolean, ratio = zoom) {
    const viewport = scrollerRef.current;
    if (viewport) onReading?.({ page, zoom: ratio, top: viewport.scrollTop, left: viewport.scrollLeft }, moved);
  }

  function jumpToPage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!meta) return;
    const wanted = Number(jumpDraft ?? page);
    if (!Number.isInteger(wanted) || wanted < 1 || wanted > meta.page_count) {
      setJumpError("请输入 1–" + meta.page_count + " 之间的页码。");
      return;
    }
    changePage(wanted);
  }

  function startRegion(event: PointerEvent<HTMLDivElement>) {
    if (!pageImage?.ok || asking || event.button !== 0 || !event.isPrimary || event.pointerType === "touch") return;
    event.preventDefault();
    clearRegion();
    drag.current = { start: positionOnPage(event), pointerId: event.pointerId };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function moveRegion(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.pointerId !== event.pointerId) return;
    setRegion({ bbox: boundsBetween(drag.current.start, positionOnPage(event)), selected: false });
  }

  function finishRegion(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.pointerId !== event.pointerId) return;
    const bbox = boundsBetween(drag.current.start, positionOnPage(event));
    const bounds = event.currentTarget.getBoundingClientRect();
    drag.current = null;
    const selected = (bbox[2] - bbox[0]) * bounds.width >= 6 && (bbox[3] - bbox[1]) * bounds.height >= 6;
    setRegion(selected ? { bbox, selected } : undefined);
  }

  function cancelRegion() {
    clearRegion();
    scrollerRef.current?.focus({ preventScroll: true });
  }

  async function askRegion() {
    if (!selectedBbox || !meta || cropRequest.current) return;
    const abort = new AbortController();
    cropRequest.current = abort;
    setAsking(true);
    setAskError("");
    try {
      const crop = await request<PdfCrop>(pdfPath + "/crop", {
        method: "POST", body: JSON.stringify({ page, bbox: selectedBbox }), signal: abort.signal,
      });
      if (abort.signal.aborted) return;
      await onAskRegion({
        docId, page: crop.page, bbox: crop.bbox, snapshotId: crop.snapshot_id, imageUrl: apiBase + crop.image_url,
        quoteLabel: meta.title + " · 第 " + crop.page + " 页 · 框选区域",
      });
      if (!abort.signal.aborted) clearRegion();
    } catch (error) {
      if (!abort.signal.aborted) setAskError(errorText(error));
    } finally {
      cropRequest.current = null;
      if (!abort.signal.aborted) setAsking(false);
    }
  }

  const paper = meta?.pages.find(entry => entry.page === page);
  const bbox = region?.bbox;
  return <section className="pdf-vision" aria-label="PDF 原文"
    onKeyDown={event => {
      if (event.key === "Escape" && region && !asking) {
        event.stopPropagation();
        cancelRegion();
      }
    }}>
    {metaError ? <p className="pdf-vision__error" role="alert">无法打开 PDF：{metaError}</p> :
      !meta ? <p className="pdf-vision__notice" role="status">正在读取 PDF…</p> : <>
        <div className="pdf-vision__controls">
          <header className="pdf-vision__header">
            <h3>{meta.title}</h3>
            <p id={hintId}>拖动框选页面区域；追问使用同页文字，截图供你对照。</p>
          </header>
          <div className="pdf-vision__toolbar" aria-label="PDF 阅读工具" role="group">
            <form className="pdf-vision__tools" onSubmit={jumpToPage} aria-label="PDF 分页">
              <button type="button" aria-label="上一页" title="上一页" disabled={page <= 1 || asking}
                onClick={() => changePage(page - 1)}><ChevronLeft aria-hidden="true" /></button>
              <input aria-label={"跳转到页码（共 " + meta.page_count + " 页），按回车确认"} inputMode="numeric" value={jumpDraft ?? page} disabled={asking}
                aria-invalid={Boolean(jumpError)} aria-describedby={jumpError ? pageErrorId : undefined}
                onChange={event => { setJumpDraft(event.target.value); setJumpError(""); }} />
              <span aria-hidden="true">/ {meta.page_count}</span>
              <button type="button" aria-label="下一页" title="下一页" disabled={page >= meta.page_count || asking}
                onClick={() => changePage(page + 1)}><ChevronRight aria-hidden="true" /></button>
            </form>
            <div className="pdf-vision__tools" aria-label="PDF 缩放" role="group">
              <button type="button" aria-label="缩小页面" title="缩小页面" disabled={zoom <= 75}
                onClick={() => changeZoom(zoom - 25)}><Minus aria-hidden="true" /></button>
              <output title={zoom === 100 ? "适合栏宽" : undefined} aria-label="显示比例">{zoom}%</output>
              <button type="button" aria-label="放大页面" title="放大页面" disabled={zoom >= 200}
                onClick={() => changeZoom(zoom + 25)}><Plus aria-hidden="true" /></button>
            </div>
          </div>
        </div>
        {jumpError && <p className="pdf-vision__error" id={pageErrorId} role="alert">{jumpError}</p>}
        {askError && <p className="pdf-vision__error" role="alert">无法发起圈问：{askError}</p>}
        {pageImage?.ok === false && <p className="pdf-vision__error" role="alert">无法显示第 {page} 页的图片。</p>}
        {!pageImage && <p className="pdf-vision__notice" role="status">正在渲染第 {page} 页…</p>}
        <div className="pdf-vision__reader" ref={readerRef}>
          <div className="pdf-vision__scroller" ref={scrollerRef} tabIndex={0} role="region" aria-label="PDF 页面视图"
            onScroll={() => rememberPosition(false)}
            aria-describedby={hintId} aria-busy={!pageImage}>
            <div key={page} className="pdf-vision__page" ref={pageRef} data-ready={pageImage?.ok === true}
              hidden={pageImage?.ok === false} style={{ width: zoom + "%", aspectRatio: paper && paper.width + " / " + paper.height }}
              onPointerDown={startRegion} onPointerMove={moveRegion} onPointerUp={finishRegion}
              onLostPointerCapture={event => { if (drag.current?.pointerId === event.pointerId) clearRegion(); }}>
              <img src={pdfPath + "/pages/" + page} alt={meta.title + " · 第 " + page + " 页"} draggable={false}
                onLoad={() => setImageResult({ page, ok: true })} onError={() => setImageResult({ page, ok: false })} />
              {bbox && <div className="pdf-vision__selection" aria-hidden="true" style={{
                left: bbox[0] * 100 + "%", top: bbox[1] * 100 + "%",
                width: (bbox[2] - bbox[0]) * 100 + "%", height: (bbox[3] - bbox[1]) * 100 + "%",
              }} />}
            </div>
          </div>
          {selectedBbox && <div className="pdf-vision__region-actions" ref={actionsRef} role="group" aria-label="框选区域"
            aria-busy={asking}>
            <button type="button" ref={askRef} disabled={asking} onClick={() => void askRegion()}>
              {asking ? "正在处理…" : "框选问小Z"}
            </button>
            <button type="button" disabled={asking} onClick={cancelRegion}>取消</button>
          </div>}
        </div>
      </>}
  </section>;
}
