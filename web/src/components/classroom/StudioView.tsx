import {useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode} from 'react'
import {AnimatePresence, m} from 'motion/react'
import {ArrowRight, ArrowUp, BookOpen, ChevronDown, Clapperboard, Mic, MicOff, Presentation, Square} from 'lucide-react'
import {MarkdownText} from '../MarkdownText'
import {BlackboardStage} from '../../whiteboard/BlackboardStage'
import {AvatarRenderer} from '../../theme/AvatarRenderer'
import {PointerOverlay} from '../../theme/PointerOverlay'
import {useClassroomStore} from '../../app/classroomStore'
import type {Card, ControlMode, ToolStatus} from '../../app/protocol'
import {nativeWindow, updateMode} from '../../app/connection'
import {SelectionAskButton} from '../../app/SourceReader'
import type {SubmitConceptMap} from '../../whiteboard/conceptBuilder'
import {InteractiveCardWidget} from '../../whiteboard/InteractiveCardWidget'
import {windowsVoiceTyping} from '../../multimodal/speechInput'
import {submitTextarea} from '../../app/shortcuts'
import {cardLabels} from '../../app/classroomLabels'
import {RoadmapStageRibbon, type RoadmapEntryProps} from './TeachingRoadmapPanel'

export function Composer({busy, draft, onDraft, onSend, speech, onAbort, generating}: {
  busy: boolean; draft: string; onDraft: (draft: string | ((previous: string) => string)) => void
  onSend: (message: string) => Promise<boolean>
  speech?: {listening: boolean; onToggle: () => void}
  onAbort?: () => void
  generating?: boolean
}) {
  const [submitting, setSubmitting] = useState(false)
  const [showDictationHint, setShowDictationHint] = useState(false)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  useLayoutEffect(() => {
    const input = inputRef.current
    const form = input?.form
    if (!input || !form || CSS.supports('field-sizing', 'content')) return
    const resize = () => {
      input.style.height = 'auto'
      input.style.height = input.scrollHeight + 'px'
    }
    resize()
    let width = input.clientWidth
    const observer = new ResizeObserver(() => {
      if (width === input.clientWidth) return
      width = input.clientWidth
      resize()
    })
    observer.observe(form)
    return () => observer.disconnect()
  }, [draft])
  useLayoutEffect(() => {
    if (showDictationHint) inputRef.current?.scrollIntoView({block:'nearest'})
  }, [showDictationHint])
  async function send(event: FormEvent) {
    event.preventDefault()
    if (!draft.trim() || busy || submitting) return
    const message = draft.trim()
    setSubmitting(true)
    try {
      if (await onSend(message)) onDraft(previous => previous.trim() === message ? '' : previous)
    } finally {
      setSubmitting(false)
    }
  }
  return <>
    {showDictationHint && <p id="classroom-dictation-hint" className="study-muted" role="status">
      按 <kbd>Win</kbd> + <kbd>H</kbd> 启动 Windows 听写，识别结果会填到输入框。
    </p>}
    <form className="composer" onSubmit={send}>
      <textarea ref={inputRef} rows={1} aria-label="给老师发消息" placeholder="输入问题或写下你的答案…" value={draft}
        aria-describedby={showDictationHint ? 'classroom-dictation-hint' : undefined}
        onKeyDown={event => submitTextarea(event, !busy && !generating && !submitting && !!draft.trim(), true)}
        onChange={event => onDraft(event.target.value)}/>
      {windowsVoiceTyping ? <button type="button" className="icon-btn" title="Windows 听写（Win + H）" aria-label="Windows 听写"
        onClick={() => {inputRef.current?.focus(); setShowDictationHint(true)}}><Mic aria-hidden="true"/></button> :
        speech && <button type="button" className="icon-btn" title={speech.listening ? '停止语音输入' : '语音输入'}
          aria-label={speech.listening ? '停止语音输入' : '语音输入'} aria-pressed={speech.listening}
          onClick={speech.onToggle}>{speech.listening ? <MicOff aria-hidden="true"/> : <Mic aria-hidden="true"/>}</button>}
      {generating && onAbort ? <button type="button" className="button composer-stop" onClick={onAbort}>
        <Square aria-hidden="true"/>停止生成
      </button> : <button type="submit" className="primary icon-btn" title="发送（Enter / Ctrl+Enter，Shift+Enter 换行）" aria-label="发送"
        disabled={busy || submitting || !draft.trim()}><ArrowUp/></button>}
    </form>
  </>
}

const socraticRequest = '接下来请优先用苏格拉底式追问：先问我为什么，再根据我的回答逐层追问，保留原有学习契约和验证规则。'
const endSocraticRequest = '我已切换课堂模式，请按当前模式继续，不再额外要求苏格拉底式追问。'
export const isModePreferenceMessage = (message: string) => message === socraticRequest || message === endSocraticRequest
export const isSocraticPreferenceMessage = (message?: string) => message === socraticRequest

export function ClassroomControls({sessionId, mode, busy, onModeChange, onSend}: {
  sessionId: string; mode: ControlMode; busy: boolean
  onModeChange?: (mode: ControlMode) => void
  onSend: (message: string) => Promise<boolean>
}) {
  const lastPreference = useClassroomStore(state => state.log.findLast(
    message => message.role === 'user' && isModePreferenceMessage(message.content),
  )?.content)
  const [savedMode, setSavedMode] = useState(mode)
  const [changing, setChanging] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { setSavedMode(mode) }, [sessionId, mode])

  const socratic = isSocraticPreferenceMessage(lastPreference)
  const selected = savedMode === 'hybrid' && socratic ? 'socratic' : savedMode
  async function select(choice: 'guided' | 'socratic' | 'self_directed') {
    const next = choice === 'socratic' ? 'hybrid' : choice
    setChanging(true)
    setError('')
    try {
      if (next !== savedMode) {
        const { session } = await updateMode(sessionId, next)
        const confirmed = session.control_mode ?? next
        setSavedMode(confirmed)
        onModeChange?.(confirmed)
      }
      const request = choice === 'socratic' ? socraticRequest : socratic ? endSocraticRequest : null
      if (request && !await onSend(request)) {
        setError('课堂模式已更新，本次授课偏好未发出。')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '课堂模式未能更新。')
    } finally {
      setChanging(false)
    }
  }

  return <div>
    <label className="inline-actions">
      <span>课堂模式</span>
      <select value={selected} disabled={busy || changing} onChange={event => {
        const choice = event.target.value
        if (choice === 'guided' || choice === 'socratic' || choice === 'self_directed') void select(choice)
      }}>
        {selected === 'hybrid' && <option value="hybrid" disabled>老师与我共同推进（当前）</option>}
        <option value="guided">老师引导</option>
        <option value="socratic">苏格拉底追问</option>
        <option value="self_directed">自主探索</option>
      </select>
      {changing && <small role="status">正在切换…</small>}
    </label>
    <small className="empty">选择或退出苏格拉底追问时，会在对话中发送你的授课偏好。</small>
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>
}

type InteractionCardProps = {
  card: Card; busy: boolean; isDemo: boolean; onAnswer: (text: string) => Promise<boolean>
}

export function InteractionCard(props: InteractionCardProps) {
  const {card, busy, isDemo, onAnswer} = props
  if (!isDemo && card.card_kind !== 'learning_contract') {
    return <InteractiveCardWidget card={card} disabled={busy} onRespond={onAnswer}/>
  }
  return <ContractCard {...props}/>
}

function ContractCard({card, busy, isDemo, onAnswer}: InteractionCardProps) {
  const contract = useClassroomStore(state => state.learningContract?.card === card ? state.learningContract : null)
  const editResponse = useClassroomStore(state => state.editContractResponse)
  const draft = contract?.draft ?? ''
  const [submitting, setSubmitting] = useState(false)
  const [failed, setFailed] = useState(false)
  async function answer(text: string) {
    if (!text.trim() || busy || submitting || contract?.submitted) return
    setSubmitting(true)
    setFailed(false)
    try {
      if (await onAnswer(text.trim())) editResponse(card, {submitted:true})
      else setFailed(true)
    } catch {
      setFailed(true)
    } finally { setSubmitting(false) }
  }

  return <article className={card.card_kind === 'learning_contract' ? 'interaction-card learning-contract' : 'interaction-card'}>
    <div className="eyebrow">{cardLabels[card.card_kind ?? ''] ?? '课堂互动'}</div>
    <h3>{card.title}</h3><div className="classroom-rich-text"><MarkdownText source={card.prompt}/></div>
    {!isDemo && (contract?.submitted ? <small role="status">已提交，老师会在课堂中回应。</small> :
      card.options?.length ? <div className="card-options">
        {card.options.map(option => <button type="button" className="button" disabled={busy || submitting}
          onClick={() => void answer(option)} key={option}><MarkdownText inline source={option}/></button>)}
      </div> : <form className="contract-response" onSubmit={event => {event.preventDefault(); void answer(draft)}}>
        <label>你的回应<textarea rows={2} value={draft} placeholder="写下你的想法"
          onKeyDown={event => submitTextarea(event, !busy && !submitting && !!draft.trim())}
          onChange={event => editResponse(card, {draft:event.target.value})}/></label>
        <button className="button" title="提交（Ctrl+Enter）" disabled={busy || submitting || !draft.trim()}>提交</button>
      </form>)}
    {failed && <p className="form-error" role="alert">回答未提交，请重试。</p>}
  </article>
}

type StudioProps = RoadmapEntryProps & {
  title: string; subtitle: string; teacher: string; personaId: string; isDemo: boolean
  onStage: () => void; onSource: () => void
  card?: ReactNode; children?: ReactNode; lessonControls?: ReactNode
  evidenceTarget?: {messageId: string}
  onSubmitConceptMap?: SubmitConceptMap
  conceptSubmitBusy?: boolean
  onAskQuote?: (quote: string) => void
  onContinue?: () => void
  onMoreExample?: () => void
  toolStatus?: ToolStatus | null
}

export function StudioView({title, subtitle, teacher, personaId, isDemo,
    onStage, onSource, card, children, lessonControls, evidenceTarget, onSubmitConceptMap, conceptSubmitBusy, onAskQuote,
    onContinue, onMoreExample, toolStatus, blueprint, section, stageIndex, onRoadmap}: StudioProps) {
  const {studio, log, running, selectPage} = useClassroomStore()
  const scroller = useRef<HTMLDivElement>(null)
  const messages = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const [boardOpen, setBoardOpen] = useState(false)

  useEffect(() => {
    if (following.current && scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight
  }, [log, running, toolStatus])

  useEffect(() => {
    if (!evidenceTarget) return
    const message = messages.current?.querySelector<HTMLElement>(
      '[data-message-id="' + CSS.escape(evidenceTarget.messageId) + '"]',
    )
    if (!message) return
    following.current = false
    message.focus({preventScroll:true})
    message.scrollIntoView({block:'center'})
  }, [evidenceTarget])

  return <section className="studio-workspace">
    <div className="studio-scroll" ref={scroller} onScroll={event => {
      const element = event.currentTarget
      following.current = element.scrollHeight - element.scrollTop - element.clientHeight < 72
    }}>
      <div className="workspace-reading studio-reading">
        <header className="workspace-heading">
          <div className="workspace-heading__intro">
            <div className="eyebrow">{isDemo ? '论文精读 · 示范课' : '当前课堂'}</div>
            <h1>{title}</h1><p>{subtitle}</p>
          </div>
          <RoadmapStageRibbon blueprint={blueprint} section={section} stageIndex={stageIndex} onRoadmap={onRoadmap}/>
          <div className="workspace-heading__actions">
            <div className="inline-actions">
              <button className="button" onClick={onSource}><BookOpen/>原文与资料</button>
              <button className="button" onClick={onStage}><Clapperboard/>进入沉浸课堂</button>
            </div>
            {lessonControls}
          </div>
        </header>
        {studio.board.pages.some(page => page.blocks.length) &&
          <section className="studio-board">
            <button className="studio-board-toggle" aria-expanded={boardOpen} onClick={() => setBoardOpen(!boardOpen)}>
              <Presentation/>课堂板书<span className="studio-board-count">{studio.board.pages.length} 页</span>
              <ChevronDown aria-hidden="true"/></button>
            <AnimatePresence initial={false}>
              {boardOpen && <m.div className="studio-board__sheet" initial={{opacity:0}} animate={{opacity:1}}
                exit={{opacity:0, transition:{duration:0.1}}}>
                <BlackboardStage variant="paper" pages={studio.board.pages} activePageId={studio.board.activePageId}
                  onPageChange={selectPage} onSubmitConceptMap={onSubmitConceptMap} conceptSubmitBusy={conceptSubmitBusy}/>
              </m.div>}
            </AnimatePresence>
            {boardOpen && <PointerOverlay pointer={studio.directive.pointer} personaId={personaId} onStage={false} paper/>}
          </section>}
        <div className="studio-messages" ref={messages} aria-label="课堂对话" role="log" aria-live="off">
          {log.length === 0 && <p className="empty">说说你已经知道什么，或从你的第一个问题开始。</p>}
          {log.map(message => <article className={`studio-message ${message.role}${evidenceTarget?.messageId === message.id ? ' is-evidence-target' : ''}`}
            key={message.id} data-message-id={message.id} tabIndex={-1}>
            {message.role === 'assistant' && <span className="teacher-icon">
              <AvatarRenderer compact personaId={personaId}/></span>}
            <div className={message.role === 'assistant' ? 'message-copy classroom-rich-text' : 'message-copy'}>
              <header>{message.role === 'assistant' ? teacher : isDemo ? '示范学生' : '你'}</header>
              {message.role === 'assistant' ? <MarkdownText source={message.content} links={nativeWindow ? 'desktop' : 'web'}/>
                : <p className="student-message">{message.content}</p>}
            </div>
          </article>)}
          {running && <p className="studio-tool-progress empty" role="status">老师正在回复…
            {toolStatus && <span className="classroom-tool-progress" data-status={toolStatus.status}>{toolStatus.label}</span>}
          </p>}
          {card}
          {!isDemo && !running && !card && onContinue && <div className="studio-continue" aria-label="继续学习" role="group">
            <button type="button" className="primary" onClick={onContinue}>继续讲课 <ArrowRight aria-hidden="true"/></button>
            {onMoreExample && <button type="button" className="button" onClick={onMoreExample}>换个例子</button>}
          </div>}
        </div>
        {onAskQuote && <SelectionAskButton root={messages} onAsk={onAskQuote}/>}
      </div>
    </div>
    <div className="workspace-reading studio-bottom">{children}</div>
  </section>
}
