import {useEffect, useLayoutEffect, useRef, useState, type FormEvent} from 'react'
import {m} from 'motion/react'
import {SelectionPill} from '../../theme/MotionShell'
import {BookOpen, ClipboardList, History, Map, MessageSquareText, Send, X} from 'lucide-react'
import {assessSession, listReports, readSSE, request, type SourceDoc} from '../../app/connection'
import type {AssessmentProgress, ControlMode, LiveView, Section, Source} from '../../app/protocol'
import {useClassroomStore} from '../../app/classroomStore'
import {SourceReader, type SourceReading} from '../../app/SourceReader'
import type {PdfRegionQuestion} from './PdfVisionPane'
import {Transcript} from './Transcript'
import {MarkdownText} from '../MarkdownText'
import {submitTextarea} from '../../app/shortcuts'
import {icapLabels} from '../../app/classroomLabels'
import {isModePreferenceMessage, isSocraticPreferenceMessage} from './StudioView'
import {TeachingRoadmapPanel} from './TeachingRoadmapPanel'

const tabs = [
  {id:'roadmap', label:'路线', icon:Map},
  {id:'source', label:'原文', icon:BookOpen},
  {id:'log', label:'对话', icon:History},
  {id:'side', label:'追问', icon:MessageSquareText},
  {id:'report', label:'评估', icon:ClipboardList},
] as const
export type DrawerTab = typeof tabs[number]['id']

export type RegionReference = {region: PdfRegionQuestion; pageText: string}

type Exchange = {exchange_id:string; question:string; answer:string; selected_quote?:string}
const sessionPath = (sessionId: string) => '/api/sessions/' + encodeURIComponent(sessionId)
const errorText = (error: unknown) => error instanceof Error ? error.message : '请求失败'


export function SideQuestion({sessionId, isDemo, quote, regionReference, onClearQuote}: {
  sessionId?: string; isDemo: boolean; quote: string; regionReference?: RegionReference; onClearQuote: () => void
}) {
  const [question, setQuestion] = useState('')
  const [exchanges, setExchanges] = useState<Exchange[]>([])
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(!!sessionId)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!sessionId) return
    const abort = new AbortController()
    void request<{side_chats:Exchange[]}>(sessionPath(sessionId) + '/side-chats', {signal:abort.signal})
      .then(view => setExchanges(view.side_chats))
      .catch(err => { if (!abort.signal.aborted) setError(errorText(err)) })
      .finally(() => { if (!abort.signal.aborted) setLoading(false) })
    return () => abort.abort()
  }, [sessionId])

  async function ask(event: FormEvent) {
    event.preventDefault()
    if (!sessionId || busy || !question.trim()) return
    setBusy(true)
    setError('')
    try {
      const selectedQuote = regionReference
        ? [regionReference.region.quoteLabel, regionReference.pageText && '同页文字：' + regionReference.pageText].filter(Boolean).join('\n')
        : quote
      const {exchange} = await request<{exchange:Exchange}>(sessionPath(sessionId) + '/side-chats', {
        method:'POST', body:JSON.stringify({question:question.trim(), selected_quote:selectedQuote || undefined}),
      })
      setExchanges(previous => [...previous, exchange])
      setQuestion('')
      onClearQuote()
    } catch (err) { setError(errorText(err)) } finally { setBusy(false) }
  }

  if (isDemo) return <section className="drawer-stack">
    <p className="empty">下面是固定的追问示例。正式课堂可以直接发送新问题。</p>
    {quote && <blockquote>{quote}</blockquote>}
    <details className="report-card">
      <summary><MarkdownText inline source={String.raw`为什么要除以 $\sqrt{d_k}$？`}/></summary>
      <MarkdownText source={String.raw`维度变大时，点积分数容易拉开。除以 $\sqrt{d_k}$ 会压回分数差，避免 Softmax 过早把权重集中给一项。`}/>
    </details>
  </section>

  return <section className="drawer-stack">
    <p className="empty">{sessionId ? '追问单独回答，不会打断老师的主课堂。' : '打开课堂后即可追问。'}</p>
    {quote && <blockquote>{quote}<button className="icon-btn" title="移除引用" aria-label="移除引用"
      onClick={onClearQuote}><X/></button></blockquote>}
    {regionReference && <figure className="pdf-vision__side-reference">
      <img src={regionReference.region.imageUrl} alt={regionReference.region.quoteLabel}/>
      <figcaption>{regionReference.pageText ? '追问使用同页文字，截图供你对照。' : '本页没有可提取的文字，截图供你对照。'}</figcaption>
    </figure>}
    {sessionId && <form className="side-composer" onSubmit={ask}>
      <textarea aria-label="侧边问题" value={question} onChange={event => setQuestion(event.target.value)} rows={3}
        onKeyDown={event => submitTextarea(event, !loading && !busy && !!question.trim())}
        placeholder="想单独确认什么？"/>
      <button className="primary" title="发送追问（Ctrl+Enter）" disabled={loading || busy || !question.trim()}><Send/>{busy ? '正在回答…' : '发送追问'}</button>
    </form>}
    {loading && <p className="empty" role="status">正在读取追问记录…</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {exchanges.map(exchange => <article key={exchange.exchange_id} className="report-card">
      <h3><MarkdownText inline source={exchange.question}/></h3>
      {exchange.selected_quote && <blockquote>{exchange.selected_quote}</blockquote>}
      <div className="classroom-rich-text"><MarkdownText source={exchange.answer}/></div>
    </article>)}
  </section>
}

function Assessment({sessionId, isDemo, canGenerate}: {sessionId?: string; isDemo: boolean; canGenerate: boolean}) {
  const [progress, setProgress] = useState<AssessmentProgress>()
  const [busy, setBusy] = useState(!!sessionId)
  const [error, setError] = useState('')
  const [debug, setDebug] = useState(false)
  const [entries, setEntries] = useState<{seq:number; type:string}[]>([])
  const loadReports = (id: string, signal?: AbortSignal) =>
    listReports(id, signal).then(result => {if (!signal?.aborted) setProgress(result)})

  useEffect(() => {
    if (!sessionId) return
    const abort = new AbortController()
    void loadReports(sessionId, abort.signal).catch(err => {if (!abort.signal.aborted) setError(errorText(err))})
      .finally(() => {if (!abort.signal.aborted) setBusy(false)})
    return () => abort.abort()
  }, [sessionId])

  useEffect(() => {
    if (!sessionId || !debug) return
    const abort = new AbortController()
    void readSSE(sessionPath(sessionId) + '/stream?include_internal=true&stop_on_terminal=false', abort.signal,
      event => {
        if (event.visibility === 'internal') setEntries(previous => [...previous.slice(-49), {seq:event.seq, type:event.type}])
      }).catch(err => { if (!abort.signal.aborted) setError(errorText(err)) })
    return () => abort.abort()
  }, [sessionId, debug])

  async function assess() {
    if (!sessionId || busy) return
    setBusy(true)
    setError('')
    try {
      await assessSession(sessionId)
      await loadReports(sessionId)
    } catch (err) { setError(errorText(err)) } finally { setBusy(false) }
  }

  if (!sessionId) return <p className="empty">{isDemo ? '示范课不写入学习记录。正式课堂结束后可生成独立评估。' : '上完一节课后，在这里查看独立评估。'}</p>
  const reports = progress?.reports ?? []
  const assessment = progress?.assessment_job
  const memory = progress?.memory_job
  return <section className="drawer-stack">
    {canGenerate && <button className="button" onClick={() => void assess()} disabled={busy}><ClipboardList/>{busy ? '正在读取或生成…' : '生成课后评估'}</button>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {canGenerate && assessment?.error && <p className="form-error">独立评估：{assessment.error}</p>}
    {canGenerate && memory && <p>学习记忆：{memory.status === 'completed' ? '提炼完成' : memory.error ?? '处理中'}</p>}
    {!busy && !reports.length && <p className="empty">本节课暂无评估报告。</p>}
    {reports.map(report => <article className="report-card" key={report.report_id}>
      <h3>独立评估</h3>
      <div className="inline-actions">
        <span className="badge" title="SOLO 理解层级（1–5）">理解深度 {report.overall_solo_level} / 5</span>
        <span className="badge" title="ICAP 学习投入方式">参与方式 · {icapLabels[report.dominant_icap_mode]}</span>
      </div>
      <details><summary>评估原文与教研诊断</summary>
        <small>教学结构 {report.structure_score}/5 · 语气 {report.tone_score}/5</small>
        {report.pseudo_effective_flag && <p className="form-error">交流顺畅，但教学结构需要调整。</p>}
        {report.summary && <div className="classroom-rich-text"><MarkdownText source={report.summary}/></div>}
        {report.friction_points?.map((point, index) => <div key={index}>
          <b>{point.symptom}</b>{point.evidence_quote && <blockquote>{point.evidence_quote}</blockquote>}
        </div>)}
        {report.directive && <div><b>下一课调整</b><p>{report.directive.action}</p>
          <p>{report.directive.trigger_condition}</p><p>{report.directive.acceptance_check}</p></div>}
      </details>
    </article>)}
    <label className="debug-toggle"><input type="checkbox" checked={debug} onChange={event => {
      setEntries([]); setDebug(event.target.checked)
    }}/>开发者：隐藏事件日志</label>
    {debug && <div className="report-card"><small>最近 50 条系统事件；仅列类型和序号。</small>
      {entries.length ? <ol>{entries.map(event => <li key={event.seq}>#{event.seq} {event.type}</li>)}</ol>
        : <p className="empty">当前会话暂无隐藏事件。</p>}
    </div>}
  </section>
}

export function RightDrawer({tab, onTab, onClose, teacher, isDemo, sessionId, docs, current, sources, quote, onQuote,
    snapshot, section, mode, onOpenMemory, sourceReading}: {
  tab: DrawerTab; onTab: (tab: DrawerTab) => void; onClose: () => void
  teacher: string; isDemo: boolean; sessionId?: string; docs: SourceDoc[]
  current: Source | null; sources: Source[]; quote: string; onQuote: (quote: string) => void
  snapshot?: LiveView | null; section?: Section | null; mode?: ControlMode; onOpenMemory: () => void
  sourceReading: SourceReading
}) {
  const title = {roadmap:'教学路线', source:'原文资料', log:'完整对话', side:'侧边追问', report:'课后评估'}[tab]
  const lastPreference = useClassroomStore(state => tab === 'roadmap' ? state.log.findLast(
    message => message.role === 'user' && isModePreferenceMessage(message.content),
  )?.content : undefined)
  const controlMode = mode ?? snapshot?.session.control_mode
  const displayedMode = controlMode === 'hybrid' && isSocraticPreferenceMessage(lastPreference) ? 'socratic' : controlMode
  const panel = useRef<HTMLElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const [reference, setReference] = useState<RegionReference & {sessionId?: string}>()
  const regionReference = reference && reference.sessionId === sessionId && reference.region.quoteLabel === quote ? reference : undefined
  function setQuote(text: string) {
    setReference(undefined)
    onQuote(text)
  }
  useEffect(() => {
    const priorFocus = document.activeElement
    panel.current?.focus()
    return () => { if (priorFocus instanceof HTMLElement && document.contains(priorFocus)) priorFocus.focus() }
  }, [])

  useLayoutEffect(() => {
    const scroller = content.current
    const entries = transcript.current
    if (tab === 'roadmap' && scroller) scroller.scrollTop = 0
    if (tab !== 'log' || !scroller || !entries) return
    let following = true
    const follow = () => { if (following) scroller.scrollTop = scroller.scrollHeight }
    const onScroll = () => {
      following = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 72
    }
    follow()
    scroller.addEventListener('scroll', onScroll)
    const observer = new ResizeObserver(follow)
    observer.observe(entries)
    return () => {
      observer.disconnect()
      scroller.removeEventListener('scroll', onScroll)
    }
  }, [tab, sessionId, isDemo])

  return <m.aside initial={{x:22, opacity:0}} animate={{x:0, opacity:1}}
    ref={panel} tabIndex={-1} className="right-drawer" id="classroom-drawer" aria-label="课堂抽屉">
    <header className="drawer-header"><h2>课堂资料</h2>
      <button className="icon-btn" aria-label="关闭课堂抽屉" title="关闭" onClick={onClose}><X/></button></header>
    <nav className="drawer-tabs" aria-label="课堂资料标签">
      {tabs.map(({id, label, icon:Icon}) => <button key={id} className="button" aria-pressed={tab === id}
        onClick={() => onTab(id)}>
        {tab === id && <SelectionPill layoutId="drawer-tab-pill"/>}
        <Icon/>{label}
      </button>)}
    </nav>
    <div className="drawer-content" data-tab={tab} ref={content}>
      <h3 className="drawer-section-title">{title}</h3>
      {tab === 'roadmap' && <TeachingRoadmapPanel snapshot={snapshot} section={section} mode={displayedMode}
        isDemo={isDemo} onOpenMemory={onOpenMemory}/>}
      {tab === 'source' && <div>
        <SourceReader key={sessionId ?? ''} current={current} sources={sources} docs={docs} reading={sourceReading}
          onAsk={text => { setQuote(text); onTab('side') }}
          onAskRegion={(region, pageText) => {
            setReference({region, pageText, sessionId})
            onQuote(region.quoteLabel)
            onTab('side')
          }}/>
      </div>}
      {tab === 'log' && <div ref={transcript}><Transcript teacher={teacher} isDemo={isDemo}/></div>}
      <div hidden={tab !== 'side'}>
        <SideQuestion key={(sessionId ?? '') + isDemo} sessionId={sessionId} isDemo={isDemo} quote={quote}
          regionReference={regionReference} onClearQuote={() => setQuote('')}/>
      </div>
      {tab === 'report' && <Assessment key={sessionId} sessionId={sessionId} isDemo={isDemo}
        canGenerate={snapshot?.session.kind === 'practice'}/>}
    </div>
  </m.aside>
}
