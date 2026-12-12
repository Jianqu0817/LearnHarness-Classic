import {useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode} from 'react'
import {BookOpen, ClipboardCheck, FileText, Maximize2, MessageSquareText, Minimize2, PenLine, X} from 'lucide-react'
import type {SourceDoc} from '../../app/connection'
import type {LogEntry, Source} from '../../app/protocol'
import {SelectionAskButton, SourceReader, type SourceReading} from '../../app/SourceReader'
import {SelectionPill} from '../../theme/MotionShell'
import {BlackboardStage} from '../../whiteboard/BlackboardStage'
import {BoardReadingContext} from '../../whiteboard/MarkdownDocBlock'
import type {BoardState} from '../../whiteboard/boardState'
import type {SubmitConceptMap} from '../../whiteboard/conceptBuilder'
import {MarkdownText} from '../MarkdownText'
import {isClassroomHandout} from './GalgameDialogBox'
import {SideQuestion, type RegionReference} from './RightDrawer'

const readingTabs = [
  {id:'board', label:'课堂板书', short:'板书', icon:PenLine},
  {id:'source', label:'PDF 与原文', short:'原文', icon:BookOpen},
  {id:'handout', label:'课堂讲义', short:'讲义', icon:FileText},
  {id:'side', label:'侧边追问', short:'追问', icon:MessageSquareText},
] as const
const exerciseTab = {id:'exercise', label:'课堂练习', short:'练习', icon:ClipboardCheck} as const
export type DeskTab = typeof readingTabs[number]['id'] | 'exercise'
export type CameraMode = 'talk' | 'lecture' | 'reading' | 'reading-focus'
export const deskWidthKey = 'learnharness.stageWidthRatio'
const minWidth = 70
const maxWidth = 87
export const defaultWidth = 82
export const deskWidthLimit = (width: number) => Math.round(Math.min(maxWidth, Math.max(minWidth, width)) * 10) / 10

export function stageHandouts(log: LogEntry[], board: BoardState) {
  const notes: {id:string; title:string; text:string}[] = []
  const included = new Set<string>()
  const keep = (id: string, title: string, text: string) => {
    const body = text.trim()
    if (body && !included.has(body)) { included.add(body); notes.push({id,title,text:body}) }
  }
  for (const page of board.pages) for (const block of page.blocks) {
    if (block.kind === 'markdown_doc' && typeof block.data.markdown === 'string') {
      keep('board:'+block.element_id, block.title || '板书讲义', block.data.markdown)
    }
  }
  for (const message of log) if (message.role === 'assistant' && isClassroomHandout(message.content)) {
    keep('reply:'+message.id, '老师的讲解', message.content)
  }
  return notes
}

type Props = {
  id: string; tab: DeskTab; open: boolean; focused: boolean; width: number | null; resizable: boolean
  title: string; objective?: string; line?: string; pointerLabel?: string; attention?: DeskTab
  exercise?: {id: string; card: ReactNode}
  board: BoardState; onPageChange: (id: string) => void
  notes: ReturnType<typeof stageHandouts>; docs: SourceDoc[]; source: Source | null; sources: Source[]
  sourceReading: SourceReading
  sessionId?: string; isDemo: boolean; onSelectTab: (tab: DeskTab) => void; onClose: () => void
  onFocus: () => void; onWidth: (width: number | null) => void
  onBoardReading?: (open: boolean) => void; onSubmitConceptMap?: SubmitConceptMap; conceptSubmitBusy?: boolean
}

export function StageReadingDesk({id, tab, open, focused, width, resizable, title, objective, line, pointerLabel, attention, exercise, board, onPageChange, notes,
  docs, source, sources, sourceReading, sessionId, isDemo, onSelectTab, onClose, onFocus, onWidth,
  onBoardReading, onSubmitConceptMap, conceptSubmitBusy}: Props) {
  const tabs = exercise ? [...readingTabs, exerciseTab] : readingTabs
  const tabsId = useId()
  const hasBoard = board.pages.some(page => page.blocks.length)
  const root = useRef<HTMLElement>(null)
  const handouts = useRef<HTMLDivElement>(null)
  const side = useRef<HTMLDivElement>(null)
  const [quote, setQuote] = useState('')
  const [region, setRegion] = useState<RegionReference>()
  const [visited, setVisited] = useState<DeskTab[]>([])
  const [dragging, setDragging] = useState(false)
  const drag = useRef<{id:number; from:number; width:number; viewport:number} | null>(null)
  const ask = useCallback((text: string) => {
    setRegion(undefined)
    setQuote(text)
    onSelectTab('side')
  }, [onSelectTab])

  useEffect(() => {
    if (open) setVisited(previous => previous.includes(tab) ? previous : [...previous, tab])
  }, [open, tab])
  useEffect(() => {
    if (open && tab === 'side' && quote) {
      const focusTarget = side.current?.querySelector('textarea') ?? side.current
      focusTarget?.focus({preventScroll:true})
    }
  }, [open, tab, quote])

  const startDrag = (event: PointerEvent<HTMLDivElement>) => {
    if (!event.isPrimary || event.button !== 0 || !root.current) return
    event.currentTarget.setPointerCapture(event.pointerId)
    const desk = root.current
    drag.current = {id:event.pointerId, from:event.clientX, width:desk.offsetWidth, viewport:desk.parentElement!.clientWidth}
    setDragging(true)
  }
  const moveDrag = (event: PointerEvent<HTMLDivElement>) => {
    const start = drag.current
    if (start?.id !== event.pointerId || Math.abs(event.clientX - start.from) < 1) return
    onWidth(deskWidthLimit((start.width + event.clientX - start.from) / start.viewport * 100))
  }
  const endDrag = () => { drag.current = null; setDragging(false) }
  const keyWidth = (event: KeyboardEvent<HTMLDivElement>) => {
    const actual = width ?? defaultWidth
    if (event.key === 'Home' || event.key === 'End') onWidth(event.key === 'Home' ? minWidth : maxWidth)
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      onWidth(deskWidthLimit(actual + (event.key === 'ArrowRight' ? 2 : -2)))
    } else return
    event.preventDefault()
  }
  const changeTab = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const offset = ['ArrowRight','ArrowDown'].includes(event.key) ? 1 : ['ArrowLeft','ArrowUp'].includes(event.key) ? -1 : 0
    if (!offset && event.key !== 'Home' && event.key !== 'End') return
    event.preventDefault()
    const next = event.key === 'Home' ? tabs[0] : event.key === 'End' ? tabs[tabs.length - 1]
      : tabs[(index + offset + tabs.length) % tabs.length]
    onSelectTab(next.id)
    document.getElementById(`${tabsId}-${next.id}-tab`)?.focus()
  }
  const hasVisited = (id: DeskTab) => (open && tab === id) || visited.includes(id)

  return <section ref={root} id={id} className="stage-reading-desk" aria-label="课堂课件" hidden={!open}
    data-resizing={dragging} data-board-reading>
    <header className="stage-desk__toolbar">
      <div className="stage-desk__tabs" role="tablist" aria-label="课件内容">
        {tabs.map(({id: tabId,label,short,icon: Icon}, index) => <button key={tabId} id={`${tabsId}-${tabId}-tab`}
          type="button" role="tab" aria-label={label} aria-selected={tab === tabId}
          tabIndex={tab === tabId ? 0 : -1} aria-controls={`${tabsId}-${tabId}`} title={label}
          onClick={() => onSelectTab(tabId)} onKeyDown={event => changeTab(event,index)}>
          {tab === tabId && <SelectionPill layoutId="stage-desk-tab"/>}
          <Icon aria-hidden="true"/><span>{short}</span>
          {tabId === 'handout' && notes.length > 0 && <small aria-label={`${notes.length} 篇`}>{notes.length}</small>}
          {tabId !== tab && (tabId === attention || tabId === 'exercise' || (tabId === 'side' && quote)) &&
            <i aria-label={tabId === 'side' ? '已有引用' : '有新内容'}/>}
        </button>)}
      </div>
      <div className="stage-desk__actions">
        <button type="button" title={focused ? '恢复陪读（Esc）' : '放大课件'}
          aria-label={focused ? '恢复陪读' : '放大课件'} aria-pressed={focused} onClick={onFocus}>
          {focused ? <Minimize2 aria-hidden="true"/> : <Maximize2 aria-hidden="true"/>}
        </button>
        <button type="button" title="收起课件" aria-label="收起课件" onClick={onClose}><X aria-hidden="true"/></button>
      </div>
    </header>
    <div id={`${tabsId}-board`} role="tabpanel" aria-labelledby={`${tabsId}-board-tab`} hidden={tab !== 'board'} className="stage-desk__board">
      {hasBoard ? <BoardReadingContext.Provider value={{onAskQuote:ask, onReadingChange:onBoardReading}}>
        <BlackboardStage pages={board.pages} activePageId={board.activePageId} onPageChange={onPageChange}
          variant="paper" onSubmitConceptMap={onSubmitConceptMap} conceptSubmitBusy={conceptSubmitBusy}
          lecture={{title, pointerLabel}}/>
      </BoardReadingContext.Provider> :
      <div className="stage-desk__lesson stage-desk__scroll" tabIndex={0}>
        <article>
          <span>本节课</span>
          <h2>{title}</h2>
          {objective && <p>{objective}</p>}
          {line && <div className="classroom-rich-text"><MarkdownText source={line}/></div>}
        </article>
      </div>}
    </div>
    <div id={`${tabsId}-source`} role="tabpanel" aria-labelledby={`${tabsId}-source-tab`} hidden={tab !== 'source'}
      className="stage-desk__scroll drawer-content" tabIndex={0}>
      {open && tab === 'source' && <SourceReader current={source} sources={sources} docs={docs} reading={sourceReading}
        onAsk={ask} onAskRegion={(selected, pageText) => {
          setQuote(selected.quoteLabel)
          setRegion({region:selected,pageText})
          onSelectTab('side')
        }}/>}
    </div>
    <div id={`${tabsId}-handout`} role="tabpanel" aria-labelledby={`${tabsId}-handout-tab`} hidden={tab !== 'handout'}
      className="stage-desk__scroll drawer-content" tabIndex={0}>
      <div className="stage-desk__notes" ref={handouts}>
        {notes.length ? notes.slice().reverse().map((note,index) => <article key={note.id} className="stage-desk__note">
          <header>{note.title} · {String(notes.length - index).padStart(2, '0')}</header><div className="classroom-rich-text"><MarkdownText source={note.text}/></div>
        </article>) : <p className="stage-desk__empty">完整推导、代码和长篇讲解会按时间收在这里，最新的讲义排在最前面。</p>}
      </div>
      {open && tab === 'handout' && <SelectionAskButton root={handouts} onAsk={ask}/>}
    </div>
    <div id={`${tabsId}-side`} ref={side} role="tabpanel" aria-labelledby={`${tabsId}-side-tab`} hidden={tab !== 'side'}
      className="stage-desk__scroll drawer-content" tabIndex={0}>
      {hasVisited('side') && <SideQuestion sessionId={sessionId} isDemo={isDemo} quote={quote} regionReference={region}
        onClearQuote={() => {setQuote(''); setRegion(undefined)}}/>}
    </div>
    {exercise && <div key={exercise.id} id={`${tabsId}-exercise`} role="tabpanel" aria-labelledby={`${tabsId}-exercise-tab`}
      hidden={tab !== 'exercise'} className="stage-desk__scroll stage-desk__exercise" tabIndex={0}>
      {exercise.card}
    </div>}
    {resizable && <div className="stage-desk__resize" role="separator" tabIndex={0}
      aria-label="调整课件宽度" aria-orientation="vertical" aria-valuemin={minWidth} aria-valuemax={maxWidth}
      aria-valuenow={Math.round(width ?? defaultWidth)} title="拖动调整课件宽度，双击恢复默认"
      onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}
      onLostPointerCapture={endDrag} onDoubleClick={() => onWidth(null)} onKeyDown={keyWidth}/>}
  </section>
}
