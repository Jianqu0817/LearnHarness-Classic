import { createContext, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState,
  type CSSProperties, type PointerEvent, type ReactNode } from "react";
import { ArrowRight, ChevronDown, ChevronUp, Lightbulb, MessageSquareText, Pause, Play, Volume2, VolumeX } from "lucide-react";
import { useClassroomStore } from "../../app/classroomStore";
import type { ToolStatus } from "../../app/protocol";
import { MarkdownText } from "../MarkdownText";
import { mathSafeSpeechCut, mathTypewriterUnits } from "../markdownMath";
import { Transcript } from "./Transcript";
import { DIALOG_SIZE_STORAGE_KEY, dialogHeightForRatio, dialogRatioForHeight, dialogScalesForRatio,
  parseDialogRatio, stepDialogRatio } from "./dialogResize";
import "../../theme/galgame-dialog.css";

const emotions: Record<string, string> = {
  neutral: "平静", warm: "温和", focused: "专注", thinking: "思考", encouraging: "鼓励",
  happy: "欣喜", concerned: "关切", curious: "好奇", thoughtful: "思考", smile: "微笑",
  explaining: "讲解", point_board: "指向板书", empathetic: "安抚", explain: "讲解", think: "思考",
};

type ClassroomActions = {
  onContinue?: () => void;
  onMoreExample?: () => void;
  toolStatus?: ToolStatus | null;
};

export const ClassroomActionsContext = createContext<ClassroomActions>({});

type GalgameDialogProps = ClassroomActions & {
  teacher: string;
  portrait?: ReactNode;
  pointing: boolean;
  modalOpen: boolean;
  onLog: () => void;
  onReplay: () => void;
  isDemo: boolean;
  voiceOn: boolean;
  voiceBusy: boolean;
  voiceRead: boolean;
  voiceFailed: boolean;
  onVoice: () => void;
  onSilentSpeech: (active: boolean) => void;
};

export type ClassroomTiming = {
  typewriter_speed: "normal" | "fast" | "off";
  auto_advance_speed: "slow" | "normal" | "fast";
};

export const defaultClassroomTiming: ClassroomTiming = { typewriter_speed: "normal", auto_advance_speed: "normal" };
export const ClassroomTimingContext = createContext(defaultClassroomTiming);
const advanceScale = { slow: 1.5, normal: 1, fast: 0.65 } as const;

const writtenStructure = /(?:^|\n)\s{0,3}(?:#{1,6}\s|(?:[-*+]\s|\d+[.)]\s)|```|~~~|\$\$|\\\[|\|)|\$\$[^$]+\$\$/;

export function isClassroomHandout(text: string) {
  return text.trim().length > 148 || writtenStructure.test(text);
}

/** The original stays in the transcript and reader. The stage and TTS use this same excerpt. */
export function stageSpeechText(text: string, role: "user" | "assistant") {
  if (role === "user" || !text.trim()) return text;
  if (!isClassroomHandout(text)) return text;
  const prose = text
    .replace(/```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)|\$\$[\s\S]*?(?:\$\$|$)|\\\[[\s\S]*?(?:\\\]|$)/g, "\n")
    .split(/\r?\n/).filter(line => !writtenStructure.test(line)).join(" ").trim();
  if (!prose) return "这部分的完整内容，请看「讲义」。";
  const stops = [...prose.matchAll(/[。！？!?；;](?:[”’」])?|\.(?=\s|$)/g)];
  const limit = 148;
  if (prose.length <= limit && stops.length <= 3) return prose;
  const early = stops.findLast((match, index) => index < 2 && match.index + match[0].length <= limit);
  const pause = Math.max(prose.lastIndexOf("，", limit), prose.lastIndexOf(" ", limit));
  const boundary = early ? early.index + early[0].length : pause > 40 ? pause : limit;
  const cut = mathSafeSpeechCut(prose, boundary);
  if (cut <= 0 || cut > limit + 40) return "这部分的完整内容，请看「讲义」。";
  return prose.slice(0, cut).trimEnd() + (cut < prose.length && !early ? "…" : "");
}

function useReducedMotion() {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const preference = window.matchMedia(query);
    const changed = () => setReduced(preference.matches);
    preference.addEventListener("change", changed);
    return () => preference.removeEventListener("change", changed);
  }, []);
  return reduced;
}

export function GalgameDialogBox({ teacher, portrait, pointing, modalOpen, onLog, onReplay, isDemo,
  voiceOn, voiceBusy, voiceRead, voiceFailed, onVoice, onSilentSpeech, onContinue, onMoreExample, toolStatus }: GalgameDialogProps) {
  const { beats, at, stage, next, settle, auto, skip, toggleAuto, running, log } = useClassroomStore();
  const [expanded, setExpanded] = useState(false);
  const [sizeRatio, setSizeRatio] = useState(() => {
    try {
      return parseDialogRatio(window.localStorage.getItem(DIALOG_SIZE_STORAGE_KEY));
    } catch {
      return 0;
    }
  });
  const [viewportHeight, setViewportHeight] = useState(() => window.innerHeight);
  const [resizing, setResizing] = useState(false);
  const dragStart = useRef<{ pointerId: number; y: number; height: number } | null>(null);
  const dialogHeight = dialogHeightForRatio(sizeRatio, viewportHeight);
  const { bodyScale, metaScale } = dialogScalesForRatio(sizeRatio);
  const dialogStyle = {
    "--dialog-min-height": dialogHeight + "px",
    "--dialog-body-scale": bodyScale,
    "--dialog-meta-scale": metaScale,
  } as CSSProperties;
  const transcriptId = useId();
  const line = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const entries = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const actions = useContext(ClassroomActionsContext);
  const continueLesson = onContinue ?? actions.onContinue;
  const moreExample = onMoreExample ?? actions.onMoreExample;
  const progressStatus = running ? toolStatus ?? actions.toolStatus : null;
  const beat = beats[at];
  const text = (beat && stageSpeechText(beat.text, beat.role)) || (beat ? "请看板书。" : running ? progressStatus?.label ?? "老师正在组织讲解…" :
    isDemo ? "正在翻开讲义…" : "写下你的问题，开始这一课。");
  const [progress, setProgress] = useState({ beat, count: 0 });
  const reducedMotion = useReducedMotion();
  const { typewriter_speed, auto_advance_speed } = useContext(ClassroomTimingContext);
  const instant = reducedMotion || typewriter_speed === "off";
  const units = useMemo(() => mathTypewriterUnits(text), [text]);
  const count = expanded || skip || instant || !beat ? units.length : progress.beat === beat ? progress.count : 0;
  const full = count >= units.length;
  const hasNext = at >= 0 && at + 1 < beats.length;
  const showContinue = full && !hasNext && !running && !isDemo && !!beat && !!continueLesson;
  const teacherSpeaking = beat?.role !== "user";
  const silentSpeech = teacherSpeaking && !full && !modalOpen && !voiceOn && !voiceBusy;
  useEffect(() => { onSilentSpeech(silentSpeech); }, [silentSpeech, onSilentSpeech]);
  const speaker = teacherSpeaking ? teacher : isDemo ? "示范学生" : "你";
  const { emotion, pose } = stage.directive;
  const teacherEmotion = pointing ? emotions.point_board : (emotion === "neutral" ? emotions[pose] : undefined) ?? emotions[emotion] ?? emotions.neutral;

  useEffect(() => {
    const resize = () => setViewportHeight(window.innerHeight);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem(DIALOG_SIZE_STORAGE_KEY, String(sizeRatio));
    } catch {
      // The current adjustment remains available when browser storage is disabled.
    }
  }, [sizeRatio]);

  const startResize = (event: PointerEvent<HTMLDivElement>) => {
    if (!event.isPrimary || event.button !== 0 || dragStart.current) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    dragStart.current = { pointerId: event.pointerId, y: event.clientY, height: dialogHeight };
    setResizing(true);
  };
  const moveResize = (event: PointerEvent<HTMLDivElement>) => {
    const start = dragStart.current;
    if (start?.pointerId !== event.pointerId) return;
    setSizeRatio(dialogRatioForHeight(start.height + start.y - event.clientY, viewportHeight));
  };
  const endResize = (event: PointerEvent<HTMLDivElement>) => {
    if (dragStart.current?.pointerId !== event.pointerId) return;
    dragStart.current = null;
    setResizing(false);
  };

  const advance = () => {
    if (!full) setProgress({ beat, count: units.length });
    else if (hasNext) next();
  };

  const keyboardAction = useRef<(() => void) | undefined>(undefined);
  keyboardAction.current = showContinue ? continueLesson : !full || hasNext ? advance : undefined;
  useEffect(() => {
    if (!beat || skip || instant || modalOpen || full) return;
    const step = typewriter_speed === "fast" ? 4 : 2;
    const timer = window.setInterval(() => {
      setProgress(previous => ({
        beat,
        count: Math.min(units.length, (previous.beat === beat ? previous.count : 0) + step),
      }));
    }, 28);
    return () => window.clearInterval(timer);
  }, [beat, skip, instant, modalOpen, full, units.length, typewriter_speed]);

  useEffect(() => {
    if (!auto || !full || !hasNext || expanded || modalOpen || voiceBusy) return;
    const wait = voiceRead ? 360 : Math.min(6000, Math.max(1100, units.length * 60));
    const timer = window.setTimeout(next, wait * advanceScale[auto_advance_speed]);
    return () => window.clearTimeout(timer);
  }, [auto, full, hasNext, next, units.length, expanded, modalOpen, beat, voiceRead, voiceBusy, auto_advance_speed]);

  useEffect(() => {
    if (modalOpen || expanded) return;
    const press = (event: KeyboardEvent) => {
      if (event.code !== "Space" || event.repeat || event.defaultPrevented) return;
      if (document.querySelector("dialog[open]")) return;
      if (window.getSelection()?.toString().trim()) return;
      if (event.target instanceof Element && event.target.closest(
        "input, textarea, button, select, a, summary, [contenteditable], [role='button'], [role='tab'], [role='slider'], [data-board-reading]",
      )) return;
      const action = keyboardAction.current;
      if (!action) return;
      event.preventDefault();
      action();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [modalOpen, expanded]);

  useLayoutEffect(() => {
    const panel = scroller.current;
    const content = entries.current;
    if (!expanded || !panel || !content) return;
    const follow = () => {
      if (following.current) panel.scrollTop = panel.scrollHeight;
    };
    follow();
    const observer = new ResizeObserver(follow);
    observer.observe(content);
    observer.observe(panel);
    return () => observer.disconnect();
  }, [expanded]);

  useLayoutEffect(() => {
    const panel = scroller.current;
    if (panel && following.current) panel.scrollTop = panel.scrollHeight;
  }, [log]);

  useLayoutEffect(() => {
    if (!full && line.current) line.current.querySelector(".galgame-dialog__caret")?.scrollIntoView({ block: "nearest" });
  }, [count, full]);

  const toggleTranscript = () => {
    if (!expanded) {
      following.current = true;
      settle();
    }
    setExpanded(!expanded);
  };
  const transcriptLabel = expanded ? "收起对话框" : "展开对话框";

  return <section className="galgame-dialog" aria-label="课堂对话" style={dialogStyle} data-resizing={resizing}>
    <div className="galgame-dialog__resize-handle" role="slider" tabIndex={0} aria-orientation="vertical"
      aria-label="调整讲课框大小与字体" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(sizeRatio * 100)}
      title="上下拖拽调整讲课框与字体大小（双击恢复默认）"
      onPointerDown={startResize} onPointerMove={moveResize} onPointerUp={endResize}
      onPointerCancel={endResize} onLostPointerCapture={endResize}
      onDoubleClick={() => setSizeRatio(0)} onKeyDown={event => {
        switch (event.key) {
          case "ArrowUp": setSizeRatio(ratio => stepDialogRatio(ratio, 1)); break;
          case "ArrowDown": setSizeRatio(ratio => stepDialogRatio(ratio, -1)); break;
          case "Home": setSizeRatio(0); break;
          case "End": setSizeRatio(1); break;
          default: return;
        }
        event.preventDefault();
      }} />
    {expanded && <div id={transcriptId} ref={scroller} tabIndex={0} role="region" aria-label="完整课堂对话"
      className="galgame-dialog__transcript" onScroll={event => {
        const panel = event.currentTarget;
        following.current = panel.scrollHeight - panel.scrollTop - panel.clientHeight < 48;
      }}>
      <div ref={entries}><Transcript teacher={teacher} isDemo={isDemo} /></div>
    </div>}
    <header className="galgame-dialog__meta" data-speaker={teacherSpeaking ? "teacher" : "student"}>
      {portrait && <div className="galgame-dialog__portrait" aria-hidden="true">{portrait}</div>}
      <strong className="galgame-dialog__speaker">{!portrait && <span aria-hidden="true" />}{speaker}</strong>
      {teacherSpeaking && beat && <span className="galgame-dialog__emotion">{teacherEmotion}</span>}
      {beats.length > 0 && <span className="galgame-dialog__position" aria-label={`第 ${at + 1} 句，共 ${beats.length} 句`}>
        {at + 1} <span>/</span> {beats.length}
      </span>}
    </header>
    <div className="galgame-dialog__body" hidden={expanded}>
      <div key={at} ref={line} className="galgame-dialog__line" onClick={advance}>
        <button type="button" className="galgame-dialog__line-action"
          aria-label={full ? hasNext ? "播放下一句" : "本句已读完" : "显示整句"} />
        <div className="galgame-dialog__reserve classroom-rich-text" aria-hidden="true"><MarkdownText inline source={text} /></div>
        <div className="galgame-dialog__speech classroom-rich-text" aria-hidden="true">
          <MarkdownText inline source={full ? text : units.slice(0, count).join("")} />
          {!full && <i className="galgame-dialog__caret" />}
        </div>
      </div>
      <span className="galgame-dialog__accessible" aria-live="polite">{speaker}：{text}</span>
      {progressStatus && beat && <p className="galgame-tool-progress" role="status">
        <span className="classroom-tool-progress" data-status={progressStatus.status}>{progressStatus.label}</span>
      </p>}
    </div>
    <footer className="galgame-dialog__controls">
      <div className="galgame-dialog__tools">
        <button type="button" onClick={onVoice} aria-pressed={voiceOn} aria-label={voiceFailed ? "重试朗读" : voiceOn ? "暂停朗读" : "开启朗读"}
          title={voiceFailed ? "重试朗读" : voiceOn ? "暂停朗读" : "开启朗读"}>{voiceOn ? <Volume2/> : <VolumeX/>}</button>
        <button type="button" onClick={toggleAuto} aria-pressed={auto} title="自动连播" aria-label="自动连播">{auto ? <Pause /> : <Play />}</button>
        <button type="button" onClick={toggleTranscript} aria-expanded={expanded} aria-controls={expanded ? transcriptId : undefined}
          disabled={!expanded && !beat && !log.length} title={transcriptLabel} aria-label={transcriptLabel}>
          {expanded ? <ChevronDown /> : <ChevronUp />}
        </button>
        <button type="button" onClick={onLog} title="对话记录" aria-label="对话记录"><MessageSquareText /></button>
      </div>
      {full && !hasNext && !running && isDemo && beat
        ? <button type="button" className="galgame-dialog__next" onClick={onReplay}>重新播放 <ArrowRight /></button>
        : showContinue ? <div className="galgame-dialog__actions">
          {moreExample && <button type="button" onClick={moreExample} title="举个例子" aria-label="举个例子"><Lightbulb /></button>}
          <button type="button" className="galgame-dialog__next galgame-dialog__continue" onClick={continueLesson}
            aria-keyshortcuts={expanded ? undefined : "Space"}>
            继续讲课 {!expanded && <kbd aria-hidden="true">Space</kbd>}<ArrowRight aria-hidden="true" />
          </button>
        </div>
        : <button type="button" className="galgame-dialog__next" disabled={full && !hasNext} onClick={advance}>
          {!full ? "显示整句" : hasNext ? "下一句" : running ? "聆听中" : "已读完"}
          {hasNext && !expanded && <kbd>Space</kbd>}<ArrowRight />
        </button>}
    </footer>
    {at >= 0 && beats.length > 0 && <div className="galgame-dialog__progress" aria-hidden="true">
      <span style={{transform: `scaleX(${(at + 1) / beats.length})`}} />
    </div>}
  </section>;
}
