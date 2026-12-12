import { useContext, useLayoutEffect, useRef, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, Download, Maximize2, Minimize2, PanelsTopLeft, PenLine } from "lucide-react";
import { BoardChart, BoardGraph, readChart } from "./boardDiagrams";
import { BoardMarkdown, BoardMermaid, BoardSvg, safeMermaidSource, sanitizeBoardSvg } from "./boardMarkup";
import { asList, asText, conceptGraphKey, graphEdges, graphNodes, type BoardBlock, type BoardPage } from "./boardState";
import { useClassroomStore } from "../app/classroomStore";
import { emptyConceptDraft, type SubmitConceptMap } from "./conceptBuilder";
import { CodeSandboxBlock } from "../addons/CodeSandboxBlock";
import { PdfFigureBlock } from "./PdfFigureBlock";
import { BoardReadingContext, MarkdownDocBlock } from "./MarkdownDocBlock";
import "./blackboard.css";

type BlackboardStageProps = {
  pages: BoardPage[];
  activePageId: string;
  onPageChange: (pageId: string) => void;
  variant?: "chalk" | "paper";
  onSubmitConceptMap?: SubmitConceptMap;
  conceptSubmitBusy?: boolean;
  boardFocus?: boolean;
  boardExpanded?: boolean;
  onToggleBoardExpanded?: () => void;
  lecture?: {title: string; pointerLabel?: string};
  onToggleBoardFocus?: () => void;
  dock?: ReactNode;
};

function cellText(value: unknown): string {
  return typeof value === "number" || typeof value === "boolean" ? String(value) : asText(value);
}

function readTable(data: BoardBlock["data"]) {
  return {
    columns: asList(data.columns).map(cellText),
    rows: asList(data.rows).map(row => asList(row).map(cellText)),
  };
}

function mathSource(data: BoardBlock["data"]): string {
  const markdown = asText(data.markdown);
  if (markdown.trim()) return markdown;
  const latex = asText(data.latex).trim().replace(/^\$\$|\$\$$/g, "").trim();
  return latex ? `$$\n${latex}\n$$` : "";
}

function BlockBody({ block }: { block: BoardBlock }) {
  const readingActions = useContext(BoardReadingContext);
  const { data, element_id: id, kind, title } = block;
  switch (kind) {
    case "markdown_doc":
      return <MarkdownDocBlock elementId={id} title={title} subtitle={asText(data.subtitle)} markdown={asText(data.markdown)}
        collapsible={data.collapsible !== false} defaultExpanded={data.default_expanded !== false} {...readingActions} />;
    case "markdown_math":
      return <div className="blackboard__math" data-board-id={`${id}:math`}><BoardMarkdown source={mathSource(data)} /></div>;
    case "comparison_table": {
      const { columns, rows } = readTable(data);
      if (!columns.length) return <p className="blackboard__figure-error">这张比较表还没有列。</p>;
      return <div className="blackboard__wide blackboard__table-wrap">
        <table className="blackboard__table">
          <thead><tr>{columns.map((column, index) =>
            <th key={index} scope="col" data-board-id={`${id}:column:${index + 1}`}><BoardMarkdown inline source={column} /></th>
          )}</tr></thead>
          <tbody>{rows.map((row, rowIndex) => <tr key={rowIndex} data-board-id={`${id}:row:${rowIndex + 1}`}>
            {columns.map((_, columnIndex) =>
              <td key={columnIndex} data-board-id={`${id}:row:${rowIndex + 1}:col:${columnIndex + 1}`}><BoardMarkdown inline source={row[columnIndex] ?? ""} /></td>
            )}
          </tr>)}</tbody>
        </table>
      </div>;
    }
    case "mermaid_diagram":
      return <BoardMermaid source={asText(data.source)} alt={title || "流程图"} />;
    case "svg_figure":
      return <BoardSvg source={asText(data.svg)} alt={asText(data.alt) || title || "板书图解"} />;
    case "pdf_figure":
      return <PdfFigureBlock block={block} />;
    case "chart_spec":
      return <BoardChart block={block} />;
    case "code_sandbox":
      return <CodeSandboxBlock block={block}/>;
    case "code_block": {
      const language = asText(data.language);
      const lines = asText(data.code).split(/\r?\n/);
      return <div className="blackboard__code">
        {language && <div className="blackboard__code-language">{language}</div>}
        <pre><code>{lines.map((line, index) => <span key={index} data-board-id={`${id}:line:${index + 1}`} className="blackboard__code-row">
          <span aria-hidden="true" className="blackboard__code-line-no">{index + 1}</span>
          <span>{line || "\u00a0"}</span>
        </span>)}</code></pre>
      </div>;
    }
  }
}

function inlineText(text: string): string {
  return text.replace(/\s*\r?\n\s*/g, " ").replace(/[\\\x60*_\[\]<>]/g, match => `\\${match}`);
}

function mdTable(columns: string[], rows: string[][]): string {
  if (!columns.length) return "";
  const line = (cells: string[]) => `| ${columns.map((_, index) => (cells[index] ?? "").replace(/\|/g, "\\|").replace(/\r?\n/g, "；")).join(" | ")} |`;
  return [line(columns), line(columns.map(() => "---")), ...rows.map(line)].join("\n");
}

function fence(language: string, content: string): string {
  const longest = Math.max(2, ...(content.match(/`+/g) || []).map(run => run.length));
  const marker = "`".repeat(longest + 1);
  return `${marker}${language.replace(/[^\w+.-]/g, "")}\n${content}\n${marker}`;
}

function blockMarkdown(block: BoardBlock): string {
  const { data, kind } = block;
  switch (kind) {
    case "markdown_doc":
      return [inlineText(asText(data.subtitle)), asText(data.markdown)].filter(Boolean).join("\n\n");
    case "markdown_math":
      return mathSource(data);
    case "comparison_table": {
      const { columns, rows } = readTable(data);
      return mdTable(columns, rows);
    }
    case "mermaid_diagram": {
      const source = asText(data.source);
      return fence(safeMermaidSource(source) ? "mermaid" : "text", source);
    }
    case "svg_figure": {
      const alt = asText(data.alt);
      const svg = sanitizeBoardSvg(asText(data.svg), "board-export");
      if (!svg) return inlineText(alt);
      return [inlineText(alt), svg.labels.map(inlineText).join(" · "), fence("svg", svg.markup)].filter(Boolean).join("\n\n");
    }
    case "pdf_figure":
      return typeof data.page === "number" ? `来源：PDF 第 ${data.page} 页` : "";
    case "chart_spec": {
      const { type, labels, series, xLabel, yLabel } = readChart(data);
      if (type === "scatter") return mdTable(["序列", inlineText(xLabel || "X"), inlineText(yLabel || "Y")],
        series.flatMap(track => track.points.map(({x, y}) => [inlineText(track.name), String(x), String(y)])));
      const rows = labels.map((label, index) => [inlineText(label), ...series.map(track => String(track.values[index] ?? ""))]);
      const axis = yLabel ? `纵轴：${inlineText(yLabel)}` : "";
      return [axis, mdTable([inlineText(xLabel || "分类"), ...series.map(track => inlineText(track.name))], rows)].filter(Boolean).join("\n\n");
    }
    case "concept_graph": {
      const nodes = graphNodes(data.nodes);
      const labels = new Map(nodes.map(node => [node.id, inlineText(node.label)]));
      const connections = graphEdges(data.edges).filter(edge => labels.has(edge.from) && labels.has(edge.to))
        .map(edge => `- ${labels.get(edge.from)} → ${labels.get(edge.to)}${edge.label ? `（${inlineText(edge.label)}）` : ""}`);
      const descriptions = nodes.map(node => `- ${labels.get(node.id)}${node.note ? `：${inlineText(node.note)}` : ""}`);
      return [inlineText(asText(data.note)), descriptions.join("\n"), connections.join("\n")].filter(Boolean).join("\n\n");
    }
    case "code_sandbox":
      return [asText(data.instructions), fence("python", asText(data.starter_code))].join("\n\n");
    case "code_block":
      return fence(asText(data.language), asText(data.code));
  }
}

export function exportBoardMarkdown(pages: BoardPage[]): string {
  return ["# 课堂板书", ...pages.filter(page => page.blocks.length).map(page => [
    `## ${inlineText(page.title)}`,
    ...page.blocks.map(block => [
      block.title && `### ${inlineText(block.title)}`,
      blockMarkdown(block),
      inlineText(asText(block.data.caption)),
    ].filter(Boolean).join("\n\n")),
  ].join("\n\n"))].join("\n\n") + "\n";
}

function downloadBoard(pages: BoardPage[]) {
  const file = new Blob([exportBoardMarkdown(pages)], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = "课堂板书.md";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function BlackboardStage({ pages, activePageId, onPageChange, variant = "chalk", onSubmitConceptMap, conceptSubmitBusy,
  boardFocus, onToggleBoardFocus, boardExpanded, onToggleBoardExpanded, lecture, dock }: BlackboardStageProps) {
  const conceptDrafts = useClassroomStore(state => state.conceptDrafts);
  const editConceptDraft = useClassroomStore(state => state.editConceptDraft);
  const currentIndex = Math.max(0, pages.findIndex(page => page.id === activePageId));
  const activePage = pages[currentIndex];
  const scroller = useRef<HTMLDivElement>(null);
  const pageList = useRef<HTMLDivElement>(null);
  const selectedTab = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    scroller.current?.scrollTo({ top: 0, left: 0 });
    const list = pageList.current;
    const tab = selectedTab.current;
    if (!list || !tab) return;
    const available = list.getBoundingClientRect();
    const selected = tab.getBoundingClientRect();
    if (selected.right > available.right) list.scrollLeft += selected.right - available.right;
    if (selected.left < available.left) list.scrollLeft -= available.left - selected.left;
  }, [activePage?.id]);

  const download = <button type="button" className="blackboard__download" onClick={() => downloadBoard(pages)} disabled={!pages.some(page => page.blocks.length)} aria-label="导出笔记" title="导出全部板书为 Markdown">
          <Download size={15} strokeWidth={1.7} aria-hidden="true" /><span>导出笔记</span>
        </button>;
  return <section className="blackboard" data-variant={variant} data-board-stage data-board-page={activePage?.id} aria-label="课堂板书">
    {!lecture && <header className="blackboard__toolbar">
      <div className="blackboard__heading"><PenLine size={16} strokeWidth={1.7} aria-hidden="true" />
        <span>课堂板书</span>
      </div>
      <div className="blackboard__tools">
        {onToggleBoardFocus && <button type="button" className="blackboard__download blackboard__focus"
          aria-pressed={boardFocus} onClick={onToggleBoardFocus} aria-label="专注黑板"
          title={boardFocus ? "恢复老师立绘" : "展开完整黑板，只显示老师头像"}>
          {boardFocus ? <Minimize2 size={15} aria-hidden="true" /> : <Maximize2 size={15} aria-hidden="true" />}
          <span>{boardFocus ? "恢复立绘" : "专注黑板"}</span>
        </button>}
        {onToggleBoardExpanded && <button type="button" className="blackboard__download blackboard__focus"
          aria-pressed={boardExpanded} onClick={onToggleBoardExpanded} aria-label={boardExpanded ? "退出放大" : "放大板书"}
          title={boardExpanded ? "退出放大（Esc）" : "放大板书，隐藏页面导航和课堂大标题"}>
          {boardExpanded ? <Minimize2 size={15} aria-hidden="true" /> : <Maximize2 size={15} aria-hidden="true" />}
          <span>{boardExpanded ? "退出放大" : "放大板书"}</span>
        </button>}
        {download}
      </div>
    </header>}
    <nav className="blackboard__pagination" aria-label="板书分页">
      {lecture && pages.length === 1 ? <strong className="blackboard__topic" title={lecture.title}>
        {activePage.title === "第 1 页" ? lecture.title : activePage.title}
      </strong> : <div ref={pageList} className="blackboard__pages">
        {pages.map((page, index) => <button
          key={page.id}
          ref={currentIndex === index ? selectedTab : undefined}
          type="button"
          aria-current={currentIndex === index ? "page" : undefined}
          className="blackboard__page"
          onClick={() => onPageChange(page.id)}
          title={page.title}
        >
          <span className="blackboard__page-num" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
          <span className="blackboard__page-title">{page.title === `第 ${index + 1} 页` ? "板书" : page.title}</span>
        </button>)}
      </div>}
      {lecture?.pointerLabel && <span className="blackboard__cue" title={lecture.pointerLabel}>{lecture.pointerLabel}</span>}
      {(!lecture || pages.length > 1) && <div className="blackboard__arrows">
        <button type="button" aria-label="上一页" title="上一页" disabled={currentIndex <= 0} onClick={() => onPageChange(pages[currentIndex - 1].id)}><ChevronLeft size={16} aria-hidden="true" /></button>
        <span aria-label={`第 ${currentIndex + 1} 页，共 ${pages.length} 页`}>{currentIndex + 1} / {pages.length}</span>
        <button type="button" aria-label="下一页" title="下一页" disabled={currentIndex >= pages.length - 1} onClick={() => onPageChange(pages[currentIndex + 1].id)}><ChevronRight size={16} aria-hidden="true" /></button>
      </div>}
      {lecture && download}
    </nav>
    <div className="blackboard__frame">
      <div className="blackboard__surface" ref={scroller} data-board-viewport>
        {activePage?.blocks.length ? <div key={activePage.id} className="blackboard__content">
          {activePage.blocks.map(block => <article key={block.element_id} className={`blackboard__block blackboard__block--${block.kind}`} data-board-id={block.element_id} data-board-block>
            {block.kind === "concept_graph" ? <BoardGraph
              key={conceptGraphKey(block)} block={block} pageId={activePage.id}
              draft={conceptDrafts.get(conceptGraphKey(block)) ?? emptyConceptDraft}
              onDraft={update => editConceptDraft(conceptGraphKey(block), update)}
              onSubmit={onSubmitConceptMap} submitBusy={conceptSubmitBusy}
            /> : <>
              {block.title && block.kind !== "markdown_doc" && <h3>{block.title}</h3>}
              <BlockBody block={block} />
            </>}
            {asText(block.data.caption) && <div className="blackboard__caption"><BoardMarkdown inline source={asText(block.data.caption)} /></div>}
          </article>)}
        </div> : <div className="blackboard__empty">
          <PanelsTopLeft size={30} strokeWidth={1.15} aria-hidden="true" />
          <p>这页暂时没有板书</p>
          <span>讲到公式、图解和重点时，老师会写在这里。</span>
        </div>}
      </div>
      {dock && <div className="blackboard__ledge">{dock}</div>}
    </div>
  </section>;
}
