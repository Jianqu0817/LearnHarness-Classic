import { useEffect, useId, useMemo, useState } from "react";
import { BoardFigureZoom } from "./BoardFigureZoom";
export { MarkdownText as BoardMarkdown } from "../components/MarkdownText";

const svgNamespace = "http://www.w3.org/2000/svg";
const svgTags = new Set(`svg g title desc text tspan textPath path rect circle ellipse line polyline polygon
  defs marker linearGradient radialGradient stop clipPath pattern mask symbol use`.split(/\s+/));
const svgAttributes = new Set(`viewBox preserveAspectRatio width height x y x1 x2 y1 y2 dx dy cx cy r rx ry fx fy fr
  d points transform fill fill-opacity fill-rule clip-rule stroke stroke-width stroke-opacity stroke-linecap
  stroke-linejoin stroke-dasharray stroke-dashoffset stroke-miterlimit opacity font-size font-family font-weight font-style
  text-anchor dominant-baseline alignment-baseline textLength lengthAdjust letter-spacing paint-order vector-effect
  orient markerWidth markerHeight refX refY markerUnits marker-start marker-mid marker-end offset stop-color stop-opacity
  gradientUnits gradientTransform spreadMethod patternUnits patternContentUnits patternTransform clipPathUnits clip-path
  mask maskUnits maskContentUnits pathLength startOffset`.split(/\s+/));
const referenceAttributes = new Set(["fill", "stroke", "clip-path", "mask", "marker-start", "marker-mid", "marker-end"]);
const localUrl = /^url\(\s*["']?#([\w.:-]+)["']?\s*\)$/;
const simpleId = /^[\w.:-]+$/;
const svgPaintStyles = new Set(["fill", "stroke", "stroke-width", "opacity", "fill-opacity", "stroke-opacity", "stroke-dasharray", "font-size", "font-weight"]);

export function sanitizeBoardSvg(source: string, prefix: string, fromMermaid = false, includeBoardIds = true): { markup: string; labels: string[] } | null {
  if (/<!\s*(doctype|entity)/i.test(source)) return null;
  const parsed = new DOMParser().parseFromString(source, "image/svg+xml");
  const root = parsed.documentElement;
  if (root.localName !== "svg" || root.namespaceURI && root.namespaceURI !== svgNamespace || parsed.querySelector("parsererror")) return null;
  const labels: string[] = [];

  // Construct a new SVG instead of moving parsed nodes into the live document.
  const copy = (node: Element): SVGElement | null => {
    if (!svgTags.has(node.localName) || node.namespaceURI && node.namespaceURI !== svgNamespace) return null;
    const safe = document.createElementNS(svgNamespace, node.localName);
    for (const { name, value } of node.attributes) {
      if (name === "href" || name === "xlink:href") {
        if (["use", "textPath", "linearGradient", "radialGradient", "pattern"].includes(node.localName) && value.startsWith("#") && simpleId.test(value.slice(1))) {
          safe.setAttribute("href", `#${prefix}-${value.slice(1)}`);
        }
      } else if (svgAttributes.has(name)) {
        const internalRef = localUrl.exec(value);
        if (internalRef && referenceAttributes.has(name)) {
          safe.setAttribute(name, `url(#${prefix}-${internalRef[1]})`);
        } else if (!/[\\();]/.test(value) || /^[-\w.,%+ ()\n\r\t]+$/.test(value) && !/url\s*\(/i.test(value)) {
          safe.setAttribute(name, value);
        }
      }
    }
    // Mermaid expresses diagram-specific colors in inline styles; copy only visual declarations.
    if (fromMermaid) {
      const className = node.getAttribute("class");
      if (className) safe.setAttribute("class", className.split(/\s+/).filter(name => /^[\w-]+$/.test(name)).map(name => `bdm-${name}`).join(" "));
      for (const declaration of (node.getAttribute("style") || "").split(";")) {
        const [name, value] = declaration.split(":").map(part => part.trim());
        if (svgPaintStyles.has(name) && /^[\w#.+%, -]+$/.test(value || "")) safe.setAttribute(name, value);
      }
    }
    const id = node.getAttribute("id") || "";
    if (simpleId.test(id)) safe.id = `${prefix}-${id}`;
    const mermaidNodeId = /(?:^|-)flowchart-(.+)-\d+$/.exec(id)?.[1];
    const target = node.getAttribute("data-board-id") || (fromMermaid ? mermaidNodeId : id);
    if (includeBoardIds && target && simpleId.test(target) && node !== root) safe.setAttribute("data-board-id", target);

    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE && child.textContent) {
        safe.append(document.createTextNode(child.textContent));
      } else if (child.nodeType === Node.ELEMENT_NODE) {
        const element = copy(child as Element);
        if (element) safe.append(element);
      }
    }
    if (["title", "desc", "text"].includes(node.localName) && safe.textContent?.trim()) labels.push(safe.textContent.trim());
    return safe;
  };

  const svg = copy(root)!;
  if (!svg.hasAttribute("viewBox")) {
    const width = Number.parseFloat(svg.getAttribute("width") || "") || 300;
    const height = Number.parseFloat(svg.getAttribute("height") || "") || 150;
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  }
  svg.removeAttribute("width");
  svg.removeAttribute("height");
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  return { markup: new XMLSerializer().serializeToString(svg), labels: [...new Set(labels)] };
}

// Reject source features that can change Mermaid's security settings or load a URL before SVG sanitization.
export function safeMermaidSource(source: string): boolean {
  return Boolean(source.trim()) && source.length <= 12000
    && !/^\s*---|%%\s*\{|(?:^|[;\n])\s*(?:click|links?|href|callback)\b/im.test(source)
    && !/url\s*\(|\]\s*\(|\b(?:https?|data|javascript|file|ftp|mailto):|<\/?(?:a|img|iframe|video|source|script|style)\b|["'(]\s*\/\//i.test(source)
    && !/\b(?:img|icon)\s*:/i.test(source);
}


export function BoardSvg({ source, alt }: { source: string; alt: string }) {
  const id = useId().replace(/[^\w-]/g, "");
  const svg = useMemo(() => sanitizeBoardSvg(source, `svg-${id}`), [source, id]);
  const figure = (markup: string) => <div className="blackboard__svg blackboard__provided-svg" role="img" aria-label={alt}
    dangerouslySetInnerHTML={{__html:markup}}/>;
  return svg ? <BoardFigureZoom label={alt} renderPreview={() => figure(sanitizeBoardSvg(source, `zoom-svg-${id}`, false, false)!.markup)}>
    {figure(svg.markup)}
  </BoardFigureZoom>
    : <p className="blackboard__figure-error">这张 SVG 图暂时无法显示。</p>;
}

let mermaidInstance: Promise<typeof import("mermaid")["default"]> | undefined;
function loadMermaid() {
  mermaidInstance ??= import("mermaid").then(({ default: mermaid }) => {
    mermaid.initialize({
      startOnLoad: false, securityLevel: "strict", htmlLabels: false, suppressErrorRendering: true,
      maxTextSize: 12000, maxEdges: 80, theme: "base", fontFamily: "system-ui, sans-serif",
      themeVariables: {
        darkMode: true, primaryColor: "#294d43", primaryTextColor: "#f6f0e0", primaryBorderColor: "#79ab99",
        lineColor: "#96b7a6", secondaryColor: "#2b5147", tertiaryColor: "#25443c", textColor: "#f6f0e0",
        edgeLabelBackground: "#203e36",
      },
    });
    return mermaid;
  });
  return mermaidInstance;
}

type DiagramResult = { source: string; markup: string; renderedSvg: string } | { source: string; markup: null };
export function BoardMermaid({ source, alt }: { source: string; alt: string }) {
  const id = useId().replace(/[^\w-]/g, "");
  const supported = safeMermaidSource(source);
  const [result, setResult] = useState<DiagramResult | null>(null);
  useEffect(() => {
    if (!supported) return;
    let obsolete = false;
    const host = document.createElement("div");
    // Mermaid's layout engine needs an attached element to measure its text.
    host.className = "blackboard__mermaid-measure";
    document.body.append(host);
    void loadMermaid()
      .then(async mermaid => {
        if (obsolete) return;
        const { svg } = await mermaid.render(`mermaid-${id}`, source, host);
        if (!obsolete) {
          const sanitized = sanitizeBoardSvg(svg, `diagram-${id}`, true);
          setResult(sanitized ? {source, markup:sanitized.markup, renderedSvg:svg} : {source, markup:null});
        }
      })
      .catch(() => { if (!obsolete) setResult({ source, markup: null }); })
      .finally(() => host.remove());
    return () => { obsolete = true; host.remove(); };
  }, [supported, source, id]);
  if (!supported || (result?.source === source && !result.markup)) {
    return <p className="blackboard__figure-error">这个流程图暂时无法显示。</p>;
  }
  if (result?.source !== source) return <p className="blackboard__figure-pending" role="status">正在绘制流程图…</p>;
  const figure = (markup: string) => <div className="blackboard__svg blackboard__mermaid" role="img" aria-label={alt}
    dangerouslySetInnerHTML={{__html:markup}}/>;
  return result.markup && <BoardFigureZoom label={alt}
    renderPreview={() => figure(sanitizeBoardSvg(result.renderedSvg, `zoom-diagram-${id}`, true, false)!.markup)}>
    {figure(result.markup)}
  </BoardFigureZoom>;
}
