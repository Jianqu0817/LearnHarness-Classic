import {useEffect, useLayoutEffect, useRef, useState, type FormEvent} from 'react'
import {ArrowLeft, BookOpenCheck, Clock3, FileText, Paperclip, Plus, Send} from 'lucide-react'
import {
  confirmIntake, createSession, getIntake, prepareIntake, RequestError, sendIntakeMessage, startIntake, uploadGrounding,
} from '../../app/connection'
import type {Catalog, IntakeConfirmation, IntakeView, Scenario, TargetDepth} from '../../app/protocol'
import {submitTextarea} from '../../app/shortcuts'
import {MarkdownText} from '../MarkdownText'

const draftKey = 'lh.intake.course'
const actions = {
  send:'备课助手正在回复…', upload:'正在读取资料…', prepare:'正在备课…',
  direct:'正在创建课堂…', resume:'正在进入课堂…', restore:'正在恢复上次的课前沟通…',
}
const preparationLabels = {researching:'正在查找课程资料…', compiling:'正在生成课程蓝图…'}
type PreparedLesson = {id:string; title:string; displayScene?:string}
const scenarioOptions = {paper:'论文深读', exam:'考试备考', skill:'技能实操', general:'通识探索'}
const depthOptions = {overview:'了解概念', apply:'能够应用', mastery:'深入掌握并迁移'}
const startingPoints = [
  {value:'background', label:'从必要背景讲起'},
  {value:'apply', label:'已有基础，直接看怎么用'},
] as const

function IntakeRecoveryForm({draft, updatedAt, editable, onConfirm}: {
  draft: NonNullable<IntakeView['recovery']>
  updatedAt: string
  editable: boolean
  onConfirm: (confirmation: IntakeConfirmation) => void
}) {
  const [topic, setTopic] = useState(draft.topic)
  const [goalChoice, setGoalChoice] = useState<'saved' | 'new' | null>(draft.previous_goal ? null : 'new')
  const [newGoal, setNewGoal] = useState(draft.previous_goal ? '' : draft.goal)
  const [startingPoint, setStartingPoint] = useState<IntakeConfirmation['starting_point']>()
  const [scenario, setScenario] = useState(draft.scenario)
  const [depth, setDepth] = useState(draft.target_depth)
  const form = useRef<HTMLFormElement>(null)
  const goal = goalChoice === 'saved' ? draft.previous_goal : goalChoice === 'new' ? newGoal : ''
  const canConfirm = editable && !!startingPoint && !!topic.trim() && !!goal.trim()

  useLayoutEffect(() => { form.current?.scrollIntoView({block:'nearest'}) }, [])

  return <form ref={form} className="setup-fields learning-contract" aria-label="确认开课草稿" onSubmit={event => {
    event.preventDefault()
    if (canConfirm && startingPoint) onConfirm({
      updated_at:updatedAt, topic:topic.trim(), goal:goal.trim(),
      starting_point:startingPoint, scenario, target_depth:depth,
    })
  }}>
    <h3>确认开课草稿</h3>
    <p role="status">{draft.reason === 'length' ? '备课助手没能整理完这轮回复。' : '上一条回复还没整理成开课计划。'}
      你的回复和已添加的资料都保留了，确认下方信息即可继续。</p>
    <label>学习主题<input value={topic} maxLength={120} disabled={!editable} required
      onChange={event => setTopic(event.target.value)}/></label>
    {draft.previous_goal && <>
      <dl style={{overflowWrap:'anywhere'}}>
        <dt className="eyebrow">上次已确认的目标</dt><dd>{draft.previous_goal}</dd>
        <dt className="eyebrow">最新回复（仅供参考）</dt><dd>{draft.latest_message}</dd>
      </dl>
      <fieldset className="setup-fields">
        <legend>这次用哪个学习目标？</legend>
        <div className="inline-actions">
          <label className="intake-starting-point">
            <input type="radio" name="intake-goal-choice" checked={goalChoice === 'saved'} disabled={!editable}
              onChange={() => setGoalChoice('saved')}/>沿用上次目标
          </label>
          <label className="intake-starting-point">
            <input type="radio" name="intake-goal-choice" checked={goalChoice === 'new'} disabled={!editable}
              onChange={() => setGoalChoice('new')}/>填写新目标
          </label>
        </div>
      </fieldset>
    </>}
    {goalChoice === 'new' && <label>学完希望能做什么？
      <textarea value={newGoal} maxLength={600} rows={2} disabled={!editable} required
        onChange={event => setNewGoal(event.target.value)}/>
    </label>}
    <div className="setup-options">
      <label>学习场景<select value={scenario} disabled={!editable} onChange={event => setScenario(event.target.value as Scenario)}>
        {Object.entries(scenarioOptions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>目标深度<select value={depth} disabled={!editable} onChange={event => setDepth(event.target.value as TargetDepth)}>
        {Object.entries(depthOptions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
    </div>
    <fieldset className="setup-fields">
      <legend>你想从哪儿开始？</legend>
      <div className="inline-actions">
        {startingPoints.map(({value, label}) => <label className="intake-starting-point" key={value}>
          <input type="radio" name="intake-starting-point" value={value} checked={startingPoint === value}
            disabled={!editable} onChange={() => setStartingPoint(value)}/>
          {label}
        </label>)}
      </div>
    </fieldset>
    <button type="submit" className="primary" disabled={!canConfirm}><BookOpenCheck/>确认并备课</button>
  </form>
}

export function IntakeWizard({choices, persona, scene, busy, onBusy, onEnter}: {
  choices: Catalog
  persona: string
  scene: string
  busy: boolean
  onBusy: (value: 'intake' | 'lesson' | null) => void
  onEnter: (id: string, displayScene?: string) => Promise<boolean>
}) {
  const [savedId] = useState(() => localStorage.getItem(draftKey))
  const [unreadId, setUnreadId] = useState(savedId)
  const [view, setView] = useState<IntakeView | null>(null)
  const [restoring, setRestoring] = useState(Boolean(savedId))
  const [direct, setDirect] = useState(false)
  const [message, setMessage] = useState('')
  const [topic, setTopic] = useState('')
  const [selectedPersona, setPersona] = useState(persona)
  const [selectedScene, setScene] = useState(scene)
  const [scenario, setScenario] = useState<Scenario>('paper')
  const [depth, setDepth] = useState<TargetDepth>()
  const [action, setAction] = useState<keyof typeof actions | null>(null)
  const [error, setError] = useState('')
  const [retryPrepare, setRetryPrepare] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [created, setCreated] = useState<PreparedLesson | null>(null)
  const mounted = useRef(false)
  const operating = useRef(false)
  const pendingPreparation = useRef<{controller:AbortController; lesson?:PreparedLesson} | null>(null)
  const actionBar = useRef<HTMLDivElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const replyInput = useRef<HTMLTextAreaElement>(null)
  const conversation = useRef<HTMLDivElement>(null)
  const blocked = busy || restoring
  const courseId = view?.id
  const preparation = view?.preparation
  const awaitingPreparation = action === 'prepare'
  const trackingPreparation = awaitingPreparation || !!preparation
  const editable = !blocked && !unreadId && !preparation
  const ready = view?.decision.ready && view.phase === 'ready'
  const lesson = created ?? (view?.phase === 'lesson' ? {id:view.id, title:view.title} : null)
  const prepareLabel = preparation ? preparationLabels[preparation] : actions.prepare
  const progress = unreadId ? (action === 'restore' ? actions.restore : '') :
    awaitingPreparation ? '需几分钟，备好后进入课堂。' :
    action === 'resume' ? '课程已备好，正在读取课堂。' :
    preparation ? '可以关闭窗口，稍后回来继续。' :
    action ? actions[action] : lesson ? '这堂课已备好，无需重新备课。' : ''
  const lastMessage = view?.messages.at(-1)
  const unanswered = lastMessage?.role === 'user' ? lastMessage.content : ''
  const draftMessage = message.trim() || unanswered

  useEffect(() => {
    const controller = new AbortController()
    mounted.current = true
    if (savedId) {
      void getIntake(savedId, controller.signal).then(result => {
        setView(result)
        setUnreadId(null)
      }).catch(err => {
        if (controller.signal.aborted) return
        if (err instanceof RequestError && err.status === 404) {
          if (localStorage.getItem(draftKey) === savedId) localStorage.removeItem(draftKey)
          setUnreadId(null)
        } else setError('未能恢复上次的课前沟通，请重新读取草稿。')
      }).finally(() => {
        if (!controller.signal.aborted) setRestoring(false)
      })
    }
    return () => {
      mounted.current = false
      controller.abort()
    }
  }, [savedId])

  useEffect(() => {
    if (conversation.current) conversation.current.scrollTop = conversation.current.scrollHeight
  }, [view?.messages.length, direct])

  useLayoutEffect(() => {
    if (awaitingPreparation || action === 'resume' || preparation || error) {
      actionBar.current?.scrollIntoView({block:'nearest'})
    }
  }, [action, awaitingPreparation, preparation, error])

  useEffect(() => {
    if (!trackingPreparation || !courseId || unreadId) return
    const id = courseId
    const controller = new AbortController()
    let timer: number
    let failures = 0
    async function readPreparation() {
      try {
        const latest = await getIntake(id, controller.signal)
        if (controller.signal.aborted) return
        failures = 0
        setView(latest)
        const pending = pendingPreparation.current
        if (latest.phase === 'lesson' && pending) {
          // The server already created the session; stop waiting for the original response.
          pending.lesson = {id:latest.id, title:latest.title}
          pending.controller.abort()
        }
      } catch {
        if (!controller.signal.aborted && !awaitingPreparation && ++failures >= 2) {
          setUnreadId(id)
          setError('无法读取备课进度，请重新读取草稿。')
          return
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(readPreparation, 2500)
    }
    timer = window.setTimeout(readPreparation, 1200)
    return () => {controller.abort(); window.clearTimeout(timer)}
  }, [courseId, trackingPreparation, awaitingPreparation, unreadId])

  async function run(kind: keyof typeof actions, operation: () => Promise<void>) {
    if (blocked || operating.current) return
    operating.current = true
    onBusy(kind === 'prepare' || kind === 'resume' ? 'lesson' : 'intake')
    setAction(kind)
    setError('')
    setRetryPrepare(false)
    try { await operation() }
    catch (err) { if (mounted.current) setError(err instanceof Error ? err.message : '操作未完成。') }
    finally {
      operating.current = false
      if (mounted.current) {
        setAction(null)
        onBusy(null)
      }
    }
  }

  async function ensureIntake() {
    if (view) return view.id
    const draft = await startIntake()
    localStorage.setItem(draftKey, draft.course_id)
    setView(draft.view)
    return draft.course_id
  }

  async function refresh(id: string) {
    try {
      const latest = await getIntake(id)
      setView(latest)
      setUnreadId(null)
      return latest
    } catch (err) {
      if (err instanceof RequestError && err.status === 404) {
        if (localStorage.getItem(draftKey) === id) localStorage.removeItem(draftKey)
        setView(null)
        setUnreadId(null)
        return
      }
      setUnreadId(id)
      throw err
    }
  }

  function send(event: FormEvent) {
    event.preventDefault()
    const text = draftMessage
    if (!editable || !text) return
    void run('send', async () => {
      const id = await ensureIntake()
      try {
        const response = await sendIntakeMessage(id, text)
        setView(response.view)
        setMessage('')
        replyInput.current?.focus()
      } catch (err) {
        // The server records the learner message before asking the model.
        await refresh(id)
        throw err
      }
    })
  }

  function addFiles(files: File[]) {
    if (!editable || !files.length || lesson) return
    void run('upload', async () => {
      const id = await ensureIntake()
      const failures: string[] = []
      for (const file of files) {
        try { await uploadGrounding(file, {course_id:id}) }
        catch (err) { failures.push(file.name + '：' + (err instanceof Error ? err.message : '添加失败。')) }
      }
      // Attaching material invalidates the previous decision. Use the server's new state.
      await refresh(id)
      if (failures.length) throw Error(failures.join('；'))
    })
  }

  async function enter(prepared: PreparedLesson) {
    if (!mounted.current) return
    setCreated(prepared)
    setAction('resume')
    const opened = await onEnter(prepared.id, prepared.displayScene)
    if (opened && localStorage.getItem(draftKey) === courseId) localStorage.removeItem(draftKey)
  }

  function prepare() {
    if (!courseId || !editable || !ready) return
    void run('prepare', () => prepareDraft(courseId))
  }

  function confirmDraft(confirmation: IntakeConfirmation) {
    if (!courseId || !editable || !view?.recovery) return
    void run('prepare', async () => {
      try {
        const confirmed = await confirmIntake(courseId, confirmation)
        if (mounted.current) setView(confirmed)
      } catch (err) {
        await refresh(courseId)
        throw err
      }
      await prepareDraft(courseId)
    })
  }

  async function prepareDraft(courseId: string) {
    const latest = await refresh(courseId)
    if (!mounted.current) return
    if (!latest) throw Error('找不到原来的课前记录，请重新确认学习目标。')
    if (latest.phase === 'lesson') {
      await enter({id:latest.id, title:latest.title})
      return
    }
    if (latest.preparation) return
    if (latest.phase !== 'ready' || !latest.decision.ready) throw Error('本课学习计划已更新，请先确认学习目标和资料。')

    let prepared: PreparedLesson
    const pending: NonNullable<typeof pendingPreparation.current> = {controller:new AbortController()}
    pendingPreparation.current = pending
    try {
      const {session} = await prepareIntake(courseId, persona, scene, pending.controller.signal)
      prepared = {id:session.session_id, title:session.topic}
    } catch (err) {
      if (!mounted.current) return
      if (pending.lesson) prepared = pending.lesson
      else {
        // A lost response may already have created the lesson. Confirm the same draft before retrying.
        const current = await refresh(courseId).catch(() => {throw Error('无法确认备课是否完成，请先重新读取草稿。')})
        if (!mounted.current) return
        if (current?.phase === 'lesson') prepared = {id:current.id, title:current.title}
        else if (current?.preparation) return
        else {
          setRetryPrepare(current?.phase === 'ready')
          throw err
        }
      }
    } finally {
      pendingPreparation.current = null
    }
    await enter(prepared)
  }

  function skip() {
    if (!topic.trim()) {
      const initialTopic = view?.messages.some(item => item.role === 'user') ? view.title : message.trim()
      setTopic(initialTopic)
    }
    setScenario(view?.decision.scenario ?? view?.recovery?.scenario ?? scenario)
    setDepth(view?.decision.target_depth ?? view?.recovery?.target_depth ?? depth)
    setError('')
    setDirect(true)
  }

  function openDirect(event: FormEvent) {
    event.preventDefault()
    if (!editable || !topic.trim()) return
    void run('direct', async () => {
      const {session} = await createSession(topic.trim(), selectedPersona,
        selectedScene,
        {scenario, target_depth:depth, source_doc_ids:view?.source_doc_ids ?? []})
      await enter({id:session.session_id, title:session.topic, displayScene:selectedScene})
    })
  }

  const feedback = <div className="setup-action-feedback">
    <p role="status">{progress}</p>
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>

  return <div className="setup-fields">
    {restoring ? <p role="status">正在恢复上次的课前沟通…</p> : unreadId ?
      <div className="setup-action-bar" ref={actionBar}>
        {feedback}
        <button className="button" disabled={blocked} onClick={() => void run('restore', async () => {await refresh(unreadId)})}>
          重新读取草稿
        </button>
      </div> : lesson && action !== 'prepare' ?
      <>
        <h3>{lesson.title}</h3>
        <div className="setup-action-bar" ref={actionBar}>
          {feedback}
          <button className={action === 'resume' ? 'primary setup-progress-button' : 'primary'} disabled={blocked}
            onClick={() => void run('resume', () => enter(lesson))}>
            {action === 'resume' ? <><Clock3/>{actions.resume}</> : <><BookOpenCheck/>继续进入课堂</>}
          </button>
        </div>
      </> : <>
        {direct ? <form id="direct-course" className="setup-fields" onSubmit={openDirect}>
          <button type="button" className="button" style={{justifySelf:'start'}} disabled={!editable}
            onClick={() => {setError(''); setDirect(false)}}><ArrowLeft/>返回课前沟通</button>
          <label>今天想学什么？<input autoFocus value={topic} disabled={!editable} onChange={event => setTopic(event.target.value)}
            placeholder="例如：理解缩放点积注意力"/></label>
          <div className="setup-options">
            <label>授课老师<select value={selectedPersona} disabled={!editable} onChange={event => setPersona(event.target.value)}>
              {choices.personas.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></label>
            <label>课堂背景<select value={selectedScene} disabled={!editable} onChange={event => setScene(event.target.value)}>
              {choices.scenes.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></label>
            <label>学习场景<select value={scenario} disabled={!editable} onChange={event => setScenario(event.target.value as Scenario)}>
              {Object.entries(scenarioOptions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
            <label>目标深度<select value={depth ?? ''} disabled={!editable} onChange={event => {
              const value = event.target.value as TargetDepth | ''
              setDepth(value || undefined)
            }}>
              <option value="">使用个人默认设置</option>
              {Object.entries(depthOptions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
          </div>
        </form> : <>
          <div>
            <h3>先聊聊这节课想学什么</h3>
            <p>聊清目标、材料和起点后，由{choices.personas.find(item => item.id === persona)?.name ?? '默认老师'}授课。</p>
          </div>
          <div ref={conversation} role="log" aria-label="课前沟通" style={{
            display:'grid', gap:'var(--space-2)', maxBlockSize:'min(15rem, 28dvh)', overflowY:'auto',
          }}>
            {view ? view.messages.map((item, index) => <div key={index} style={{
              padding:'var(--space-2) var(--space-3)', background:'var(--color-canvas)',
              borderRadius:'var(--radius-sm)', justifySelf:item.role === 'user' ? 'end' : 'stretch',
              maxInlineSize:item.role === 'user' ? '90%' : '100%', minInlineSize:0,
            }}>
              {item.role !== 'system' && <div className="eyebrow">{item.role === 'user' ? '我' :
                !item.speaker?.trim() || item.speaker === '教研员' ? '备课助手' : item.speaker}</div>}
              <div className="classroom-rich-text"><MarkdownText source={item.content}/></div>
            </div>) : <p>这次想学什么？学完希望能做什么？也可以先添加一份资料。</p>}
          </div>
          {view?.recovery && <IntakeRecoveryForm key={view.id + view.updated_at}
            draft={view.recovery} updatedAt={view.updated_at} editable={editable} onConfirm={confirmDraft}/>}
          <form onSubmit={send} className="setup-fields">
            <textarea ref={replyInput} aria-label="回复备课助手" value={message} rows={2} readOnly={!editable}
              onKeyDown={event => submitTextarea(event, editable && !!draftMessage)}
              onChange={event => setMessage(event.target.value)} placeholder="例如：我学过矩阵，想会用特征值判断哪些方向只会缩放。"/>
            <button type="submit" className={ready || view?.recovery ? 'button' : 'primary'} style={{justifySelf:'end'}} disabled={!editable || !draftMessage}
              title={unanswered && !message.trim() ? '重试上一条（Ctrl+Enter）' : '发送（Ctrl+Enter）'}>
              <Send/>{unanswered && !message.trim() ? '重试上一条' : '发送'}
            </button>
          </form>
          {view && (view.decision.goal || view.decision.level) && <section aria-label="本课学习计划" className="setup-fields learning-contract">
            <h3>本课学习计划 · {ready ? '已确认' : '整理中'}</h3>
            <dl>
              <dt className="eyebrow">目标</dt><dd>{view.decision.goal || '待确认'}</dd>
              <dt className="eyebrow">学习起点</dt><dd>{view.decision.level || '待确认'}</dd>
            </dl>
          </section>}
        </>}
        <div className="setup-fields" style={{
          padding:'var(--space-3)', border:'var(--line-thin) dashed var(--color-border)', borderRadius:'var(--radius-sm)',
          background:dragging ? 'var(--color-canvas)' : undefined,
        }} onDragOver={event => {
          event.preventDefault()
          event.dataTransfer.dropEffect = editable ? 'copy' : 'none'
          if (editable) setDragging(true)
        }} onDragLeave={() => setDragging(false)} onDrop={event => {
          event.preventDefault()
          setDragging(false)
          addFiles(Array.from(event.dataTransfer.files))
        }}>
          <div className="inline-actions">
            <button type="button" className="button" disabled={!editable} onClick={() => fileInput.current?.click()}>
              <Paperclip/>添加资料
            </button>
            <span>可拖入 PDF、MD 或 TXT</span>
          </div>
          <input ref={fileInput} type="file" accept=".pdf,.md,.txt" multiple hidden onChange={event => {
            addFiles(Array.from(event.target.files ?? []))
            event.target.value = ''
          }}/>
          {(view?.attached_materials.length ?? 0) > 0 && <ul aria-label="已添加资料">
            {view?.attached_materials.map(item => <li key={item.doc_id} className="inline-actions">
              <FileText/><span style={{overflowWrap:'anywhere'}}>{item.title}</span>
            </li>)}
          </ul>}
        </div>
        <div className="setup-action-bar" ref={actionBar}>
          {progress || error ? feedback : !direct && !ready ?
            <p className="setup-action-feedback">聊清学习目标和起点后，即可一键备课。</p> : null}
          <div className="inline-actions">
            {!direct && <button type="button" className="button" disabled={!editable} onClick={skip}>
              跳过直接开课
            </button>}
            {direct ? <button type="submit" className="primary" form="direct-course" disabled={!editable || !topic.trim()}>
              <Plus/>{action === 'direct' ? actions.direct : '确认主题并开课'}
            </button> : (!view?.recovery || trackingPreparation) && <button type="button" className={trackingPreparation ? 'primary setup-progress-button' : 'primary'}
              disabled={!editable || !ready} onClick={prepare}>
              {trackingPreparation ? <><Clock3/>{prepareLabel}</> : <><BookOpenCheck/>{retryPrepare ? '重试备课' : '一键备课开讲'}</>}
            </button>}
          </div>
        </div>
      </>}
  </div>
}
