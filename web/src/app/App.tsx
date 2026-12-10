import {useCallback, useEffect, useLayoutEffect, useRef, useState} from 'react'
import {BookOpen, Clapperboard, Clock3, Columns2, FlaskConical, MessageSquareText, PanelLeftClose,
  PanelLeftOpen, PanelRight, Plus, Settings2, Shapes, ClipboardCheck, FolderOpen, Palette, SlidersHorizontal, X} from 'lucide-react'
import {CommandApprovalModal, WorkspaceModal} from '../addons/CommandApprovalModal'
import {PersonaWorkshopModal} from '../addons/PersonaWorkshopModal'
import {ClassroomStart} from '../components/classroom/ClassroomStart'
import {ClassSetup} from '../components/classroom/ClassSetup'
import {GalgameStageView} from '../components/classroom/GalgameStageView'
import {ClassroomActionsContext, ClassroomTimingContext, defaultClassroomTiming} from '../components/classroom/GalgameDialogBox'
import {LessonSummaryCard} from '../components/classroom/LessonSummaryCard'
import {useClassroomSound, useDictation} from './useClassroomSound'
import {Composer, InteractionCard, StudioView, ClassroomControls} from '../components/classroom/StudioView'
import {RightDrawer, type DrawerTab} from '../components/classroom/RightDrawer'
import {MemoryCenter} from '../dashboard/MemoryCenter'
import {SettingsDialog, type DashboardSettings, type DashboardSettingsPatch, type SettingsTab} from '../dashboard/SettingsDialog'
import {ReviewQueue} from '../review/ReviewQueue'
import {BoardReadingContext} from '../whiteboard/MarkdownDocBlock'
import {enterRoom, useClassroomStore} from './classroomStore'
import {Modal} from './dialog'
import {abortTurn, catalog, getDoc, getView, mockMode, readSSE, request, submit, type SourceDoc} from './connection'
import {demoCatalog, demoPersonaId, type Catalog, type ClassroomEvent, type LiveView, type ControlMode} from './protocol'
import demoEvents from './paperLesson.json'
import './wave-classroom.css'

const demoTitle = '读懂缩放点积注意力'
const demoDoc: SourceDoc = {doc_id:'doc_attention_2017', title:'Attention Is All You Need',
  tier:'tier1', source_url:'https://arxiv.org/abs/1706.03762',
  chunks:[{anchor_id:'doc_attention_2017#p4:c2', page:4,
    text:'We suspect that for large values of dₖ, the dot products grow large in magnitude, pushing the softmax function into regions where it has extremely small gradients.'}]}
function replayNotation(event: ClassroomEvent): ClassroomEvent {
  if (event.type !== 'whiteboard_patch') return event
  const block = event.payload.block as {element_id?: string; data?: {markdown?: string}} | undefined
  if (block?.element_id !== 'attention-transfer' || !block.data?.markdown) return event
  const notation = '\n\n$$\n\\mathrm{softmax}(s)_i = \\frac{e^{s_i}}{\\sum_j e^{s_j}}\n$$'
  return {...event, payload:{...event.payload, block:{...block,
    data:{...block.data, markdown:block.data.markdown + notation}}}}
}
const cleanScene = {id:'clean_white', name:'极简纯白', description:'只保留老师、黑板和对话。'}
const defaultSettings: DashboardSettings = {theme:'light', font_scale:1, default_persona_id:demoPersonaId,
  default_view_mode:'stage', ...defaultClassroomTiming,
  tts_enabled:false, sfx_enabled:false, white_noise:false, speech_muted:false, speech_volume:0.8,
  has_minimax_api_key:false, minimax_group_id:'', minimax_base_url:'https://api.minimaxi.com',
  minimax_tts_model:'speech-2.8-turbo', minimax_voice_id:'', minimax_persona_voice_ids:{}, llm_strong_model:'',
  default_scene_id:cleanScene.id, llm_model:'', llm_cheap_model:'', llm_vision_model:'', llm_base_url:'',
  lh_anthropic_max_tokens:2048, has_llm_api_key:false, has_anthropic_api_key:false, fake_provider:false}
const classroomSoundEnabled = (value: DashboardSettings) =>
  (value.tts_enabled && !value.speech_muted && value.speech_volume > 0) || value.sfx_enabled || value.white_noise
const errorText = (err: unknown) => err instanceof Error ? err.message : '请求失败'
const logsOf = (view: LiveView | null) => view?.messages.map(message => ({
  id:message.message_id, role:message.role, content:message.content,
})) ?? []
const navItems = [
  {id:'classroom', label:'课堂', icon:MessageSquareText},
  {id:'memory', label:'记忆中心', icon:Shapes},
  {id:'review', label:'到期复习', icon:Clock3},
] as const
type View = typeof navItems[number]['id']

export default function App() {
  const room = useClassroomStore()
  const [view, setView] = useState<View>('classroom')
  const [collapsed, setCollapsed] = useState(false)
  const [stageNavOpen, setStageNavOpen] = useState(false)
  const [people, setPeople] = useState<Catalog | null>(null)
  const [localSettings, setLocalSettings] = useState(false)
  const [settings, setSettings] = useState<DashboardSettings>(defaultSettings)
  const [demoStyle, setDemoStyle] = useState<DashboardSettingsPatch>({})
  const [demo, setDemo] = useState(() => {
    const params = new URLSearchParams(location.search)
    return params.has('demo') || (mockMode && !params.has('session'))
  })
  const [live, setLive] = useState<LiveView | null>(null)
  const [latest, setLatest] = useState<LiveView|null>(null)
  const [mode, setMode] = useState<ControlMode>('guided')
  const [evidenceTarget, setEvidenceTarget] = useState<{messageId:string}>()
  const [settingsTab, setSettingsTab] = useState<SettingsTab>('appearance')
  const [sessionScene, setSessionScene] = useState<string | null>(null)
  const [docs, setDocs] = useState<SourceDoc[]>([])
  const [drawer, setDrawer] = useState<DrawerTab | null>(null)
  const [quote, setQuote] = useState('')
  const [boardReading, setBoardReading] = useState(false)
  const [boardExpanded, setBoardExpanded] = useState(false)
  const [modal, setModal] = useState<'settings'|'setup'|'summary'|'workshop'|'workspace'|'lesson-options'|null>(null)
  const lessonOptionsTrigger = useRef<HTMLButtonElement>(null)
  const [approvalNotice,setApprovalNotice] = useState(0)
  const [approvalOpen,setApprovalOpen] = useState(false)
  const [warning, setWarning] = useState('')
  const [connecting, setConnecting] = useState(false)
  const [sending, setSending] = useState(false)
  const [draft, setDraft] = useState('')
  const [replayVersion, setReplayVersion] = useState(0)
  const [connectVersion, setConnectVersion] = useState(0)
  const hasChosenLayout = useRef(false)
  const generation = useRef(0)
  const pendingTurn = useRef(false)
  const liveId = demo ? undefined : live?.session.session_id
  const learnerId = live?.session.learner_id || 'default_learner'
  const active = demo || !!live
  const appearance = demo ? {...settings, ...demoStyle} : settings
  const available = people ?? demoCatalog
  const scenes = [cleanScene, ...available.scenes.filter(item => item.id !== cleanScene.id)]
  const persona = (demo ? null : live?.session.persona_id) || appearance.default_persona_id
  const teacher = available.personas.find(item => item.id === persona)?.name ?? '老师'
  const scene = (demo ? null : sessionScene) || appearance.default_scene_id
  const sceneName = scenes.find(item => item.id === scene)?.name ?? cleanScene.name
  const title = demo ? demoTitle : live?.session.topic ?? '我的课堂'
  const current = room[room.layout]
  const subtitle = demo ? demoDoc.title : current.section?.stage_title ?? '互动研习'
  const stage = room.layout === 'stage'
  const immersive = view === 'classroom' && active && stage
  const navCollapsed = immersive ? !stageNavOpen : collapsed
  const currentDocs = demo ? [demoDoc] : docs
  const snapshot = latest?.session.session_id === liveId ? latest : live
  const practice = !demo && snapshot?.session.kind === 'practice'
  const lastStage = !!snapshot?.blueprint?.stages.length &&
    (snapshot.session.current_stage_id === snapshot.blueprint.stages.at(-1)?.stage_id || current.section?.stage_title === snapshot.blueprint.stages.at(-1)?.title)
  const speech = useDictation(view === 'classroom' && !modal && !drawer ? liveId ?? null : null,
    text => setDraft(previous => previous ? previous + ' ' + text : text), setWarning)
  const sound = useClassroomSound(appearance, demo ? 'demo:'+replayVersion : liveId ?? '', persona,
    view === 'classroom' && active, !!modal || approvalOpen || !!drawer || boardReading || !!speech?.listening)
  const notice = warning || room.error || sound.error
  const {unlock:unlockAudio, armed:audioArmed} = sound
  const soundPreferences = useRef(appearance)
  soundPreferences.current = appearance

  const loadLive = useCallback(async (id: string, initialScene?: string, fromGesture = false, signal?: AbortSignal) => {
    if (fromGesture && (navigator.userActivation?.isActive ?? true) && classroomSoundEnabled(soundPreferences.current)) unlockAudio()
    const ticket = ++generation.current
    const routeAtRequest = location.search
    const nextView = await getView(id, signal)
    if (signal?.aborted || ticket !== generation.current || location.search !== routeAtRequest) return false
    pendingTurn.current = false
    setSending(false)
    setDraft('')
    setWarning('')
    setQuote('')
    setDocs([])
    setLatest(nextView)
    setMode(nextView.session.control_mode ?? 'guided')
    setEvidenceTarget(undefined)
    setDrawer(null)
    setModal(null)
    setLive(nextView)
    setSessionScene(initialScene ?? nextView.session.scene_id ?? null)
    setDemo(false)
    setView('classroom')
    const url = new URL(location.href)
    url.searchParams.delete('demo')
    url.searchParams.set('session', id)
    history.replaceState(null, '', url)
    return true
  }, [unlockAudio])

  useLayoutEffect(() => {
    useClassroomStore.getState().mode(defaultSettings.default_view_mode)
  }, [])
  useEffect(() => {
    let active = true
    void catalog().then(result => {if (active) setPeople(result)})
      .catch(() => { /* The offline classroom uses the bundled catalog. */ })
    void request<DashboardSettings>('/api/settings').then(result => {
      if (!active) return
      const saved = {...defaultSettings, ...result}
      setSettings(saved)
      setLocalSettings(true)
      if (!hasChosenLayout.current) useClassroomStore.getState().mode(saved.default_view_mode)
    })
      .catch(() => { /* Offline replay uses the shipped appearance. */ })
    const params = new URLSearchParams(location.search)
    const session = params.get('session')
    if (session && !params.has('demo')) void loadLive(session).catch(err => {if (active) setWarning(errorText(err))})
    return () => { active = false; generation.current++ }
  }, [loadLive])

  useEffect(() => {
    document.documentElement.dataset.theme = appearance.theme
    document.documentElement.style.setProperty('--font-scale', String(appearance.font_scale))
  }, [appearance.theme, appearance.font_scale])

  // Reset beats before render-driven audio sees a new session with the previous session’s text.
  useLayoutEffect(() => {
    enterRoom(demo ? [] : logsOf(live))
    setConnecting(false)
    setQuote('')
  }, [demo, live, replayVersion])

  useEffect(() => {
    if (!demo) return
    const abort = new AbortController()
    const store = useClassroomStore.getState()
    const accept = (event: ClassroomEvent) => store.accept(replayNotation(event))
    void readSSE('/api/mock/stream?delay_ms=0', abort.signal, accept).catch(() => {
      if (!abort.signal.aborted) (demoEvents as ClassroomEvent[]).forEach(accept)
    })
    return () => abort.abort()
  }, [demo, live, replayVersion])

  useEffect(() => {
    if (demo || !live) return
    const controller = new AbortController()
    const sessionId = live.session.session_id
    const path = '/api/sessions/' + encodeURIComponent(sessionId)
    const historicalTurns = new Set(live.messages.map(message => message.turn_id).filter(Boolean))
    const store = useClassroomStore.getState()
    const knownDocuments = new Set(live.session.source_doc_ids)
    const requestedDocuments = new Set<string>()
    let sourceRefreshTimer: number | undefined

    function syncDocuments(ids: string[], silent = false) {
      for (const id of ids) {
        knownDocuments.add(id)
        if (requestedDocuments.has(id)) continue
        requestedDocuments.add(id)
        void getDoc(id).then(doc => {
          if (controller.signal.aborted) return
          setDocs(previous => {
            if (previous.some(item => item.doc_id === id)) return previous
            const knownOrder = [...knownDocuments]
            return [...previous, doc].sort((first, second) => knownOrder.indexOf(first.doc_id) - knownOrder.indexOf(second.doc_id))
          })
        }).catch(err => {
          requestedDocuments.delete(id)
          if (!silent && !controller.signal.aborted) setWarning('部分课程资料未能加载：' + errorText(err))
        })
      }
    }

    function refreshBoundDocuments() {
      // A document citation and the corresponding tool completion often arrive together.
      if (sourceRefreshTimer !== undefined) return
      sourceRefreshTimer = window.setTimeout(() => {
        sourceRefreshTimer = undefined
        void getView(sessionId, controller.signal).then(updated => {
          if (!controller.signal.aborted) syncDocuments(updated.session.source_doc_ids, true)
        }).catch(() => { /* The terminal event also refreshes the bound documents. */ })
      }, 60)
    }

    async function connect() {
      let failures = 0
      while (!controller.signal.aborted) {
        const afterSeq = useClassroomStore.getState().lastSeq
        try {
          setConnecting(true)
          await readSSE(path + '/stream?stop_on_terminal=false&after_seq=' + afterSeq, controller.signal, event => {
            setConnecting(false)
            if (event.seq <= useClassroomStore.getState().lastSeq || event.visibility === 'internal') return
            store.accept(event)
            if (event.type === 'tool_progress' && event.payload.status === 'done' &&
                (event.payload.tool_name === 'download_paper_pdf' || event.payload.tool_name === 'fetch_url')) {
              refreshBoundDocuments()
            }
            if (event.type === 'source_highlight' && !knownDocuments.has(event.payload.doc_id)) {
              knownDocuments.add(event.payload.doc_id)
              refreshBoundDocuments()
            }
            if (event.type === 'command_approval_request') setApprovalNotice(event.seq)
            if (event.type === 'run_started') setWarning('')
            if ((event.type === 'run_finished' || event.type === 'run_error') && historicalTurns.has(event.turn_id ?? undefined)) {
              store.settle()
              useClassroomStore.setState({skip:false})
            } else if (event.type === 'run_finished') {
              window.clearTimeout(sourceRefreshTimer)
              sourceRefreshTimer = undefined
              void getView(sessionId, controller.signal).then(updated => {
                if (controller.signal.aborted) return
                setLatest(updated)
                if (!useClassroomStore.getState().running && !pendingTurn.current) {
                  useClassroomStore.setState({log:logsOf(updated)})
                }
                syncDocuments(updated.session.source_doc_ids)
              }).catch(err => {
                if (!controller.signal.aborted) setWarning('课堂记录未能更新：' + errorText(err))
              })
            }
          }, () => setConnecting(false))
          if (!controller.signal.aborted) throw Error('教学服务已断开')
        } catch (err) {
          if (controller.signal.aborted) return
          failures = useClassroomStore.getState().lastSeq > afterSeq ? 1 : failures + 1
          if (failures >= 3) {setConnecting(false); setWarning(errorText(err)); return}
          setWarning('连接中断，正在接续课堂…')
          await new Promise(resolve => setTimeout(resolve, 600 * failures))
        }
      }
    }
    syncDocuments(live.session.source_doc_ids)
    void connect()
    return () => {
      controller.abort()
      window.clearTimeout(sourceRefreshTimer)
    }
  }, [demo, live, connectVersion])

  useEffect(() => {
    if (!drawer || modal) return
    const close = (event: KeyboardEvent) => {if (event.key === 'Escape') setDrawer(null)}
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [drawer, modal])

  useEffect(() => {
    if (!immersive || !boardExpanded || modal || drawer || approvalOpen || boardReading) return
    const close = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.repeat || event.defaultPrevented || event.isComposing
        || document.querySelector('dialog[open], [popover]:popover-open')) return
      setBoardExpanded(false)
    }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [immersive, boardExpanded, modal, drawer, approvalOpen, boardReading])

  const soundEnabled = classroomSoundEnabled(appearance)
  useEffect(() => {
    if (audioArmed || !soundEnabled) return
    const unlock = () => unlockAudio()
    document.addEventListener('pointerup', unlock)
    document.addEventListener('keydown', unlock)
    return () => {
      document.removeEventListener('pointerup', unlock)
      document.removeEventListener('keydown', unlock)
    }
  }, [audioArmed, soundEnabled, unlockAudio])

  function watchDemo() {
    if (soundEnabled) unlockAudio()
    const url = new URL(location.href)
    url.searchParams.set('demo', '1')
    history.replaceState(null, '', url)
    setDemo(true)
    setWarning('')
    setView('classroom')
    hasChosenLayout.current = true
    room.mode(demoStyle.default_view_mode ?? settings.default_view_mode)
  }

  function leaveDemo() {
    const url = new URL(location.href)
    url.searchParams.delete('demo')
    history.replaceState(null, '', url)
    setDemo(false)
    setView('classroom')
    hasChosenLayout.current = true
    room.mode(settings.default_view_mode)
    const session = url.searchParams.get('session')
    if (session && session !== live?.session.session_id) {
      void loadLive(session).catch(err => setWarning(errorText(err)))
    }
  }

  function selectLayout(layout: 'studio'|'stage') {
    if (layout === 'stage' && soundEnabled) unlockAudio()
    hasChosenLayout.current = true
    room.mode(layout)
    setView('classroom')
  }

  async function enterCourse(id: string, kind: 'teaching'|'practice' = 'teaching') {
    const opened = await loadLive(id, undefined, true)
    if (opened && kind === 'practice') {
      hasChosenLayout.current = true
      room.mode('stage')
    }
  }

  function showEvidence(messageId: string) {
    setModal(null)
    setDrawer(null)
    selectLayout('studio')
    setEvidenceTarget({messageId})
  }

  async function stopGeneration() {
    if (!liveId) return
    try { await abortTurn(liveId) }
    catch (err) { setWarning(errorText(err)) }
  }

  function openSetup() {
    if (soundEnabled) unlockAudio()
    setModal('setup')
  }

  function showAudioSettings() {
    setSettingsTab('audio')
    setModal('settings')
  }

  async function saveSettings(patch: DashboardSettingsPatch) {
    const speechChanged = Object.keys(patch).some(key => key.startsWith('minimax_') ||
      key === 'clear_minimax_api_key' || key === 'tts_enabled' || key === 'speech_muted' || key === 'speech_volume')
    const applyLayout = (layout: DashboardSettings['default_view_mode']) => {
      hasChosenLayout.current = true
      room.mode(layout)
    }
    if (demo) {
      const presentation: DashboardSettingsPatch = {}
      const servicePatch = {...patch}
      for (const name of ['theme','font_scale','default_persona_id','default_scene_id','default_view_mode','typewriter_speed','auto_advance_speed'] as const) {
        if (name in patch) Object.assign(presentation, {[name]:patch[name]})
        delete servicePatch[name]
      }
      if (localSettings && Object.keys(servicePatch).length) {
        const saved=await request<DashboardSettings>('/api/settings', {method:'PATCH', body:JSON.stringify(servicePatch)})
        setSettings({...defaultSettings,...saved})
      }
      if (speechChanged) sound.reset()
      setDemoStyle(previous => ({...previous, ...(!localSettings ? patch : presentation)}))
      if (patch.default_view_mode) applyLayout(patch.default_view_mode)
      return
    }
    const saved = await request<DashboardSettings>('/api/settings', {method:'PATCH', body:JSON.stringify(patch)})
    if (speechChanged) sound.reset()
    setSettings({...defaultSettings,...saved})
    if (patch.default_view_mode) applyLayout(saved.default_view_mode)
    if (patch.default_scene_id) setSessionScene(null)
  }

  async function send(message: string) {
    if (!liveId || pendingTurn.current || useClassroomStore.getState().running) return false
    const ticket = generation.current
    const optimisticId = crypto.randomUUID()
    pendingTurn.current = true
    setSending(true)
    setWarning('')
    useClassroomStore.getState().user(message, optimisticId)
    try { await submit(liveId, message); return true }
    catch (err) {
      if (ticket === generation.current) {
        useClassroomStore.setState(state => ({log:state.log.filter(entry => entry.id !== optimisticId)}))
        setWarning(errorText(err))
      }
      return false
    } finally {
      if (ticket === generation.current) { pendingTurn.current = false; setSending(false) }
    }
  }

  const connectionState = demo ? 'demo' : connecting ? 'connecting' : room.running ? 'running' :
    settings.fake_provider ? 'mock' : people ? 'idle' : 'offline'
  const status = {
    demo:'示范回放', connecting:'连接中', running:'老师正在回复',
    mock:'模拟模型', idle:'本机服务', offline:'未连接',
  }[connectionState]
  const busy = sending || room.running
  const problem = practice ? snapshot?.problem : null
  const visibleCard = practice
    ? problem && {card_id:problem.problem_id, card_kind:'practice_task', title:'变式练习', prompt:problem.prompt}
    : current.card?.card_kind === 'learning_contract' && room.learningContract?.submitted ? null : current.card
  const milestone = snapshot?.course_plan?.milestones.find(item => item.lesson_index === snapshot.blueprint?.lesson_index)
  const lessonEnded = milestone?.status === 'completed' || milestone?.status === 'skipped'
  const pendingStageCard = stage && room.studio.card && room.studio.card.card_kind !== 'learning_contract'
  const canContinue = Boolean(liveId && !demo && !practice && !busy && !connecting && !visibleCard && !pendingStageCard && !lessonEnded)
  const onContinue = canContinue ? () => { void send('请继续讲下一部分。') } : undefined
  const onMoreExample = canContinue ? () => { void send('请针对刚才这一点举一个具体例子。') } : undefined
  const practiceAction = practice && !visibleCard && !busy && <button className="button" onClick={()=>void send('请出下一道变式题。')}>继续练一道</button>
  const card = visibleCard ? <InteractionCard key={visibleCard.card_id ?? visibleCard.title}
    card={visibleCard} busy={busy} isDemo={demo} onAnswer={send}/> : practiceAction
  const prompt = liveId ? <Composer key={liveId} busy={busy} draft={draft} onDraft={setDraft} onSend={send}
    speech={speech} generating={room.running} onAbort={()=>void stopGeneration()}/> : null
  const controls = liveId && !practice ? <div className="lesson-actions">
    <ClassroomControls key={liveId} sessionId={liveId} mode={mode} busy={busy} onModeChange={setMode} onSend={send}/>
    <button type="button" className="button" onClick={()=>setModal('workspace')}><FolderOpen/>课程目录</button>
    <button type="button" className="button" disabled={busy} onClick={()=>setModal('summary')}><ClipboardCheck/>课后总结</button>
  </div> : undefined
  const conceptSubmit = liveId && !practice ? send : undefined
  const askQuote = useCallback((text:string)=>{setQuote(text);setDrawer('side')}, [])
  const diff = !demo && !practice && snapshot?.blueprint?.adaptation_diff
  const adjustments = diff && diff.length>0 ? <section className="lesson-adjustments" aria-label="本课调整"><strong>本课调整</strong>
    <ul>{diff.map((line,index)=><li key={index}>{line}</li>)}</ul></section> : null
  const contract = room.learningContract?.card
  const showLessonOptions = view === 'classroom' && stage && Boolean(controls || adjustments || contract)
  const closeLessonOptions = () => {
    setModal(null)
    window.requestAnimationFrame(() => lessonOptionsTrigger.current?.focus())
  }
  const fakeWarning = !demo && settings.fake_provider && <div className="inline-alert" role="alert">
    <span><strong>当前为模拟模型</strong>：只播放固定的注意力示例，不能解答你的自定义问题。请在模型设置中选择真实模型并保存。</span>
    <button className="button" onClick={() => {setSettingsTab('models'); setModal('settings')}}>模型设置</button>
  </div>
  const alert = (fakeWarning || notice) && <>{fakeWarning}{notice && <div className="inline-alert" role="alert">{notice}
    {liveId && /连接|断开|接续/.test(warning || room.error) && <button className="button" onClick={() => {setWarning(''); setConnectVersion(value => value + 1)}}>重新连接</button>}
    {sound.error && notice === sound.error && <button className="button" onClick={showAudioSettings}>语音设置</button>}
  </div>}</>

  const welcome = !active && <ClassroomStart onSetup={openSetup} onDemo={watchDemo}
    onResume={session => enterCourse(session.session_id, session.kind)}/>

  return <BoardReadingContext.Provider value={{onAskQuote:askQuote,onReadingChange:setBoardReading}}><div className={'workbench' + (navCollapsed ? ' nav-collapsed' : '')}
    data-immersive={immersive} data-board-expanded={immersive && boardExpanded}>
    <aside className="sidebar" aria-label="工作台导航">
      <div className="brand"><span className="brand-icon"><BookOpen/></span>
        <span className="nav-label">LearnHarness</span></div>
      <div className="sidebar-content">
        <div className="nav-heading">学习</div>
        {navItems.map(({id, label, icon:Icon}) => <button key={id} className="nav-item"
          aria-label={label} aria-current={view === id ? 'page' : undefined} title={label}
          onClick={() => {setView(id); if (id !== 'classroom') setDrawer(null)}}><Icon/><span className="nav-label">{label}</span></button>)}
        <div className="nav-heading">课堂操作</div>
        <button className="nav-item" title="新建或继续课堂" aria-label="新建或继续课堂" onClick={openSetup}>
          <Plus/><span className="nav-label">新建或继续课堂</span></button>
        <button className="nav-item" title="观看示范课" aria-label="观看示范课" onClick={watchDemo}>
          <FlaskConical/><span className="nav-label">观看示范课</span></button>
        <button className="nav-item" title="角色工坊" aria-label="角色工坊" onClick={()=>setModal('workshop')}>
          <Palette/><span className="nav-label">角色工坊</span></button>
        {demo && <button className="nav-item" title="退出示范回放" aria-label="退出示范回放" onClick={leaveDemo}>
          <MessageSquareText/><span className="nav-label">退出示范回放</span></button>}
      </div>
      <footer className="sidebar-footer"><button className="nav-item" title="设置" aria-label="设置" onClick={() => {setSettingsTab('appearance');setModal('settings')}}>
        <Settings2/><span className="nav-label">设置</span></button></footer>
    </aside>

    <header className="topbar">
      <button className="icon-btn" aria-label={navCollapsed ? '展开导航栏' : '折叠导航栏'}
        title={navCollapsed ? '展开导航栏' : '折叠导航栏'}
        onClick={() => immersive ? setStageNavOpen(!stageNavOpen) : setCollapsed(!collapsed)}>
        {navCollapsed ? <PanelLeftOpen/> : <PanelLeftClose/>}</button>
      <span className="topbar-title">{navItems.find(item => item.id === view)?.label}</span>
      <nav className="layout-switch" aria-label="课堂布局">
        <button className="button" aria-label="工作台" title="工作台" aria-pressed={view === 'classroom' && !stage} onClick={() => selectLayout('studio')}><Columns2/><span>工作台</span></button>
        <button className="button" aria-label="沉浸课堂" title="沉浸课堂" aria-pressed={view === 'classroom' && stage} onClick={() => selectLayout('stage')}><Clapperboard/><span>沉浸课堂</span></button>
      </nav>
      <div className="topbar-actions">
        <span className="connection-label" data-state={connectionState}><i aria-hidden="true"/>{status}</span>
        {showLessonOptions && <button type="button" className="button lesson-options-trigger" ref={lessonOptionsTrigger}
          title="课堂选项" aria-label="课堂选项" aria-haspopup="dialog"
          onClick={() => {setDrawer(null); setModal('lesson-options')}}>
          <SlidersHorizontal aria-hidden="true"/><span>课堂选项</span>
        </button>}
        <button className="icon-btn" title="课堂资料" aria-label="课堂资料" aria-expanded={drawer !== null}
          aria-controls="classroom-drawer" onClick={() => {
            if (drawer) setDrawer(null)
            else {setView('classroom'); setDrawer('source')}
          }}><PanelRight/></button>
      </div>
    </header>

    <main className="main-view">
      {view === 'memory' ? <MemoryCenter key={learnerId} learnerId={learnerId} isDemo={demo} onOpenSession={id=>{void enterCourse(id).catch(err=>setWarning(errorText(err)))}}/> :
        view === 'review' ? <ReviewQueue key={learnerId} learnerId={learnerId} personaId={persona} isDemo={demo} onOpenSession={id=>enterCourse(id,'practice')}/> :
        stage ? <ClassroomActionsContext.Provider value={{onContinue,onMoreExample,toolStatus:room.toolStatus}}>
          <ClassroomTimingContext.Provider value={appearance}><GalgameStageView title={title} subtitle={active ? subtitle : undefined} welcome={welcome}
          context={demo ? '论文精读 · 示范课' : '互动研习'}
          sceneId={scene} sceneName={sceneName} status={status} personaId={persona} teacher={teacher}
          modalOpen={modal !== null || drawer !== null || approvalOpen || boardReading} isDemo={demo}
          boardExpanded={immersive && boardExpanded} onToggleBoardExpanded={() => setBoardExpanded(value => !value)}
          voiceOn={sound.narrating} voiceBusy={sound.waiting} voiceRead={sound.read} voiceFailed={!!sound.error}
          onVoice={()=>{
            if (sound.narrating) {sound.pause(); return}
            if (!appearance.has_minimax_api_key) {showAudioSettings(); return}
            unlockAudio()
            sound.reset()
            useClassroomStore.setState({skip:false})
            if (!appearance.tts_enabled || appearance.speech_muted || !appearance.speech_volume) {
              void saveSettings({tts_enabled:true, speech_muted:false, speech_volume:appearance.speech_volume || 0.8})
                .catch(err=>setWarning('朗读设置未保存：'+errorText(err)))
            }
          }}
          onSubmitConceptMap={conceptSubmit} conceptSubmitBusy={busy}
          onLog={() => setDrawer('log')} onReplay={() => {setWarning(''); setReplayVersion(value => value + 1)}}
          composer={prompt} notice={alert} practiceAction={practiceAction}
          exercise={visibleCard && visibleCard.card_kind !== 'learning_contract' ? {id:visibleCard.card_id ?? visibleCard.title, card} : undefined}/></ClassroomTimingContext.Provider></ClassroomActionsContext.Provider> :
        welcome ? <div className="workspace-reading studio-reading">{welcome}{alert}</div> :
        <StudioView title={title} subtitle={subtitle} teacher={teacher} personaId={persona} isDemo={demo}
          evidenceTarget={evidenceTarget} onAskQuote={askQuote} onSubmitConceptMap={conceptSubmit} conceptSubmitBusy={busy}
          onContinue={onContinue} onMoreExample={onMoreExample} toolStatus={room.toolStatus}
          lessonControls={<>{adjustments}{controls}</>} onStage={() => selectLayout('stage')} onSource={() => setDrawer('source')} card={card}>
          {alert}{prompt}
        </StudioView>}
      {view !== 'classroom' && fakeWarning}
      {view !== 'classroom' && warning && <p role="alert" className="inline-alert">{warning}</p>}
      {drawer && <RightDrawer tab={drawer} onTab={tab=>{
        if (tab === 'report' && liveId && !practice) {setDrawer(null); setModal('summary')} else setDrawer(tab)
      }} onClose={() => setDrawer(null)} teacher={teacher}
        isDemo={demo} sessionId={liveId} docs={currentDocs} current={current.source} sources={current.sources}
        quote={quote} onQuote={setQuote}/>}
    </main>

    {liveId && !practice && <CommandApprovalModal key={liveId} sessionId={liveId} notice={approvalNotice}
      available={!modal && !drawer && view==='classroom'} onOpenChange={setApprovalOpen}/>}
    {modal === 'lesson-options' && showLessonOptions && <Modal label="课堂选项" onClose={closeLessonOptions}>
      <section className="setup-panel lesson-options">
        <header className="panel-heading"><h2>课堂选项</h2>
          <button type="button" className="icon-btn" aria-label="关闭课堂选项" onClick={closeLessonOptions}><X/></button>
        </header>
        <div className="lesson-options__body">
          {(controls || adjustments) && <section className="lesson-options__guide" aria-label="课堂引导">
            <h3>课堂引导</h3>
            {controls}{adjustments}
          </section>}
          {contract && <InteractionCard key={contract.card_id ?? contract.title}
            card={contract} busy={busy} isDemo={demo} onAnswer={send}/>}
        </div>
      </section>
    </Modal>}
    {modal === 'workspace' && liveId && <WorkspaceModal sessionId={liveId} onClose={()=>setModal(null)}/>}
    {modal === 'workshop' && <PersonaWorkshopModal onClose={()=>setModal(null)}
      onCatalogChanged={async()=>{
        const [choices,saved] = await Promise.all([catalog(),request<DashboardSettings>('/api/settings')])
        setPeople(choices);setSettings({...defaultSettings,...saved})
      }}
      onUsePersona={async id=>{
        const saved=await request<DashboardSettings>('/api/settings',{method:'PATCH',body:JSON.stringify({default_persona_id:id})})
        setSettings({...defaultSettings,...saved});setDemoStyle(previous=>({...previous,default_persona_id:id}));setModal(null)
      }}/>}
    {modal === 'setup' && <ClassSetup choices={{personas:available.personas, scenes}} persona={settings.default_persona_id}
      scene={settings.default_scene_id} onEnter={(id, displayScene, signal) => loadLive(id, displayScene, true, signal)}
      onClose={() => setModal(null)}/>}
    {modal === 'summary' && liveId && <Modal label="课后总结" onClose={()=>setModal(null)}>
      <section className="summary-panel"><header className="panel-heading"><h2>课后总结</h2><button type="button" className="icon-btn" aria-label="关闭总结" onClick={()=>setModal(null)}><X/></button></header>
        <LessonSummaryCard key={liveId} sessionId={liveId} learnerId={learnerId} personaId={persona} busy={busy}
          atFinalStage={lastStage} onEvidence={showEvidence} onOpenSession={enterCourse}/>
        <button className="button summary-history" onClick={()=>{setModal(null);setDrawer('report')}}>评估历史与诊断记录</button>
      </section></Modal>}
    {modal === 'settings' && <SettingsDialog settings={appearance} initialTab={settingsTab} onUnlockAudio={unlockAudio} personas={available.personas} activePersonaId={persona} scenes={scenes}
      isDemo={demo} localServices={!demo || localSettings} learnerId={learnerId} onSave={saveSettings} onClose={() => setModal(null)}/>}
  </div></BoardReadingContext.Provider>
}
