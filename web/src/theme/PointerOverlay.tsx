import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { useCharacter } from "./AvatarRenderer";
import { setStageFocus } from "./live2dBridge";
import { clipPointerBounds, findBoardTarget, pointerGlide, pointerRestPose, type Bounds, type Clip, type Pose } from "./pointerGeometry";
import "./pointer.css";

export type PointerTarget = {
  target_id: string;
  style: "pointer_stick" | "chalk_circle" | "chalk_underline" | "pulse_focus";
  label?: string;
};

type PointerFrame = {
  cue: PointerTarget;
  bounds: Bounds;
  viewport: Bounds;
  pose: Pose;
  settled: boolean;
  chalk: boolean;
};

function visibleViewport(): Bounds {
  const view = window.visualViewport;
  const left = view?.offsetLeft ?? 0;
  const top = view?.offsetTop ?? 0;
  return { left, top, right: left + (view?.width ?? window.innerWidth), bottom: top + (view?.height ?? window.innerHeight) };
}

function innerBounds(element: Element): Bounds {
  const rect = element.getBoundingClientRect();
  const scaleX = element instanceof HTMLElement && element.offsetWidth ? rect.width / element.offsetWidth : 1;
  const scaleY = element instanceof HTMLElement && element.offsetHeight ? rect.height / element.offsetHeight : 1;
  const left = rect.left + element.clientLeft * scaleX;
  const top = rect.top + element.clientTop * scaleY;
  return { left, top, right: left + element.clientWidth * scaleX, bottom: top + element.clientHeight * scaleY };
}

function visibleBounds(target: Element, viewport: Bounds): Bounds | null {
  if (getComputedStyle(target).visibility !== "visible") return null;
  const clips: Clip[] = [];
  for (let parent = target.parentElement; parent; parent = parent.parentElement) {
    const style = getComputedStyle(parent);
    const x = /auto|scroll|hidden|clip/.test(style.overflowX);
    const y = /auto|scroll|hidden|clip/.test(style.overflowY);
    if (x || y) clips.push({ frame: innerBounds(parent), x, y });
  }
  return clipPointerBounds(target.getBoundingClientRect(), viewport, clips);
}

function sameBounds(a: Bounds, b: Bounds) {
  return a.left === b.left && a.right === b.right && a.top === b.top && a.bottom === b.bottom;
}

const handledReveal = new WeakMap<HTMLElement, { cue: PointerTarget; block: Element }>();

function revealBlock(target: Element, cue: PointerTarget, issuedPage: string | undefined, reducedMotion: boolean) {
  const scroller = target.closest<HTMLElement>("[data-board-viewport]");
  const block = target.closest("[data-board-block]");
  const page = target.closest<HTMLElement>("[data-board-stage]")?.dataset.boardPage;
  if (!scroller || !block || page !== issuedPage || !scroller.clientHeight) return;
  const previous = handledReveal.get(scroller);
  if (previous?.cue === cue) return;
  handledReveal.set(scroller, { cue, block });

  const behavior = reducedMotion ? "auto" : "smooth";
  const horizontal = target.closest<HTMLElement>(".blackboard__svg, .blackboard__wide, pre");
  if (horizontal && horizontal.scrollWidth > horizontal.clientWidth) {
    const clip = innerBounds(horizontal);
    const rect = target.getBoundingClientRect();
    const inset = 12;
    const scale = (clip.right - clip.left) / horizontal.clientWidth;
    const fits = rect.width + 2 * inset <= clip.right - clip.left;
    let delta = 0;
    if (rect.left < clip.left + inset && (fits || rect.right <= clip.left)) delta = rect.left - clip.left - inset;
    else if (rect.right > clip.right - inset && (fits || rect.left >= clip.right)) {
      delta = fits ? rect.right - clip.right + inset : rect.left - clip.left - inset;
    }
    if (delta && scale) horizontal.scrollTo({ left: horizontal.scrollLeft + delta / scale, behavior });
  }

  if (previous?.block === block) return;

  const bounds = innerBounds(scroller);
  const rect = target.getBoundingClientRect();
  const height = bounds.bottom - bounds.top;
  if (!rect.height || !height) return;
  const scale = height / scroller.clientHeight;
  const inset = 16 * scale;
  let delta = 0;
  if (rect.height <= height - 2 * inset) {
    // Showing a table's heading alone is not enough: fit both rows when they fit.
    if (rect.bottom > bounds.bottom - inset) delta = rect.bottom - bounds.bottom + inset;
    else if (rect.top < bounds.top + inset) delta = rect.top - bounds.top - inset;
  } else if (rect.top > bounds.top + height / 2 || rect.bottom <= bounds.top + inset) {
    delta = rect.top - bounds.top - inset;
  }
  if (Math.abs(delta) < 2) return;

  // Move only the blackboard's scroller, once for this cross-block cue.
  scroller.scrollTo({ top: scroller.scrollTop + delta / scale, behavior });
}

function usePointerMotion(cue: PointerTarget | null | undefined, onStage: boolean): PointerFrame | null {
  const [frame, setFrame] = useState<PointerFrame | null>(null);
  const lastPose = useRef<Pose | null>(null);
  useLayoutEffect(() => {
    if (!cue) {
      lastPose.current = null;
      return;
    }

    const getBoard = () => document.querySelector<HTMLElement>("[data-board-stage]");
    const issuedPage = getBoard()?.dataset.boardPage;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let target: Element | null = null;
    let observedBoard: HTMLElement | null = null;
    let focusStage: Element | null = null;
    let frameId = 0;
    let measured: PointerFrame | null | undefined;
    let travel: { start: number; from: Pose; duration: number } | null | undefined;
    const resized = new ResizeObserver(() => queue());

    const measure = (now: number) => {
      frameId = 0;
      const board = getBoard();
      const stage = onStage ? board?.closest(".galgame-stage") ?? null : null;
      if (focusStage !== stage) {
        if (focusStage) setStageFocus(focusStage, null);
        focusStage = stage;
        if (focusStage) setStageFocus(focusStage, measured?.pose ?? null);
      }
      const targetMatches = target?.isConnected && board?.contains(target)
        && (target.getAttribute("data-board-id") === cue.target_id || target.id === cue.target_id);
      if (!targetMatches || observedBoard !== board) {
        const found = board ? findBoardTarget(board, cue.target_id) ?? null : null;
        if (observedBoard !== board || target !== found) {
          resized.disconnect();
          observedBoard = board;
          target = found;
          if (board) resized.observe(board);
          if (found) {
            resized.observe(found);
            const surface = found.closest("[data-board-viewport]");
            if (surface) resized.observe(surface);
            const block = found.closest("[data-board-block]");
            if (block && block !== found) resized.observe(block);
            revealBlock(found, cue, issuedPage, motion.matches);
          }
        }
      }
      const surface = onStage && target?.closest("[data-board-viewport]");
      const viewport = surface ? innerBounds(surface) : visibleViewport();
      const bounds = target ? visibleBounds(target, viewport) : null;
      if (bounds) {
        const destination = pointerRestPose(bounds, viewport);
        if (travel === undefined) {
          const from = lastPose.current ?? { ...destination, x: destination.x + Math.sign(Math.cos(destination.angle * Math.PI / 180)) * 27, y: destination.y + 20 };
          const distance = Math.hypot(destination.x - from.x, destination.y - from.y);
          travel = motion.matches || distance < 1 ? null : {
            start: now, from, duration: Math.min(480, 230 + distance * 0.48),
          };
        }
        if (travel && (motion.matches || now >= travel.start + travel.duration)) travel = null;
        const settled = !travel;
        const pose = travel ? pointerGlide(travel.from, destination, (now - travel.start) / travel.duration) : destination;
        lastPose.current = pose;
        if (!measured || !sameBounds(bounds, measured.bounds) || !sameBounds(viewport, measured.viewport)
          || settled !== measured.settled || !settled) {
          measured = { cue, bounds, viewport, pose, settled, chalk: Boolean(target?.closest(".blackboard__provided-svg")) };
          if (focusStage) setStageFocus(focusStage, pose);
          setFrame(measured);
        }
      } else if (measured !== null) {
        measured = null;
        if (focusStage) setStageFocus(focusStage, null);
        setFrame(null);
      }
      if (target && travel) frameId = requestAnimationFrame(measure);
    };
    const queue = () => { if (!frameId) frameId = requestAnimationFrame(measure); };
    const mutations = new MutationObserver(queue);
    mutations.observe(document.body, {
      childList: true, subtree: true, attributes: true, attributeFilter: ["data-board-id", "data-board-page"],
    });
    window.addEventListener("scroll", queue, { passive: true, capture: true });
    window.addEventListener("resize", queue);
    const visualViewport = window.visualViewport;
    visualViewport?.addEventListener("scroll", queue);
    visualViewport?.addEventListener("resize", queue);
    motion.addEventListener("change", queue);
    measure(performance.now());
    return () => {
      if (focusStage) setStageFocus(focusStage, null);
      cancelAnimationFrame(frameId);
      mutations.disconnect();
      resized.disconnect();
      window.removeEventListener("scroll", queue, true);
      window.removeEventListener("resize", queue);
      visualViewport?.removeEventListener("scroll", queue);
      visualViewport?.removeEventListener("resize", queue);
      motion.removeEventListener("change", queue);
    };
  }, [cue, onStage]);
  return frame?.cue === cue ? frame ?? null : null;
}

export function PointerOverlay({ pointer, personaId, onStage, spriteVisible = onStage, paper = !onStage }: {
  pointer?: PointerTarget | null;
  personaId: string;
  onStage: boolean;
  spriteVisible?: boolean;
  paper?: boolean;
}) {
  const frame = usePointerMotion(pointer, onStage);
  const character = useCharacter(personaId)?.character;
  const theme = character?.pointer_theme;
  if (!pointer) return null;
  const showStick = character?.rig_type === "inochi2d" || !spriteVisible
    || !theme?.sprite_holds_stick || pointer.style === "pointer_stick";
  const pose = frame?.pose;
  const clip = onStage && frame ? frame.viewport : null;
  const style = {
    clipPath: clip ? `inset(${clip.top}px calc(100% - ${clip.right}px) calc(100% - ${clip.bottom}px) ${clip.left}px)` : undefined,
    ...(theme && {
      "--pointer-shaft": theme.color,
      "--pointer-tip": theme.color,
      "--pointer-tip-glow": theme.tip_glow,
    }),
  } as CSSProperties;
  return createPortal(<div className="teacher-pointer" data-ink={paper && !frame?.chalk ? "paper" : "chalk"} data-target={pointer.target_id} aria-hidden="true" hidden={!frame} style={style}>
    <svg className="teacher-pointer__stick" width="100%" height="100%">
      <g transform={pose ? `translate(${pose.x} ${pose.y}) rotate(${pose.angle})` : undefined}>
        {!onStage && showStick && <>
          <line x1="108" x2="0" className="teacher-pointer__shaft-shadow" />
          <line x1="108" x2="0" className="teacher-pointer__shaft" />
          <line x1="107" x2="85" className="teacher-pointer__handle" />
        </>}
        <circle r="3.1" className="teacher-pointer__tip" />
      </g>
    </svg>
    {frame?.settled && <PointerMark key={`${pointer.target_id}:${pointer.style}`} pointer={pointer} frame={frame} showLabel={!onStage} />}
  </div>, document.body);
}

function PointerMark({ pointer, frame, showLabel }: { pointer: PointerTarget; frame: PointerFrame; showLabel: boolean }) {
  const { bounds, viewport } = frame;
  const { left, right, top, bottom } = bounds;
  const width = right - left;
  const height = bottom - top;
  const pad = 6;
  const marker = { left: left - pad, top: top - pad, width: width + 2 * pad, height: height + 2 * pad };
  const labelWidth = Math.min(240, viewport.right - viewport.left - 18);
  const labelPosition = {
    left: Math.min(Math.max(viewport.left + 8, left), viewport.right - labelWidth - 8),
    top: top - viewport.top > 31 ? top - 29 : Math.min(viewport.bottom - 32, bottom + 10),
    maxWidth: `min(var(--pointer-label-width), ${labelWidth}px)`,
  };
  return <div className="teacher-pointer__act" data-pointer-style={pointer.style}>
    {pointer.style === "chalk_circle" && <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="teacher-pointer__chalk" style={marker}>
      <path d="M14 14 C29 3 78 0 92 19 C105 34 100 75 84 86 C66 102 30 100 12 83 C1 71 -3 43 7 25 C11 18 15 14 22 12" vectorEffect="non-scaling-stroke" />
      <path className="teacher-pointer__trace" d="M13 20 C31 5 78 2 91 21 C101 36 99 74 83 87 C64 99 28 98 12 80 C2 68 0 45 7 30" vectorEffect="non-scaling-stroke" />
    </svg>}
    {pointer.style === "chalk_underline" && <svg viewBox="0 0 100 10" preserveAspectRatio="none" className="teacher-pointer__chalk" style={{ left, top: bottom - 1, width, height: 10 }}>
      <path d="M2 6 Q27 2 44 4 T98 4" vectorEffect="non-scaling-stroke" />
      <path className="teacher-pointer__trace" d="M3 8 Q29 5 43 6 T94 6" vectorEffect="non-scaling-stroke" />
    </svg>}
    {pointer.style === "pulse_focus" && <div className="teacher-pointer__pulse" style={marker} />}
    {showLabel && pointer.label && <span className="teacher-pointer__label" style={labelPosition}>{pointer.label}</span>}
  </div>;
}
