import {useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode} from 'react'
import {BookOpen, ClipboardCheck, EyeOff, LampDesk, Palette, ScanFace, X} from 'lucide-react'
import type {SourceDoc} from '../../app/connection'
import {useClassroomStore} from '../../app/classroomStore'
import type {SourceReading} from '../../app/SourceReader'
import {AvatarRenderer} from '../../theme/AvatarRenderer'
import {PointerOverlay} from '../../theme/PointerOverlay'
import {StagePaletteChoices, type StagePalette} from '../../theme/StagePalette'
import type {SubmitConceptMap} from '../../whiteboard/conceptBuilder'
import {GalgameDialogBox} from './GalgameDialogBox'
import {RoadmapStageRibbon, type RoadmapEntryProps} from './TeachingRoadmapPanel'
import {defaultWidth, deskWidthKey, deskWidthLimit, StageReadingDesk, stageHandouts, type CameraMode, type DeskTab} from './StageReadingDesk'
import '../../theme/galgame.css'

type GalgameStageViewProps = RoadmapEntryProps & {
  title: string; subtitle?: string; context?: string; welcome?: ReactNode
  sceneId: string; sceneName: string; status: string; connectionState: string; personaId: string; teacher: string
  palette: StagePalette; onPalette: (palette: StagePalette) => Promise<void>
  modalOpen: boolean; navOpen: boolean; hudLeft?: ReactNode; hudRight?: ReactNode
  docs: SourceDoc[]; sessionId?: string; onBoardReading: (open: boolean) => void
  sourceReading: SourceReading; startAtSource: boolean; sourceCovered: boolean; onReturnSource: () => void
  isDemo: boolean; onLog: () => void; onReplay: () => void
  voiceOn: boolean; voiceBusy: boolean; voiceRead: boolean; voiceFailed: boolean; onVoice: () => void
  onSubmitConceptMap?: SubmitConceptMap; conceptSubmitBusy?: boolean; composer?: ReactNode
  exercise?: {id: string; card: ReactNode}; practiceAction?: ReactNode; notice?: ReactNode
}

const sceneImages: Record<string, string> = {
  study_warm: '/assets/scenes/study_warm.webp',
  seminar_day: '/assets/scenes/seminar_day.webp',
}
const narrowWidth = 800

function savedDeskWidth() {
  try {
    const value = window.localStorage.getItem(deskWidthKey)
    return value && Number.isFinite(Number(value)) ? deskWidthLimit(Number(value)) : null
  } catch { return null }
}

export function GalgameStageView({
  title, subtitle, context, welcome, palette, onPalette, sceneId, sceneName, status, connectionState, personaId, teacher,
  modalOpen, navOpen, hudLeft, hudRight, docs, sourceReading, startAtSource, sourceCovered, onReturnSource, sessionId, onBoardReading, isDemo, onLog, onReplay,
  voiceOn, voiceBusy, voiceRead, voiceFailed, onVoice, onSubmitConceptMap, conceptSubmitBusy,
  composer, exercise, practiceAction, notice, blueprint, section, stageIndex, onRoadmap,
}: GalgameStageViewProps) {
  const titleId = useId()
  const deskId = useId()
  const stage = useRef<HTMLElement>(null)
  const deskToggle = useRef<HTMLButtonElement>(null)
  const soloToggle = useRef<HTMLButtonElement>(null)
  const soloRestore = useRef<HTMLButtonElement>(null)
  const [desk, setDesk] = useState({open:true, focused:false, tab:(startAtSource ? 'source' : 'board') as DeskTab})
  const previousTab = useRef<DeskTab>('board')
  const handoutSelected = useRef(false)
  const exerciseOpen = desk.open && desk.tab === 'exercise' && !!exercise
  const [silentSpeech, setSilentSpeech] = useState(false)
  const paletteToggle = useRef<HTMLButtonElement>(null)
  const [picking, setPicking] = useState(false)
  const [savingPalette, setSavingPalette] = useState(false)
  const [paletteError, setPaletteError] = useState(false)
  const choosePalette = async (value: StagePalette) => {
    setSavingPalette(true)
    setPaletteError(false)
    try { await onPalette(value) }
    catch { setPaletteError(true) }
    finally { setSavingPalette(false) }
  }
  const [near, setNear] = useState(true)
  const [solo, setSolo] = useState(false)
  const [attention, setAttention] = useState<DeskTab>()
  const [narrow, setNarrow] = useState(() => window.innerWidth < narrowWidth)
  const [width, setWidth] = useState(savedDeskWidth)
  const {board, source, sources, directive: {emotion, pose, pointer}} = useClassroomStore(state => state.stage)
  const selectPage = useClassroomStore(state => state.selectPage)
  const log = useClassroomStore(state => state.log)
  const running = useClassroomStore(state => state.running)
  const at = useClassroomStore(state => state.at)
  const beat = useClassroomStore(state => state.beats[state.at])
  const currentStage = blueprint?.stages[section?.stage_index ?? stageIndex ?? 0]
  const notes = useMemo(() => stageHandouts(log, board), [log, board])
  const lastNote = notes.at(-1)?.id
  const cues = useRef<{source: typeof source; pages: typeof board.pages; note?: string} | undefined>(
    startAtSource ? {source, pages:board.pages, note:lastNote} : undefined)
  const background = sceneImages[sceneId]
  const listening = beat?.role === 'user'
  const pointing = !listening && (!!pointer || emotion === 'point_board' || ['point', 'pointing', 'point_board'].includes(pose))
  const camera: CameraMode = solo || !desk.open ? 'talk' : desk.focused ? 'reading-focus' : desk.tab === 'source' ? 'reading' : 'lecture'
  const presentation = welcome ? 'welcome' : narrow && !solo ? 'board' : 'standing'
  const showDesk = !solo && desk.open
  const canFrame = personaId === 'zhipu_xiaoz' && !narrow && !desk.focused
  const closeup = canFrame && near && !solo
  useLayoutEffect(() => {
    sourceReading.stageOpen = !welcome && showDesk && desk.tab === 'source' && !sourceCovered
    return () => { sourceReading.stageOpen = false }
  }, [sourceReading, welcome, showDesk, desk.tab, sourceCovered])
  const setTab = useCallback((tab: DeskTab) => {
    setDesk(previous => ({...previous, open:true, tab}))
    setAttention(value => value === tab ? undefined : value)
  }, [])
  const closeDesk = useCallback(() => {
    setDesk(previous => ({...previous, open:false, focused:false}))
    window.requestAnimationFrame(() => deskToggle.current?.focus())
  }, [])
  const selectTab = useCallback((tab: DeskTab) => {
    handoutSelected.current = tab === 'handout'
    if (tab === 'source' && sourceCovered) onReturnSource()
    setTab(tab)
  }, [onReturnSource, sourceCovered, setTab])
  const toggleFocus = () => setDesk(previous => ({...previous, focused:!previous.focused}))
  const toggleSolo = useCallback(() => setSolo(previous => !previous), [])

  useEffect(() => {
    try {
      if (width === null) window.localStorage.removeItem(deskWidthKey)
      else window.localStorage.setItem(deskWidthKey, String(width))
    } catch { /* The current desk width still applies with storage disabled. */ }
  }, [width])
  useLayoutEffect(() => {
    const element = stage.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => setNarrow(entry.contentRect.width < narrowWidth))
    observer.observe(element)
    return () => observer.disconnect()
  }, [!!welcome])

  useEffect(() => {
    if (desk.tab === 'exercise') {
      if (!exercise) setDesk(previous => ({...previous, tab:previousTab.current}))
    } else previousTab.current = desk.tab
  }, [desk.tab, exercise?.id])

  useEffect(() => {
    const previous = cues.current
    const hasBoard = board.pages.some(page => page.blocks.length)
    const boardChanged = previous?.pages !== board.pages && hasBoard
    const cited = source && previous?.source !== source
    const finishedNote = !running && lastNote && previous?.note !== lastNote
    cues.current = {source, pages:board.pages, note:running ? previous?.note : lastNote}
    if (welcome) return
    const tab = boardChanged ? 'board' : cited ? 'source' : finishedNote ? 'handout' : undefined
    if (!tab) return
    // A transcript can load before its board. Only replace an automatically opened handout.
    const autoHandout = desk.tab === 'handout' && !handoutSelected.current
    const following = desk.tab === 'board' || (autoHandout && boardChanged)
    if (!following || solo || !desk.open || desk.focused || modalOpen || navOpen || (hasBoard && tab !== 'board')) {
      if (tab !== desk.tab || solo || !desk.open) setAttention(tab)
      return
    }
    handoutSelected.current = false
    setTab(tab)
  }, [source, board.pages, lastNote, running, !!welcome, solo, desk.open, desk.tab, desk.focused, modalOpen, navOpen, setTab])

  useEffect(() => {
    if (welcome) return
    if (solo) soloRestore.current?.focus({preventScroll:true})
    const key = (event: KeyboardEvent) => {
      if (event.repeat || event.defaultPrevented || event.isComposing || event.ctrlKey || event.altKey || event.metaKey ||
          modalOpen || navOpen || document.querySelector('dialog[open], [popover]:popover-open')) return
      if (event.key.toLowerCase() === 'h') {
        if (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable]')) return
        event.preventDefault()
        setPicking(false)
        toggleSolo()
        if (solo) window.requestAnimationFrame(() => soloToggle.current?.focus())
      } else if (event.key === 'Escape') {
        if (solo) { setSolo(false); window.requestAnimationFrame(() => soloToggle.current?.focus()) }
        else if (picking) {
          setPicking(false)
          paletteToggle.current?.focus()
        }
        else if (exerciseOpen) setTab(previousTab.current)
        else if (desk.focused) setDesk(previous => ({...previous, focused:false}))
        else if (desk.open) closeDesk()
        else return
        event.preventDefault()
      }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [!!welcome, solo, desk.focused, desk.open, modalOpen, navOpen, picking, exerciseOpen, closeDesk, toggleSolo, setTab])

  const backdrop = background && <div className="galgame-stage__backdrop" aria-hidden="true" style={{backgroundImage:`url("${background}")`}}/>
  if (welcome) return <section aria-labelledby={titleId} className="galgame-stage" data-setting={background ? 'illustrated' : 'clean'}
    data-cast={!!personaId} data-presentation="welcome">
    {backdrop}
    <div className="galgame-stage__frame">
      <header className="galgame-stage__heading"><div className="galgame-stage__title">
        {context && <div className="galgame-stage__context">{context}</div>}<h1 id={titleId}>{title}</h1>{subtitle && <p>{subtitle}</p>}
      </div><div className="galgame-stage__location"><LampDesk aria-hidden="true"/><span>{sceneName}</span></div></header>
      <div className="galgame-stage__set" data-cast={!!personaId}>
        <div className="galgame-stage__board">{welcome}</div>
        {personaId && <div className="galgame-stage__cast"><AvatarRenderer personaId={personaId}/></div>}
      </div>{notice}
    </div>
  </section>

  return <section ref={stage} aria-labelledby={titleId} className="galgame-stage vn-stage"
    data-scene={sceneId} data-scene-tone={sceneId === 'study_warm' ? 'evening' : 'daylight'}
    data-setting={background ? 'illustrated' : 'clean'} data-cast={!!personaId} data-presentation={presentation}
    data-palette={palette} data-camera={camera} data-solo={solo} data-board-expanded={desk.focused}
    style={{'--vn-user-width':`${width ?? defaultWidth}%`} as CSSProperties}>
    {backdrop}
    <h1 className="vn-stage__title" id={titleId}>{title}</h1>
    {!solo && <header className="vn-hud" aria-label="舞台控制">
      <div className="vn-hud__group vn-hud__group--left">
        {hudLeft}
        <div className="vn-hud__course" title={subtitle ? `${title} · ${subtitle}` : title}>
          <span>{title}</span><RoadmapStageRibbon compact blueprint={blueprint} section={section} stageIndex={stageIndex} onRoadmap={onRoadmap}/>
        </div>
        {(connectionState === 'demo' || connectionState === 'connecting' || connectionState === 'offline' || connectionState === 'mock') &&
          <span className="vn-hud__state" data-state={connectionState} title={status} role="status"><i aria-hidden="true"/>{status}</span>}
      </div>
      <div className="vn-hud__group vn-hud__group--right" onBlur={event => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setPicking(false)
      }}>
        {!picking && <>
          <button type="button" ref={deskToggle} className="vn-hud__button vn-hud__desk" aria-label={desk.open ? '收起课件' : '展开课件'}
            title={desk.open ? '收起课件' : '展开课件'} aria-expanded={desk.open} aria-controls={deskId}
            onClick={() => desk.open ? closeDesk() : selectTab(attention ?? desk.tab)}>
            <BookOpen aria-hidden="true"/><span>课件</span>{!desk.open && attention && <i className="vn-hud__attention" aria-label="有新课堂内容"/>}
          </button>
          {canFrame && <button type="button" className="vn-hud__button vn-hud__shot" aria-pressed={near}
            aria-label="小Z半身近景" title={near ? '切换至全身远景' : '切换至半身近景'} onClick={() => setNear(value => !value)}>
            <ScanFace aria-hidden="true"/>
          </button>}
        </>}
        <button type="button" className="vn-hud__button" ref={paletteToggle} aria-expanded={picking}
          title={picking ? '关闭配色' : '课堂配色'} aria-label={picking ? '关闭配色' : '课堂配色'}
          onClick={() => setPicking(value => !value)}>
          {picking ? <X aria-hidden="true"/> : <Palette aria-hidden="true"/>}
        </button>
        {picking ? <StagePaletteChoices value={palette} onChange={choosePalette} busy={savingPalette}/> : <>
          {hudRight}
          <button type="button" className="vn-hud__button" ref={soloToggle} aria-label="纯享隐藏界面" title="纯享隐藏界面（H）"
            aria-keyshortcuts="H" onClick={toggleSolo}><EyeOff aria-hidden="true"/></button>
          <span className="vn-hud__scene"><LampDesk aria-hidden="true"/>{sceneName}</span>
        </>}
      </div>
    </header>}
    {personaId && (!narrow || solo) && <div className="vn-stage__cast">
      <AvatarRenderer personaId={personaId} emotion={emotion} pose={listening ? 'idle' : pose} closeup={closeup} speaking={silentSpeech && !listening} listening={listening}
        beat={beat ? at : undefined} question={!!beat && /[?？][”」』）)]?\s*$/.test(beat.text)}
        pointing={pointing && showDesk && desk.tab === 'board'}/>
    </div>}
    <StageReadingDesk id={deskId} tab={sourceCovered && desk.tab === 'source' ? 'board' : desk.tab} open={showDesk} focused={desk.focused} width={width}
      resizable={showDesk && !!personaId && !desk.focused && !narrow} onWidth={setWidth} onClose={closeDesk} onFocus={toggleFocus} onSelectTab={selectTab}
      title={section?.stage_title || currentStage?.title || title} objective={currentStage?.objective}
      line={beat?.role === 'assistant' ? beat.text : undefined} exercise={exercise} attention={attention}
      pointerLabel={pointing ? pointer?.label : undefined} board={board} onPageChange={selectPage} notes={notes} docs={docs} source={source} sources={sources}
      sourceReading={sourceReading}
      sessionId={sessionId} isDemo={isDemo} onSubmitConceptMap={onSubmitConceptMap} conceptSubmitBusy={conceptSubmitBusy}
      onBoardReading={onBoardReading}/>
    <div className="galgame-stage__dock vn-stage__dock" hidden={solo}>
      {paletteError && <p className="inline-alert" role="alert">配色未保存，请检查课堂连接后重试。</p>}
      {notice && <div className="galgame-stage__notice">{notice}</div>}
      <GalgameDialogBox onSilentSpeech={setSilentSpeech} teacher={teacher} pointing={pointing && desk.tab === 'board'} modalOpen={modalOpen || navOpen || exerciseOpen || solo}
        portrait={narrow && personaId ? <AvatarRenderer compact personaId={personaId}/> : undefined}
        onLog={onLog} onReplay={onReplay} isDemo={isDemo} voiceOn={voiceOn} voiceBusy={voiceBusy} voiceRead={voiceRead}
        voiceFailed={voiceFailed} onVoice={onVoice}/>
      {(composer || (exercise && !desk.open) || practiceAction) && <div className="galgame-stage__response">
        {composer && <div className="galgame-stage__composer">{composer}</div>}
        <div className="galgame-stage__response-actions">
          {practiceAction}
          {exercise && !desk.open && <button type="button" className="button galgame-stage__exercise-trigger"
            onClick={() => setTab('exercise')}><ClipboardCheck aria-hidden="true"/>课堂练习</button>}
        </div>
      </div>}
    </div>
    {solo && <button type="button" className="vn-stage__solo-restore" ref={soloRestore} aria-label="恢复舞台界面"
      title="点击或按 H 恢复舞台界面" onClick={() => {setSolo(false); window.requestAnimationFrame(() => soloToggle.current?.focus())}}/>}
    {showDesk && desk.tab === 'board' && !listening && !modalOpen && !navOpen && !exerciseOpen &&
      <PointerOverlay pointer={pointer} personaId={personaId} onStage spriteVisible={!narrow} paper/>}
  </section>
}
