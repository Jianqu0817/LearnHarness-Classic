import {useEffect, useLayoutEffect, useRef, useState} from 'react'
import {m} from 'motion/react'
import {
  AlertCircle, ArrowLeft, ArrowRight, Calculator, Check, ChevronDown, ChevronLeft, ChevronUp, CircleCheck, CircleHelp, FileText,
  Files, Globe2, History, KeyboardOff, Lightbulb, MessageCircleQuestion, MessagesSquare, Milestone,
  RotateCcw, Send, SkipForward, Sparkles, Volume2,
} from 'lucide-react'
import {Bar, BusyPill, Button, Confirm, Fold, MiniZ, Modal, Rich, Toggle, useExcerpt, useSchool} from './components.tsx'
import {jobLabel} from './classroom.ts'
import {title, type Course, type Job} from './library.ts'
import type {Step} from './engine/index.ts'
import type {Calculation} from './engine/calculator.ts'
import {SPRING_SMOOTH} from './ui/Motion.tsx'
import {AnswerReceipt, Board} from './ui/Board.tsx'
import {StepDeck} from './ui/StepDeck.tsx'
import './styles/classroom.css'

const stageNames = ['示范', '练习', '迁移']

export function Interrupted({course}: {course: Course}) {
  const app = useSchool()
  const {job, id} = course
  if (!job || app.state.busy?.courseId === id) return null
  return <section className="interrupted stack tight">
    <h4><AlertCircle size={17}/>{jobLabel(job)}未完成</h4>
    <p>{job.error || '上次请求中断。'} 不会自动重发，重试可能再次计费。</p>
    {job.partial && <Fold title="已收到的片段 · 未写入课堂"><p className="pre">{job.partial}</p></Fold>}
    <div className="line">
      <Button className="small" onClick={() => app.amend(id, {job: undefined})}>放弃这次请求</Button>
      <Button className="small primary" disabled={!!app.state.busy} onClick={() => app.classroom.perform(id, job)}>
        <RotateCcw size={15}/>重试{jobLabel(job)}
      </Button>
    </div>
  </section>
}

export function DraftPreview({job}: {job?: Job}) {
  if (!job?.partial) return null
  const action = job.kind === 'next' || job.kind === 'answer' || job.kind === 'hint' ? '组织板书' : jobLabel(job)
  return <div className="draft-preview glass">
    <h4><i className="status-dot connected"/>{job.kind !== 'assess' && '小Z '}正在{action} · 未定稿预览</h4>
    <p className="pre">{job.partial}</p>
  </div>
}

function EndLesson({course, close}: {course: Course; close: () => void}) {
  const app = useSchool()
  const {grading} = app.data.prefs
  const automatic = grading === 'auto' && app.connected
  if (grading !== 'ask') return <Confirm
    title="现在下课？" label={automatic ? '下课并评课' : '保存小结'} close={close}
    onConfirm={() => app.classroom.finish(course, grading, false)}>
    <p>{automatic ? '按你的设置，下课后将请求模型独立评课。' : '先在本机保存课堂和作答，以后可以单独评课。'}</p>
    <p>未完成的题目不会记为掌握。</p>
  </Confirm>
  return <Modal title="下课后，何时评课？" close={close}>
    <p>评课会额外调用一次模型，根据实际作答生成反馈{course.input.temporary ? '。临时课不写入画像。' : '、学习画像和复习卡。'}</p>
    <p className="sub">这次选择会记住，之后可在「我的」更改。未完成的题目不会记为掌握。</p>
    <Button className="primary" disabled={!app.connected} onClick={() => app.classroom.finish(course, 'auto', true)}>每次下课自动评课</Button>
    <Button className="secondary" onClick={() => app.classroom.finish(course, 'manual', true)}>先保存，之后手动评课</Button>
  </Modal>
}

function ClassroomBar({course, onEnd}: {course: Course; onEnd: () => void}) {
  const app = useSchool()
  const {lesson, cursor, id} = course
  const step = lesson?.steps[cursor]
  const timeline = () => app.push({name: 'timeline', courseId: id})
  return <div className="class-head">
    <Bar title={title(course)}>
      <Button className="icon" aria-label="材料与联网" onClick={() => app.push({name: 'sources', courseId: id})}>
        <Files size={20}/>{course.online && <i className="online-dot"/>}
      </Button>
      {step && <>
        <Button aria-label="课堂记录" className="icon" onClick={timeline}><History size={20}/></Button>
        {course.ended ? <Button className="small" onClick={() => app.push({name: 'summary', courseId: id})}>小结</Button> :
          <Button className="small" haptic="light" disabled={!!app.state.busy} onClick={onEnd}>下课</Button>}
      </>}
    </Bar>
    {step && lesson && <div className="class-progress">
      {stageNames.map((name, i) =>
        <span key={name} aria-current={i === step.stage ? 'step' : undefined} className={i <= step.stage ? 'seen' : ''}>
          {i < step.stage && <Check size={13}/>}{name}
        </span>)}
      <Button aria-label="按步数查看课堂记录" className="step-number" onClick={timeline}>
        {cursor + 1} <span>/ {lesson.steps.length}</span>
      </Button>
    </div>}
  </div>
}

function Planning({course, working}: {course: Course; working: boolean}) {
  const app = useSchool()
  const {lesson, id} = course
  return <main className="scroll pad stack planning">
    <div className="portrait-large"><MiniZ mood={working ? 'explaining' : 'neutral'} talk={working}/></div>
    <section className="card stack tight">
      <span className="pill"><Milestone size={15}/>{working ? '正在备课' : lesson ? '课纲已保存' : '准备开课'}</span>
      <h2>{title(course)}</h2>
      {(lesson?.objective || course.input.goal) && <p>{lesson?.objective || course.input.goal}</p>}
    </section>
    <div className="stack tight">
      {stageNames.map((name, i) => {
        const plan = lesson?.stages[i]
        return <m.div key={name} className="glass plan-step line" initial={{opacity: 0, y: 9}}
          animate={{opacity: 1, y: 0}} transition={{...SPRING_SMOOTH, delay: i * .07}}>
          <span className="pill">{name}</span>
          {plan ? <div className="grow"><b>{plan.title}</b><p className="sub">{plan.goal}</p></div>
            : <span className="skeleton grow" aria-hidden="true"/>}
        </m.div>
      })}
    </div>
    {working && <DraftPreview job={course.job}/>}
    <Interrupted course={course}/>
    {!course.job && !working && <Button className="primary" disabled={!!app.state.busy} haptic="medium"
      onClick={() => app.classroom.perform(id, {kind: lesson ? 'next' : 'prepare'})}>{lesson ? '开始讲解' : '开始备课'}</Button>}
    {course.attachments.map(a => <Button key={a.id} onClick={() => app.openFile(app.file(a.id), id)}>
      <Files size={18}/>{app.file(a.id).title}
    </Button>)}
  </main>
}

function Speaker({step, cursor, answering}: {step: Step; cursor: number; answering: boolean}) {
  const app = useSchool()
  const [size, setSize] = useState<'auto' | 'large' | 'small'>('auto')
  const [speaking, talk] = useState(true)
  const [sound, setSound] = useState(false)
  const [expanded, expand] = useState(false)
  const [overflow, setOverflow] = useState(false)
  const lines = useRef<HTMLDivElement>(null)
  const reading = useRef(0)
  const pending = !!app.state.busy && !app.state.keyboard
  const big = size === 'large' || (size === 'auto' && !answering &&
    (cursor === 0 || step.mood === 'encouraging' || step.mood === 'empathetic'))

  useEffect(() => {
    talk(true)
    setSound(false)
    expand(false)
    const timer = setTimeout(() => talk(false), Math.min(10000, step.say.length * 145))
    return () => { clearTimeout(timer); reading.current++ }
  }, [cursor, step.say])
  useEffect(() => {
    if (!pending || !sound) return
    reading.current++
    setSound(false)
    void app.phone('quiet', null)
  }, [app, pending, sound])
  useLayoutEffect(() => {
    const body = lines.current
    if (!body || expanded) return
    const speech = body.firstElementChild as HTMLElement
    const stage = body.closest('.speaker')!
    const observer = new ResizeObserver(() => {
      const height = parseFloat(getComputedStyle(speech).lineHeight)
      const budget = stage.clientHeight - 65
      const count = Math.max(1, Math.floor(budget / height))
      speech.style.webkitLineClamp = String(count)
      setOverflow(speech.scrollHeight > speech.clientHeight + 2)
    })
    observer.observe(body)
    observer.observe(stage)
    return () => observer.disconnect()
  }, [cursor, expanded, pending])
  function readAloud() {
    const requestId = ++reading.current
    if (sound) {
      setSound(false)
      void app.phone('quiet', null)
      return
    }
    setSound(true)
    void app.phone('speak', {text: step.say}).catch(error => app.fail(error))
      .finally(() => {if (reading.current === requestId) setSound(false)})
  }
  return <m.aside className={'speaker' + (expanded ? ' expanded' : '')} initial={false}
    animate={{height: expanded ? '35vh' : big ? '22vh' : '17.5vh'}} transition={SPRING_SMOOTH}>
    <Button className="avatar" aria-label={big ? '缩小小Z' : '放大小Z'} haptic="light"
      onClick={() => setSize(big ? 'small' : 'large')} initial={false}
      animate={{width: big ? '39%' : '30%'}} transition={SPRING_SMOOTH}>
      <MiniZ mood={step.mood} talk={speaking || sound}/>
    </Button>
    {pending ? <div className="speaker-busy"><BusyPill/></div> : <div className="bubble glass">
      <div className="line bubble-title">
        <b>小Z</b>
        <Button className="icon" aria-label={sound ? '停止朗读' : '朗读讲解'} onClick={readAloud}>
          {sound ? <span className="sound-bars"><i/><i/><i/></span> : <Volume2 size={16}/>}
        </Button>
        {(expanded || overflow) && <Button className="more-dialogue" aria-expanded={expanded}
          haptic="light" onClick={() => expand(!expanded)}>
          {expanded ? <>收起<ChevronDown size={13}/></> : <>展开<ChevronUp size={13}/></>}
        </Button>}
      </div>
      <div ref={lines} key={cursor} className="scroll bubble-lines"><Rich text={step.say}/></div>
    </div>}
  </m.aside>
}

function CompareBoard({courseId, step}: {courseId: string; step: Step}) {
  const [open, toggle] = useState(false)
  return <>
    <div className="line compare-tab">
      <h4 className="grow"><CircleHelp size={17}/>当前题目</h4>
      <Button className="small" aria-expanded={open} haptic="light" onPointerDown={e => e.preventDefault()}
        onClick={() => toggle(!open)}>
        {open ? <>收起板书<ChevronUp size={15}/></> : <>对照本步板书<ChevronDown size={15}/></>}
      </Button>
    </div>
    <div className={'scroll compare-question' + (open ? ' comparing' : '')}><Rich text={step.question!}/></div>
    {open && <m.div className="scroll board-flow compare-paper" initial={{opacity: 0, y: 5}}
      animate={{opacity: 1, y: 0}} transition={{duration: .17}}>
      <Board courseId={courseId} step={step} hideQuestion/>
    </m.div>}
  </>
}

function AskButton({course, selection}: {course: Course; selection: string}) {
  const app = useSchool()
  return <Button className={'ask-button' + (selection ? ' primary excerpt' : ' light')} haptic={selection ? 'medium' : 'light'}
    disabled={!!app.state.busy} onPointerDown={e => e.preventDefault()}
    onClick={() => app.classroom.openSide(course, selection || undefined)}>
    <MessageCircleQuestion size={18}/>{selection ? '摘录追问' : '追问'}
  </Button>
}

export function Classroom({course}: {course: Course}) {
  const app = useSchool()
  const logic = app.classroom
  const {id, cursor, lesson, answer, ended, job} = course
  const step = lesson?.steps[cursor]
  const last = !!lesson && cursor === lesson.steps.length - 1
  const {keyboard, busy} = app.state
  const working = busy?.courseId === id
  const interrupted = !!job && !working
  const [end, ask] = useState(false)
  const [skip, confirm] = useState(false)
  const [typing, edit] = useState(false)
  const board = useRef<HTMLElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const keyboardWasOpen = useRef(keyboard)
  const answering = !ended && last && lesson?.phase === 'answer'
  const focused = answering && !interrupted && (keyboard || typing)
  const selection = useExcerpt(board, id + cursor + focused)
  const bar = <ClassroomBar course={course} onEnd={() => ask(true)}/>

  useLayoutEffect(() => {
    const {routes} = app.state
    const source = routes[routes.length - 2]?.name
    if (source === 'profile' || source === 'summary') {
      const receipt = board.current?.querySelector<HTMLElement>('.answer-log')
      if (receipt) receipt.scrollIntoView({block: 'nearest'})
    }
  }, [app, id])
  useEffect(() => {
    edit(false)
  }, [cursor])
  useEffect(() => {
    // Android's Back key can dismiss the IME without blurring the textarea.
    if (keyboardWasOpen.current && !keyboard) input.current?.blur()
    keyboardWasOpen.current = keyboard
  }, [keyboard])
  useLayoutEffect(() => {
    if (interrupted || working && job?.partial) {
      const area = board.current
      const panel = area?.querySelector<HTMLElement>('.interrupted, .draft-preview')
      if (area && panel) area.scrollTop = panel.offsetTop - 10
    }
  }, [interrupted, working, !!job?.partial, cursor])

  if (!lesson || !step) return <section className="screen classroom">{bar}<Planning course={course} working={working}/></section>
  const attempt = lesson.attempts.find(a => a.step === cursor)
  const stageTitle = lesson.stages[step.stage].title
  const context = stageTitle.trim() === step.title.trim() ? stageNames[step.stage] + ' · 第 ' + (cursor + 1) + ' 步' : stageTitle
  const generate = last && !ended && lesson.phase === 'next'
  const nextLabel = !last ? '下一步' : ended ? '看小结' : lesson.phase === 'assess' ? '完成本课' : '继续生成'
  function next() {
    if (!last) logic.turn(course, cursor + 1)
    else if (ended) app.push({name: 'summary', courseId: id})
    else if (lesson?.phase === 'assess') ask(true)
    else if (generate) void logic.perform(id, {kind: 'next'})
  }
  function submit() {
    if (busy || !answer.trim()) return
    input.current?.blur()
    edit(false)
    void logic.perform(id, {kind: 'answer', text: answer})
  }
  const pending = last && interrupted
  return <section className={'screen classroom' + (focused ? ' typing' : answering ? ' answering' : '')}>
    {!focused && bar}
    <StepDeck board={board} course={course} focused={focused}>
      {focused && step.question ? <CompareBoard courseId={id} step={step}/> : <>
        <div className="step-kicker"><i aria-hidden="true"/><span className="ellipsis">{context}</span></div>
        <Board courseId={id} step={step}/>
        {attempt && <AnswerReceipt attempt={attempt}/>}
        {working && <DraftPreview job={job}/>}
        <Interrupted course={course}/>
      </>}
    </StepDeck>
    {!focused && <Speaker cursor={cursor} answering={answering} step={step}/>}
    <footer className="dock class-actions">
      {answering && !pending && <div className="line answer">
        {focused && <Button className="icon" aria-label="收起输入" onPointerDown={e => e.preventDefault()}
          onClick={() => {input.current?.blur(); edit(false)}}><KeyboardOff size={19}/></Button>}
        <textarea ref={input} rows={focused ? 3 : answer.length > 17 || answer.includes('\n') ? 2 : 1} value={answer} disabled={!!busy}
          onFocus={() => {edit(true); void app.phone('quiet', null)}} onBlur={() => edit(false)}
          aria-label="我的回答" placeholder="写下你的想法…" onChange={e => app.amend(id, {answer: e.target.value})}/>
        <Button aria-label="提交作答" haptic="medium" disabled={!!busy || !answer.trim()} className="primary send"
          onPointerDown={e => e.preventDefault()} onClick={submit}><Send size={19}/></Button>
      </div>}
      {!focused && <div className="line controls">
        <Button className="icon prev-step" aria-label="上一步" haptic="light" disabled={!!busy || cursor === 0}
          onClick={() => logic.turn(course, cursor - 1)}><ChevronLeft size={22}/></Button>
        <AskButton course={course} selection={selection}/>
        {pending ? <Button className="grow resume-job" onClick={() =>
          board.current?.querySelector('.interrupted')?.scrollIntoView({block: 'nearest'})}>
          <AlertCircle size={16}/>查看中断
        </Button> : answering ? <>
          <Button className="light" disabled={!!busy} onClick={() => logic.perform(id, {kind: 'hint'})}>
            <Lightbulb size={17}/>提示{lesson.hint > 0 && <span className="hint-count">{lesson.hint}</span>}
          </Button>
          <Button className="light" disabled={!!busy} onClick={() => confirm(true)}><SkipForward size={16}/>跳过</Button>
        </> : <Button className={'primary grow next-step' + (generate ? ' generate' : '')}
          aria-label={nextLabel} haptic={generate ? 'medium' : 'light'} disabled={!!busy} onClick={next}>
          {nextLabel}{generate ? <><Sparkles size={16}/><span className="request-label">调用模型</span></> : last && (ended || lesson.phase === 'assess')
            ? <CircleCheck size={18}/> : <ArrowRight size={18}/>}
        </Button>}
      </div>}
    </footer>
    {end && <EndLesson course={course} close={() => ask(false)}/>}
    {skip && <Confirm title="跳过这道题？" label="跳过" close={() => confirm(false)} onConfirm={() => {
      confirm(false)
      void logic.skip(course)
    }}>跳过不调用模型，也不计入掌握证据。</Confirm>}
  </section>
}

function MathSheet({course, close}: {course: Course; close: () => void}) {
  const app = useSchool()
  const [expression, setExpression] = useState('')
  const [answer, setAnswer] = useState('')
  const [running, setRunning] = useState(false)
  const pending = !course.ended && course.lesson?.phase === 'answer'
  async function run(action: Calculation) {
    setRunning(true)
    try {
      const {calculate} = await import('./engine/calculator.ts')
      const result = calculate(expression, action)
      app.classroom.markMathHelp(course.id)
      setAnswer(result)
    } catch (error) {
      setAnswer(error instanceof Error && /[一-龥]/.test(error.message) ? error.message : '无法处理这个算式，请检查输入。')
    } finally {
      setRunning(false)
    }
  }
  const disabled = running || !expression.trim()
  return <Modal title="本机计算" close={close}>
    <label>算式
      <input value={expression} disabled={running} autoCapitalize="none" autoCorrect="off" spellCheck={false}
        placeholder="如 (2+3)^2、x^2 + 3*x" maxLength={120}
        onChange={event => {setExpression(event.target.value); setAnswer('')}}/>
    </label>
    <div className="line">
      <Button className="primary grow" disabled={disabled} onClick={() => run('value')}>计算</Button>
      <Button className="grow" disabled={disabled} onClick={() => run('simplify')}>化简</Button>
      <Button className="grow" disabled={disabled} onClick={() => run('derivative')}>对 x 求导</Button>
    </div>
    {answer && <p className="pre selectable" role="status">{answer}</p>}
    <p className="sub">支持四则、乘方、sqrt、sin、cos、log 等，角度用弧度。化简后仍需遵守原式定义域。</p>
    <p className="sub">算式和结果不发送给模型。{pending && '计算后，当前待答题会标记为使用过辅助工具。'}</p>
  </Modal>
}

export function Side({course}: {course: Course}) {
  const app = useSchool()
  const thread = course.threads.find(t => t.id === app.route.threadId)!
  const log = useRef<HTMLElement>(null)
  const pinned = useRef(true)
  const [replace, ask] = useState(false)
  const [showMath, setMath] = useState(false)
  const busy = !!app.state.busy
  const step = course.lesson!.steps[thread.step]
  const latest = [...thread.messages].reverse().find(m => m.role === 'user')
  const origin = thread.origin
  const previous = app.state.routes[app.state.routes.length - 2]?.name
  const destination = previous === 'timeline' ? '记录' : origin ? '原文' : '原步'
  const writing = app.state.busy?.courseId === course.id && course.job?.threadId === thread.id
  const partial = writing ? course.job?.partial : undefined
  useLayoutEffect(() => {
    const area = log.current
    if (area && pinned.current) area.scrollTop = area.scrollHeight
  }, [thread.messages.length, app.state.keyboard, partial, writing])
  function spinOff() {
    const prompt = thread.draft.trim() || latest?.text || thread.selection || step.title
    const text = thread.selection && prompt !== thread.selection ? prompt + '\n摘录：' + thread.selection : prompt
    app.newDraft(app.classroom.followup(course, text, origin))
  }
  function send() {
    pinned.current = true
    void app.classroom.perform(course.id, {kind: 'chat', text: thread.draft, threadId: thread.id})
  }
  return <section className="screen side-page">
    <Bar title="旁聊">
      <Button className="small" disabled={busy} onClick={() => setMath(true)}><Calculator size={16}/>计算</Button>
      <Button className="small" disabled={busy} onClick={() => {
        if (app.data.draft.input.topic || app.data.draft.attachments.length) ask(true)
        else spinOff()
      }}>另开一课</Button>
    </Bar>
    <main ref={log} className="scroll pad stack side-log" onScroll={e => {
      const el = e.currentTarget
      pinned.current = el.scrollHeight - el.clientHeight - el.scrollTop < 56
    }}>
      <div className="glass side-context">
        <div className="line"><span className="pill">第 {thread.step + 1} 步</span><b className="grow">{step.title}</b></div>
        {origin && <p className="sub"><FileText size={14}/>{app.file(origin.id).title} · 第 {origin.page} 页</p>}
        {thread.selection && <blockquote className="scroll selectable">{thread.selection}</blockquote>}
        <small><MessagesSquare size={14}/>仅留旁聊 · 不计作答</small>
      </div>
      {!thread.messages.length && !writing && <div className="empty side-empty">
        <MessageCircleQuestion size={34}/><h3>哪一步让你犹豫了？</h3><p>问完还能回到这里，主课进度不变。</p>
      </div>}
      {thread.messages.map((message, i) => <m.div key={i} className={'message ' + message.role}
        initial={{opacity: 0, y: 8}} animate={{opacity: 1, y: 0}} transition={SPRING_SMOOTH}>
        {message.role === 'assistant' ? <Rich text={message.text}/> : <p className="pre">{message.text}</p>}
      </m.div>)}
      {writing && <>
        <div className="message user pre">{course.job?.text}</div>
        <div className="message assistant pre streaming" aria-label="旁聊回复生成中">
          <small>正在回复 · 未定稿</small>{partial}<i aria-hidden="true"/>
        </div>
      </>}
      <Interrupted course={course}/>
    </main>
    <footer className="dock class-actions side-actions">
      <div className="line answer">
        <textarea aria-label="追问内容" rows={2} value={thread.draft} disabled={busy} placeholder="写下你的问题…"
          onChange={e => app.amendThread(course.id, thread.id, {draft: e.target.value})}/>
        <Button className="primary send" aria-label="发送追问" disabled={busy || !thread.draft.trim()}
          haptic="medium" onClick={send}><Send size={19}/></Button>
      </div>
      <div className="line controls">
        <Button className="light" haptic="light" onClick={() => app.back()}><ArrowLeft size={17}/>返回{destination}</Button>
        <Button className="light" onClick={() => app.push({name: 'sources', courseId: course.id})}><Globe2 size={17}/>来源</Button>
        <span className="line"><small>联网</small>
          <Toggle label="允许本课联网" value={course.online} onChange={v => app.classroom.setOnline(course,v)}/>
        </span>
      </div>
    </footer>
    {showMath && <MathSheet course={course} close={() => setMath(false)}/>}
    {replace && <Confirm title="用追问替换开课草稿？" label="替换草稿" danger close={() => ask(false)}
      onConfirm={spinOff}>现有草稿将被替换，材料原件仍在课库。</Confirm>}
  </section>
}

export function Timeline({course}: {course: Course}) {
  const app = useSchool()
  const lesson = course.lesson!
  function jump(index: number) {
    app.classroom.turn(course, index)
    app.navigate([{name: 'learn'}, {name: 'classroom', courseId: course.id}])
  }
  return <section className="screen">
    <Bar title="课堂记录"/>
    <main className="scroll pad stack timeline-page">
      <div className="card stack tight">
        <span className="pill"><Milestone size={15}/>本课目标</span>
        <h2>{title(course)}</h2><p>{lesson.objective}</p>
      </div>
      <div className="glass timeline-plan">
        {lesson.stages.map((stage, i) => <Fold key={i} title={<>{stageNames[i]} · {stage.title}</>}>
          <p>{stage.goal}</p><p className="sub">{stage.check}</p>
        </Fold>)}
      </div>
      <div className="timeline-steps stack">
        {lesson.steps.map((step, i) => {
          const attempt = lesson.attempts.find(a => a.step === i)
          return <article className="card compact board-flow" key={i} aria-current={course.cursor === i ? 'step' : undefined}>
            <Button className="bare timeline-jump" haptic="light" onClick={() => jump(i)}>
              第 {i + 1} 步{course.cursor === i && <span className="pill">当前</span>}
              <ArrowRight size={17}/>
            </Button>
            <Board courseId={course.id} step={step}/>
            <div className="timeline-say"><b>小Z</b><Rich text={step.say}/></div>
            {attempt && <AnswerReceipt attempt={attempt}/>}
            {course.threads.filter(t => t.step === i && (t.messages.length || t.draft)).map(t => <Button key={t.id}
              className="link timeline-thread" onClick={() => app.push({name: 'side', courseId: course.id, threadId: t.id})}>
              <MessageCircleQuestion size={17}/><span className="ellipsis">{t.messages[0]?.text || t.draft}</span>
            </Button>)}
          </article>
        })}
      </div>
    </main>
  </section>
}
