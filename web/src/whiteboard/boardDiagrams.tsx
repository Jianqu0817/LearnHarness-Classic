import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link2 } from "lucide-react";
import { addConceptLink, keepConceptNodes, removeConceptLink, serializeConceptMap, type ConceptDraft, type SubmitConceptMap } from "./conceptBuilder";
import { asList, asRecord, asText, graphEdges, graphNodes, type BoardBlock, type GraphEdge, type GraphNode } from "./boardState";
import { BoardFigureZoom } from "./BoardFigureZoom";

const ink = ["var(--board-accent)", "var(--board-series-2)", "var(--board-series-3)", "var(--board-series-4)", "var(--board-series-5)"];

export function readChart(data: BoardBlock["data"]) {
  return {
    type: asText(data.type),
    labels: asList(data.labels).map(label => String(label ?? "")),
    series: asList(data.series).map((value, index) => {
      const row = asRecord(value);
      return {
        id: asText(row.id),
        name: asText(row.name) || `序列 ${index + 1}`,
        values: asList(row.values).map(value => typeof value === "number" && Number.isFinite(value) ? value : null),
        points: asList(row.points).flatMap(point => {
          const {x, y} = asRecord(point);
          return typeof x === "number" && Number.isFinite(x) && typeof y === "number" && Number.isFinite(y) ? [{x, y}] : [];
        }),
      };
    }),
    xLabel: asText(data.x_label),
    yLabel: asText(data.y_label),
  };
}

function chartScale(values: number[], includeZero = true) {
  const domain = includeZero ? [0, ...values] : values;
  const low = Math.min(...domain);
  const high = Math.max(...domain);
  const stepBase = (high - low || Math.abs(low) * 0.1 || 1) / 4;
  const magnitude = 10 ** Math.floor(Math.log10(stepBase));
  const fraction = stepBase / magnitude;
  const step = (fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 2.5 ? 2.5 : fraction <= 5 ? 5 : 10) * magnitude;
  const lowerTick = Math.floor(low / step);
  const upperTick = Math.max(lowerTick + 1, Math.ceil(high / step));
  const ticks = Array.from({ length: upperTick - lowerTick + 1 }, (_, index) => (lowerTick + index) * step);
  return { ticks, min: lowerTick * step, max: upperTick * step };
}

const numberFormat = new Intl.NumberFormat("zh-CN", { maximumSignificantDigits: 4 });
function shorten(label: string, length: number) {
  const chars = Array.from(label);
  return chars.length > length ? `${chars.slice(0, length - 1).join("")}…` : label;
}

export function BoardChart({ block }: { block: BoardBlock }) {
  const { type, labels, series, xLabel, yLabel } = readChart(block.data);
  const scatter = type === "scatter";
  const points = scatter ? series.flatMap(track => track.points) : [];
  const values = scatter ? points.map(point => point.y) :
    series.flatMap(track => track.values.slice(0, labels.length).filter(value => value !== null));
  if (!values.length || !["bar", "line", "scatter"].includes(type)) {
    return <p className="blackboard__figure-error">这张图表没有可绘制的数据。</p>;
  }
  const xAxis = scatter ? chartScale(points.map(point => point.x), false) : null;
  const { ticks, min, max } = chartScale(values, !scatter);
  const width = Math.max(650, labels.length * 66 + 84);
  const left = 70;
  const right = width - 26;
  const top = yLabel ? 42 : 19;
  const bottom = 251;
  const spacing = (right - left) / Math.max(1, labels.length);
  const barWidth = Math.min(27, spacing * 0.72 / series.length);
  const scaleX = (value: number) => xAxis
    ? left + (value - xAxis.min) * (right - left) / (xAxis.max - xAxis.min)
    : left + (value + 0.5) * spacing;
  const scaleY = (value: number) => bottom - (value - min) * (bottom - top) / (max - min);
  const zero = scaleY(0);
  const description = block.title || "数据图表";
  const chart = (preview = false) => <svg className="blackboard__chart-svg" width={width}
    viewBox={`0 0 ${width} ${xLabel ? 313 : 282}`} role="img" aria-label={description}>
        {yLabel && <text x={left} y="17" className="blackboard__axis-title">{yLabel}</text>}
        {ticks.map(tick => <g key={tick}>
          <line x1={left} x2={right} y1={scaleY(tick)} y2={scaleY(tick)} className={tick === 0 ? "blackboard__axis" : "blackboard__gridline"} />
          <text x={left - 11} y={scaleY(tick) + 4} textAnchor="end" className="blackboard__axis-text">{numberFormat.format(tick)}</text>
        </g>)}
        {xAxis ? xAxis.ticks.map(tick => <g key={tick}>
          <line x1={scaleX(tick)} x2={scaleX(tick)} y1={top} y2={bottom} className="blackboard__gridline" />
          <text x={scaleX(tick)} y={bottom + 21} textAnchor="middle" className="blackboard__axis-text">{numberFormat.format(tick)}</text>
        </g>) : labels.map((label, index) => <text key={index} x={scaleX(index)} y={bottom + 21} textAnchor="middle" className="blackboard__axis-text">
          <title>{label}</title>{shorten(label, Math.max(5, Math.floor(spacing / 11)))}
        </text>)}
        {xLabel && <text x={(left + right) / 2} y={bottom + 52} textAnchor="middle" className="blackboard__axis-title">{xLabel}</text>}
        {series.map((track, seriesIndex) => {
          const color = ink[seriesIndex % ink.length];
          const seriesId = track.id || `${block.element_id}:series:${seriesIndex + 1}`;
          if (scatter) return <g key={seriesIndex} data-board-id={preview ? undefined : seriesId}>
            {track.points.map(({x, y}, index) =>
              <circle key={index} data-board-id={preview ? undefined : `${block.element_id}:point:${seriesIndex + 1}:${index + 1}`}
                cx={scaleX(x)} cy={scaleY(y)} r="4.5" fill={color}><title>{track.name} · ({x}, {y})</title></circle>)}
          </g>;
          const plotted = track.values.slice(0, labels.length);
          const path = plotted.map((value, index) => value === null ? "" : `${index === 0 || plotted[index - 1] === null ? "M" : "L"} ${scaleX(index)} ${scaleY(value)}`).join(" ");
          return <g key={seriesIndex} data-board-id={preview ? undefined : seriesId}>
            {type === "line" && <path d={path} fill="none" stroke={color} strokeWidth="2.4" />}
            {plotted.map((value, index) => {
              if (value === null) return null;
              const x = scaleX(index);
              const y = scaleY(value);
              const pointId = preview ? undefined : `${block.element_id}:point:${seriesIndex + 1}:${index + 1}`;
              const label = `${track.name} · ${labels[index]}：${value}`;
              return type === "line"
                ? <circle key={index} data-board-id={pointId} cx={x} cy={y} r="4.5" fill={color}><title>{label}</title></circle>
                : <rect key={index} data-board-id={pointId} x={x + (seriesIndex - series.length / 2) * barWidth + 1} y={Math.min(y, zero)} width={Math.max(1, barWidth - 2)} height={Math.max(1, Math.abs(y - zero))} rx="2" fill={color}><title>{label}</title></rect>;
            })}
          </g>;
        })}
      </svg>;
  return <figure className="blackboard__chart">
    <BoardFigureZoom label={description} renderPreview={() => chart(true)}>
      <div className="blackboard__wide">{chart()}</div>
    </BoardFigureZoom>
    <figcaption className="blackboard__legend">
      {series.map((track, index) => <span key={index}><i style={{ background: ink[index % ink.length] }} />{track.name}</span>)}
    </figcaption>
  </figure>;
}

type GraphPosition = { x: number; y: number };
function graphLayout(nodes: GraphNode[], edges: GraphEdge[]) {
  const visited = new Set<string>();
  const rows: GraphNode[][] = [];
  while (visited.size < nodes.length) {
    const ready = nodes.filter(node => !visited.has(node.id)
      && !edges.some(edge => edge.to === node.id && edge.from !== node.id && !visited.has(edge.from)));
    const layer = ready.length ? ready : nodes.filter(node => !visited.has(node.id));
    rows.push(layer);
    layer.forEach(node => visited.add(node.id));
  }
  const longest = Math.max(1, ...rows.map(layer => layer.length));
  const horizontal = rows.length <= 3 && rows.length > 1 && longest <= 3;
  const columns = horizontal ? rows.length : Math.min(longest, 4);
  const width = Math.max(660, columns * 219 + 28);
  const nodeWidth = Math.min(192, (width - 90) / columns - 16);
  const nodeHeight = 83;
  const positions = new Map<string, GraphPosition>();
  let height = 0;
  if (horizontal) {
    height = longest * 128 + 35;
    rows.forEach((layer, column) => layer.forEach((node, index) => positions.set(node.id, {
      x: 50 + nodeWidth / 2 + column * ((width - 100 - nodeWidth) / (columns - 1)),
      y: height / 2 + (index - (layer.length - 1) / 2) * 128,
    })));
  } else {
    let rowIndex = 0;
    for (const layer of rows) {
      for (let start = 0; start < layer.length; start += columns) {
        const group = layer.slice(start, start + columns);
        group.forEach((node, index) => positions.set(node.id, {
          x: width / 2 + (index - (group.length - 1) / 2) * (nodeWidth + 42),
          y: 64 + rowIndex * 143,
        }));
        rowIndex += 1;
      }
    }
    height = 126 + (rowIndex - 1) * 143;
  }
  return { positions, horizontal, nodeWidth, nodeHeight, width, height };
}

function wrap(label: string, lineWidth: number): string[] {
  const lines: string[] = [];
  let line = "";
  let width = 0;
  for (const char of label) {
    const charWidth = char.charCodeAt(0) > 255 ? 1 : 0.59;
    if (width + charWidth > lineWidth || char === "\n") {
      lines.push(line.trim());
      line = "";
      width = 0;
    }
    if (char !== "\n" && (char !== " " || width)) {
      line += char;
      width += charWidth;
    }
  }
  if (line) lines.push(line.trim());
  return lines;
}

function graphLink(start: GraphPosition, end: GraphPosition, layout: ReturnType<typeof graphLayout>, learner = false) {
  const { nodeWidth, nodeHeight, horizontal } = layout;
  if (start === end) {
    const { x, y } = start;
    const top = y - nodeHeight / 2;
    return { d: `M ${x - 17} ${top} C ${x - 58} ${top - 30}, ${x + 60} ${top - 30}, ${x + 19} ${top - 3}`, x, y: top - 20 };
  }
  if (horizontal && start.x !== end.x || start.y === end.y) {
    const direction = Math.sign(end.x - start.x);
    const origin = start.x + direction * nodeWidth / 2;
    const target = end.x - direction * (nodeWidth / 2 + 4);
    const mid = (origin + target) / 2;
    const lane = learner ? direction * 25 : 0;
    return { d: `M ${origin} ${start.y + lane} C ${mid} ${start.y + lane}, ${mid} ${end.y + lane}, ${target} ${end.y + lane}`, x: mid, y: (start.y + end.y) / 2 + lane - 8 };
  }
  const direction = Math.sign(end.y - start.y);
  const origin = start.y + direction * nodeHeight / 2;
  const target = end.y - direction * (nodeHeight / 2 + 4);
  const mid = (origin + target) / 2;
  const lane = learner ? direction * 40 : 0;
  return { d: `M ${start.x + lane} ${origin} C ${start.x + lane} ${mid}, ${end.x + lane} ${mid}, ${end.x + lane} ${target}`, x: (start.x + end.x) / 2 + lane, y: mid - 6 };
}

const relationOptions = ["导致", "制约", "包含", "反例于"];

type BoardGraphProps = {
  block: BoardBlock;
  pageId: string;
  draft: ConceptDraft;
  onDraft: (update: (draft: ConceptDraft) => ConceptDraft) => void;
  onSubmit?: SubmitConceptMap;
  submitBusy?: boolean;
};

function activateGraphItem(event: KeyboardEvent<SVGGElement>, action: () => void) {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    action();
  }
}

export function BoardGraph({ block, pageId, draft, onDraft, onSubmit, submitBusy }: BoardGraphProps) {
  const { edits, editing, selection, preset, custom } = draft;
  const graphId = `board-graph-${useId().replace(/[^\w-]/g, "")}`;
  const teacherArrow = `${graphId}-teacher`;
  const learnerArrow = `${graphId}-learner`;
  const nodes = graphNodes(block.data.nodes);
  const byId = new Map(nodes.map(node => [node.id, node]));
  const edges = graphEdges(block.data.edges).filter(edge => byId.has(edge.from) && byId.has(edge.to));
  const learnerEdges = keepConceptNodes(edits, nodes).edges;
  const layout = graphLayout(nodes, edges);
  const { positions, width, height, nodeWidth, nodeHeight } = layout;
  const [bubble, setBubble] = useState({ left: 0, top: 0, reserve: 0 });
  const canvas = useRef<HTMLDivElement>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const target = useRef<SVGGElement>(null);
  const relationForm = useRef<HTMLFormElement>(null);
  const from = selection && byId.get(selection.from);
  const to = from && selection?.to ? byId.get(selection.to) : undefined;
  const canEdit = nodes.length > 1;
  const relation = custom.trim() || preset;
  const duplicate = from && to && learnerEdges.some(edge => edge.from === from.id && edge.to === to.id);

  function placeRelation() {
    if (!canvas.current || !viewport.current || !target.current || !relationForm.current) return;
    const frame = canvas.current.getBoundingClientRect();
    const node = target.current.getBoundingClientRect();
    const form = relationForm.current.getBoundingClientRect();
    const gap = 8;
    const limit = Math.max(0, frame.width - form.width);
    const right = node.right + gap - frame.left;
    const left = node.left - gap - form.width - frame.left;
    const beside = (right > 0 && right <= limit) || (left >= 0 && left < limit);
    const nextLeft = beside ? (right > 0 && right <= limit ? right : left)
      : Math.max(0, Math.min(limit, (node.left + node.right) / 2 - frame.left - form.width / 2));
    const nextTop = Math.max(0, beside ? (node.top + node.bottom) / 2 - frame.top - form.height / 2 : node.bottom - frame.top + gap);
    const next = {
      left: Math.round(nextLeft), top: Math.round(nextTop),
      reserve: Math.max(0, Math.ceil(nextTop + form.height - viewport.current.offsetHeight)),
    };
    setBubble(previous => previous.left === next.left && previous.top === next.top && previous.reserve === next.reserve ? previous : next);
  }

  useLayoutEffect(() => {
    if (!to || !from || !viewport.current || !relationForm.current) return;
    placeRelation();
    const observer = new ResizeObserver(placeRelation);
    observer.observe(viewport.current);
    observer.observe(relationForm.current);
    return () => observer.disconnect();
  }, [block, from?.id, to?.id, duplicate]);

  useLayoutEffect(() => {
    if (!to) return;
    relationForm.current?.querySelector<HTMLButtonElement>(".blackboard__graph-options button")?.focus({ preventScroll: true });
    const frame = requestAnimationFrame(() => relationForm.current?.scrollIntoView({ block: "nearest", inline: "nearest" }));
    return () => cancelAnimationFrame(frame);
  }, [to?.id]);

  function clearSelection(returnFocus = false) {
    if (returnFocus) target.current?.focus({ preventScroll: true });
    onDraft(current => ({ ...current, selection: null, preset: "", custom: "" }));
  }

  function chooseNode(node: GraphNode) {
    if (!editing) return;
    const selection = !from || to ? { from: node.id }
      : from.id === node.id ? null
      : { from: from.id, to: node.id };
    onDraft(current => ({ ...current, selection, preset: "", custom: "" }));
  }

  const hasActions = !!edits.changes.length;
  return <figure>
    <div className="blackboard__graph-header">
      {block.title && <h3>{block.title}</h3>}
      {canEdit && <button type="button" className="blackboard__graph-toggle" aria-pressed={editing}
        onClick={() => onDraft(current => ({
          ...current, editing: !current.editing, selection: null, preset: "", custom: "",
        }))}>
        <Link2 size={14} aria-hidden="true" />{editing ? "完成连线" : "动手连线"}
      </button>}
    </div>
    {editing && canEdit && <p className="blackboard__graph-guide" role="status">
      {!from ? "先选起点，再选终点。" : !to ? `从「${from.label}」连到哪个概念？` : `为「${from.label} → ${to.label}」选择关系。`}
    </p>}
    {!nodes.length ? <p className="blackboard__figure-pending">概念图还没有节点。</p> :
      <div className="blackboard__graph-canvas" ref={canvas} style={to ? { paddingBottom: bubble.reserve } : undefined}>
        <div className="blackboard__wide" ref={viewport} onScroll={to ? placeRelation : undefined}>
          <svg className="blackboard__graph-svg" width={width} viewBox={`0 0 ${width} ${height}`}
            role={editing || learnerEdges.length ? "group" : "img"} aria-label={block.title || "概念图"}>
            <defs>
              <marker id={teacherArrow} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M 1 1 L 7 4 L 1 7" fill="none" stroke="var(--board-diagram-line)" />
              </marker>
              <marker id={learnerArrow} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M 1 1 L 7 4 L 1 7" fill="none" stroke="var(--board-accent)" />
              </marker>
            </defs>
            {edges.map(edge => {
              const link = graphLink(positions.get(edge.from)!, positions.get(edge.to)!, layout);
              return <g key={edge.id} data-board-id={edge.id}>
                <title>{edge.label || `${edge.from} → ${edge.to}`}</title>
                <path d={link.d} fill="none" stroke="var(--board-diagram-line)" strokeWidth="1.5" markerEnd={`url(#${teacherArrow})`} />
                {edge.label && <text x={link.x} y={link.y} textAnchor="middle" className="blackboard__graph-edge-label">{shorten(edge.label, 14)}</text>}
              </g>;
            })}
            {nodes.map(node => {
              const { x, y } = positions.get(node.id)!;
              const lines = wrap(node.label, (nodeWidth - 17) / 15);
              const note = node.note ? wrap(node.note, (nodeWidth - 19) / 12)[0] : "";
              const firstLineY = y - (lines.length > 1 ? 7 : -5) - (note ? 6 : 0);
              const selected = editing && (node.id === from?.id ? "from" : node.id === to?.id ? "to" : undefined);
              return <g key={node.id} data-board-id={node.id} data-selection={selected || undefined}
                className={node.highlighted ? "blackboard__graph-node is-highlighted" : "blackboard__graph-node"}
                ref={selected === "to" ? target : undefined}
                role={editing && canEdit ? "button" : undefined} tabIndex={editing && canEdit ? 0 : undefined}
                aria-pressed={editing && canEdit ? !!selected : undefined}
                aria-label={editing && canEdit ? node.label : undefined}
                onClick={editing && canEdit ? () => chooseNode(node) : undefined}
                onKeyDown={editing && canEdit ? event => activateGraphItem(event, () => chooseNode(node)) : undefined}>
                <title>{node.label}{node.note ? ` · ${node.note}` : ""}</title>
                <rect x={x - nodeWidth / 2} y={y - nodeHeight / 2} width={nodeWidth} height={nodeHeight} rx="9" />
                <text x={x} y={firstLineY} textAnchor="middle" className="blackboard__graph-node-label">
                  {lines.slice(0, 2).map((line, index) => <tspan key={index} x={x} dy={index ? 19 : 0}>{line}{index === 1 && lines.length > 2 ? "…" : ""}</tspan>)}
                </text>
                {note && <text x={x} y={y + (lines.length > 1 ? 29 : 22)} textAnchor="middle" className="blackboard__graph-note">{note}</text>}
                {selected && <text x={x - nodeWidth / 2 + 8} y={y - nodeHeight / 2 + 16} className="blackboard__graph-selection">{selected === "from" ? "A" : "B"}</text>}
              </g>;
            })}
            {learnerEdges.map(edge => {
              const link = graphLink(positions.get(edge.from)!, positions.get(edge.to)!, layout, true);
              const label = `删除我的连线：${byId.get(edge.from)?.label} → ${byId.get(edge.to)?.label}（${edge.label}）`;
              const remove = () => onDraft(current => ({ ...current, edits: removeConceptLink(current.edits, edge.id) }));
              return <g key={edge.id} className="blackboard__graph-learner-edge" role="button" tabIndex={0} aria-label={label}
                onClick={remove} onKeyDown={event => activateGraphItem(event, remove)}>
                <title>{label}</title>
                <path d={link.d} className="blackboard__graph-edge-hit" />
                <path d={link.d} className="blackboard__graph-edge-dash" markerEnd={`url(#${learnerArrow})`} />
                <text x={link.x} y={link.y} textAnchor="middle" className="blackboard__graph-edge-label">{shorten(edge.label, 12)}</text>
              </g>;
            })}
          </svg>
        </div>
        {from && to && <form ref={relationForm} className="blackboard__graph-relation" style={{ left: bubble.left, top: bubble.top }}
          aria-label="选择概念关系"
          onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); clearSelection(true); } }}
          onSubmit={event => {
            event.preventDefault();
            if (!relation || duplicate) return;
            target.current?.focus({ preventScroll: true });
            onDraft(current => ({
              ...current, edits: addConceptLink(current.edits, from, to, relation), selection: null, preset: "", custom: "",
            }));
          }}>
          <button type="button" className="blackboard__graph-dismiss" onClick={() => clearSelection(true)} aria-label="取消连线">×</button>
          <strong>两个概念是什么关系？</strong>
          <div className="blackboard__graph-options">
            {relationOptions.map(option => <button key={option} type="button" aria-pressed={preset === option}
              onClick={() => onDraft(current => ({ ...current, preset: option, custom: "" }))}>{option}</button>)}
          </div>
          <div className="blackboard__graph-relation-input">
            <input value={custom} maxLength={32} placeholder="或自填关系" aria-label="自填关系"
              onChange={event => {
                const custom = event.target.value;
                onDraft(current => ({ ...current, preset: "", custom }));
              }} />
            <button type="submit" disabled={!relation || !!duplicate}>确认</button>
          </div>
          {duplicate && <span className="blackboard__graph-duplicate">你已经连过这两个概念。可点原线删除。</span>}
        </form>}
      </div>}
    {typeof block.data.note === "string" && block.data.note && <figcaption className="blackboard__caption">{block.data.note}</figcaption>}
    {(hasActions || (editing && canEdit)) && <div className="blackboard__graph-footer">
      {learnerEdges.length > 0 && <span>虚线是你的连线，点击可删除。</span>}
      {onSubmit && <button type="button" className="blackboard__graph-submit" disabled={!hasActions || submitBusy}
        onClick={() => {
          const { summaryText, graphSnapshot } = serializeConceptMap(pageId, block, nodes, edges, edits);
          onSubmit(summaryText, graphSnapshot);
        }}>请小Z点评</button>}
    </div>}
  </figure>;
}
