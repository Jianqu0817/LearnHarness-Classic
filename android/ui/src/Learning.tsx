import {useEffect, useLayoutEffect, useRef, useState} from 'react'
import {AnimatePresence, m, useIsPresent} from 'motion/react'
import {
  ArrowRight, BookOpen, BookmarkCheck, CalendarCheck, Check, ChevronRight, CircleCheck, ClipboardCheck,
  FileText, Globe2, History, Layers, Lightbulb, MessageSquareText, Pencil, Quote, RotateCcw,
  Search, Smartphone, Sparkles, Target, Trash2,
} from 'lucide-react'
import {Bar, Button, Confirm, External, Fold, MiniZ, Modal, Rich, Row, Toggle, date, useSchool} from './components.tsx'
import {DraftPreview, Interrupted} from './Classroom.tsx'
import {dueCards, title, type Course} from './library.ts'
import type {Evidence, Lesson, ReviewCard} from './engine/index.ts'
import {SPRING_SMOOTH, useQuietMotion} from './ui/Motion.tsx'
import './styles/learning.css'

export function Sources({course}: {course: Course}) {
  const app = useSchool()
  const logic = app.classroom
  const [query, setQuery] = useState('')
  const lastCount = course.searchResult?.urls.length
  const selected = course.selectedUrls.length
  return <section className="screen">
    <Bar title="材料与来源"/>
    <main className="scroll pad stack">
      {course.attachments.length > 0 && <section className="glass source-files">
        <h3>本课材料</h3>
        {course.attachments.map(a => {
          const file = app.file(a.id)
          return <Row key={a.id} name={file.title} icon={<FileText/>}
            desc={file.kind === 'image' ? '照片 · 查看补录' :
              '允许读取第 ' + (a.from === a.to ? a.from : a.from + '–' + a.to) + ' 页'}
            onClick={() => app.openFile(file, course.id)}/>
        })}
      </section>}
      <section className="glass source-search">
        <Row name="允许本课联网" icon={<Globe2/>} desc={course.online ? undefined : '已停止对外检索，历史来源仍可回看。'}>
          <Toggle label="允许本课联网" value={course.online} onChange={online => logic.setOnline(course, online)}/>
        </Row>
        {course.online && <>
          <form className="line" role="search" onSubmit={event => {
            event.preventDefault()
            event.currentTarget.querySelector('input')?.blur()
            void logic.search(course, query)
          }}>
            <Search size={18}/>
            <input className="grow" aria-label="检索关键词" placeholder="关键词、论文题目或编号" value={query}
              enterKeyHint="search" maxLength={180} onChange={e => setQuery(e.target.value)}/>
            <Button type="submit" className="primary small" disabled={!!app.state.busy || !query.trim()}>查找</Button>
          </form>
          <small>关键词会发给第三方网页和学术搜索服务，请勿输入密钥或私人信息。关闭联网后仍可回看历史来源。</small>
        </>}
      </section>
      {(course.sources.length > 0 || course.searchInfo || course.searchResult) && <section className="stack tight source-results">
        <div className="line">
          <h3 className="grow">联网来源</h3>
          <span className="pill source-count" aria-live="polite">已选 {selected} / 4
            <span aria-hidden="true">{[0,1,2,3].map(n => <i key={n} className={n < selected ? 'picked' : ''}/>)}</span>
          </span>
        </div>
        {course.searchInfo && <p role="status">{course.searchInfo}</p>}
        {course.searchResult && <small>上次检索：{course.searchResult.query}</small>}
        {!!course.sources.length && <small>下次讲解或追问可用所选资料。外部链接用系统浏览器打开。</small>}
      </section>}
      {course.sources.map((hit, index) => {
        const checked = course.selectedUrls.includes(hit.url)
        return <div key={hit.url} className="stack tight">
          {index === lastCount && <h3>更早的来源</h3>}
          <article className="card source-hit" data-selected={checked}>
            <div className="line">
              <span className="pill neutral">{hit.kind === 'abstract' ? '论文摘要' : hit.kind === 'full' ? '正文' : '网页片段'}</span>
              <small className="grow">{hit.date || '日期未提供'}</small>
              <Button className="small" haptic="light" aria-pressed={checked} disabled={!!app.state.busy}
                onClick={() => logic.selectHit(course, hit)}>
                {checked ? <><Check size={15}/>已选用</> : '选用这条'}
              </Button>
            </div>
            <h3><External url={hit.url}>{hit.title}</External></h3>
            <small>{new URL(hit.url).hostname}</small>
            <Fold title={hit.kind === 'abstract' ? '查看摘要' : '查看内容'}><p className="pre selectable">{hit.excerpt}</p></Fold>
          </article>
        </div>
      })}
      {!course.sources.length && !course.searchInfo && <div className="empty"><Search size={32}/><p>本课还没有联网检索记录。</p></div>}
    </main>
  </section>
}

function EvidenceLink({course, evidence, showTitle}: {course: Course; evidence?: Evidence; showTitle?: boolean}) {
  const app = useSchool()
  return <Button className="evidence-link" haptic="light" onClick={() => app.openCourse(course, evidence?.step)}>
    {evidence && <Quote aria-hidden="true" size={20}/>}
    <span className="pre">{evidence?.quote || '暂无可核实的作答'}</span>
    <span className="line">
      <span className="grow">{showTitle && title(course) + ' · '}
        {evidence ? '查看第 ' + (evidence.step + 1) + ' 步作答' : '查看来源课堂'}
      </span>
      <ArrowRight size={16}/>
    </span>
  </Button>
}

const stages = {example: '示范', practice: '练习', transfer: '迁移'}
function StageResults({course, lesson}: {course: Course; lesson: Lesson}) {
  const app = useSchool()
  return <section className="card stage-results">
    <h3>本课进度</h3>
    {lesson.stages.map((stage, i) => {
      const steps = lesson.steps.filter(step => step.stage === i)
      const questions = steps.filter(step => step.question)
      const target = questions[questions.length - 1] ?? steps[steps.length - 1]
      const index = lesson.steps.indexOf(target)
      const result = lesson.attempts.find(attempt => attempt.step === index)?.result
      const label = result === 'correct' ? '答对' : result === 'retry' ? '尚需练习'
        : result === 'non_answer' ? '未计作答' : target ? '尚未验证' : '未进入'
      const tone = result === 'correct' ? 'success' : result === 'retry' ? 'warning' : 'neutral'
      const content = <>
        <span className="stage-kind">{stages[stage.kind]}</span>
        <span className="grow">{stage.title}{target && <small>回看第 {index + 1} 步</small>}</span>
        <span className={'pill ' + tone}>{label}</span>
        {target && <ChevronRight size={15}/>}
      </>
      return target
        ? <Button className="line stage-result" key={stage.kind} haptic="light"
          onClick={() => app.openCourse(course, index)}>{content}</Button>
        : <div className="line stage-result" key={stage.kind}>{content}</div>
    })}
  </section>
}

export function Summary({course}: {course: Course}) {
  const app = useSchool()
  const {lesson, id, job} = course
  const report = lesson?.report
  const mastered = report?.status === 'mastered'
  const temporary = course.input.temporary
  const grading = app.state.busy?.courseId === id && job?.kind === 'assess'
  const [replace, ask] = useState(false)
  const submissions = lesson?.attempts.filter(a => a.result !== 'non_answer') ?? []
  const correct = submissions.filter(a => a.result === 'correct').length
  const startNext = () => app.newDraft(app.classroom.followup(course, report?.nextTopic ?? ''))
  return <section className="screen">
    <Bar title="课堂小结">
      <Button className="icon" aria-label="课堂记录" onClick={() => app.push({name: 'timeline', courseId: id})}><History size={20}/></Button>
    </Bar>
    <main className="scroll pad stack summary-page">
      <div className="summary-intro">
        <div className="grow">
          <span className="pill"><Smartphone size={14}/>{temporary ? '临时课 · 不写画像' : '本机已保存'}</span>
          <h2>{title(course)}</h2>
          <div className="summary-counts">
            <span><b>{lesson?.steps.length}</b> 步讲解</span>
            <span><b>{submissions.length}</b> 次作答</span>
            <span><b>{correct}</b> 次答对</span>
          </div>
        </div>
        <div className="summary-z"><MiniZ mood="encouraging"/></div>
      </div>
      <Interrupted course={course}/>
      {report ? <>
        <article className="card stack lesson-report" data-status={report.status}>
          <div className="line">
            <h3 className={'pill ' + (mastered ? 'success' : 'warning')}>
              {mastered ? <CircleCheck size={19}/> : <Target size={19}/>}
              {mastered ? '已独立完成迁移' : '还需验证'}
            </h3>
            <small>独立评课</small>
          </div>
          <div className="stack tight">
            <Rich text={report.summary}/>
            <p className="sub">{report.reason}</p>
          </div>
          <div className="report-metrics">
            <section><small><Layers size={15}/>理解结构</small><b>{report.solo}</b><span>SOLO</span></section>
            <section><small><MessageSquareText size={15}/>参与方式</small><b>{report.icap}</b><span>ICAP</span></section>
          </div>
          {report.evidence && <EvidenceLink course={course} evidence={report.evidence}/>}
          {report.friction && <section className="report-friction">
            <h4><Lightbulb size={17}/>还卡在哪里</h4>
            <Rich text={report.friction}/>
          </section>}
          {!!report.review.origin && !temporary && <small>评估未附新题，复习将回看{report.review.origin === 'answer' ? '本课迁移题与实际作答' : '本课板书'}。</small>}
        </article>
        <Button className="glass learning-entry" haptic="light" onClick={() => {
          if (app.data.draft.input.topic || app.data.draft.attachments.length) ask(true)
          else startNext()
        }}>
          <span className="row-icon"><BookOpen/></span>
          <span className="grow"><small>下一课推荐</small>{report.nextTopic}</span>
          <ArrowRight size={19}/>
        </Button>
      </> : <>
        {lesson && <StageResults course={course} lesson={lesson}/>}
        {grading && <DraftPreview job={job}/>}
        {!job && <div className="stack tight">
          <p className="sub">评课会额外调用一次模型，可能计费。{temporary ? '临时课不写入画像和复习计划。' : '将根据实际作答更新画像和复习卡。'}</p>
          <Button className="primary wide" disabled={!!app.state.busy} onClick={() => app.classroom.perform(id, {kind: 'assess'})}>
            <ClipboardCheck size={19}/>生成独立评课
          </Button>
        </div>}
      </>}
      <div className="line summary-actions">
        <Button className="secondary grow" onClick={() => app.openCourse(course, course.cursor)}><History size={17}/>回看课堂</Button>
        <Button className="plain grow" onClick={() => app.tab('learn')}>回到学习<ArrowRight size={16}/></Button>
      </div>
    </main>
    {replace && <Confirm title="替换开课草稿？" label="替换草稿" danger close={() => ask(false)} onConfirm={startNext}>
      现有草稿将被替换。新课会沿用本课材料和页码，可以在开课前调整。</Confirm>}
  </section>
}

export function Profile() {
  const app = useSchool()
  const {knowledge, insights, reviews} = app.data.profile
  const [edit, setEdit] = useState<{index: number; note: string; global: boolean}>()
  const [remove, ask] = useState<{kind: 'knowledge' | 'insights' | 'reviews'; index: number}>()
  const mastered = knowledge.filter(item => item.status === 'mastered').length
  const due = dueCards(app.data).length
  const schedule = reviews.map((card, index) => ({card, index})).sort((a, b) => a.card.due - b.card.due)
  return <section className="screen">
    <Bar title="我的学习画像"/>
    <main className="scroll pad stack profile-page">
      <div className="glass profile-counts">
        <span><b>{mastered}</b>已掌握</span>
        <span><b>{knowledge.length - mastered}</b>待验证</span>
        <span><b>{insights.length}</b>学习观察</span>
        <span><b>{due}</b>待复习</span>
      </div>
      <Button className="glass learning-entry" onClick={() => app.push({name: 'review'})}>
        <span className="row-icon"><CalendarCheck/></span>
        <span className="grow">间隔复习<small>共 {reviews.length} 张卡片</small></span>
        {!!due && <span className="pill due-count">{due} 张到期</span>}
        <ChevronRight size={18}/>
      </Button>
      <h3>学习偏好与习惯</h3>
      {!insights.length && <p className="sub">有作答原话支持的学习习惯会出现在这里。</p>}
      {insights.map((item, i) => <article key={item.lessonId} className="card stack tight profile-item">
        <div className="line controls">
          <span className="grow"><span className="pill">{item.scope === 'preference' ? '通用偏好' : '相关课程'}</span></span>
          <Button className="icon" haptic="light" aria-label="纠正观察"
            onClick={() => setEdit({index: i, note: item.note, global: item.scope === 'preference'})}><Pencil size={17}/></Button>
          <Button className="icon" aria-label="删除观察" onClick={() => ask({kind:'insights', index:i})}><Trash2 size={17}/></Button>
        </div>
        <b>{item.note}</b>
        <EvidenceLink course={app.course(item.lessonId)} evidence={item} showTitle/>
      </article>)}
      <h3>知识点与证据</h3>
      {!knowledge.length && <p className="sub">完成独立评课后，在这里回看学习证据。自述「懂了」不会记为掌握。</p>}
      {knowledge.map((item, i) => {
        const course = app.course(item.lessonId)
        const passed = item.status === 'mastered'
        return <article key={item.lessonId} className="card stack tight profile-item">
          <div className="line controls">
            <span className="grow"><span className={'pill ' + (passed ? 'success' : 'warning')}>
              {passed ? <CircleCheck size={15}/> : <Target size={15}/>}{passed ? '已掌握' : '待验证'}
            </span></span>
            {passed && <Button className="small" haptic="light" onClick={() => app.profile({
              knowledge: knowledge.map((k, j) => j === i ? {...k, status:'tentative'} : k),
            })}>改为待验证</Button>}
            <Button className="icon" aria-label="移除知识记录" onClick={() => ask({kind:'knowledge', index:i})}><Trash2 size={17}/></Button>
          </div>
          <b>{title(course)}</b>
          <EvidenceLink course={course} evidence={item.evidence}/>
        </article>
      })}
      {!!schedule.length && <>
        <h3>复习计划</h3>
        <div className="card review-plan">
          {schedule.map(({card, index}, position) => <div key={card.lessonId} className="line">
            <span className="grow">{title(app.course(card.lessonId))}</span>
            <span className={'pill ' + (position < due ? 'warning' : 'neutral')}>{date(card.due)}</span>
            <Button className="icon" aria-label="移除复习卡" onClick={() => ask({kind:'reviews', index})}><Trash2 size={17}/></Button>
          </div>)}
        </div>
      </>}
    </main>
    {edit && <Modal title="纠正学习观察" close={() => setEdit(undefined)}>
      <label>学习偏好与习惯
        <textarea rows={4} value={edit.note} onChange={e => setEdit({...edit, note:e.target.value})}/>
      </label>
      <Row name="跨课使用" desc="关闭后只用于相关课程。">
        <Toggle label="跨课使用" value={edit.global} onChange={global => setEdit({...edit, global})}/>
      </Row>
      <Button className="primary wide" disabled={!edit.note.trim()} onClick={() => {
        app.profile({insights: insights.map((item, i) => i === edit.index
          ? {...item, note:edit.note.trim(), scope:edit.global ? 'preference' : 'topic'} : item)})
        setEdit(undefined)
      }}>保存纠正</Button>
    </Modal>}
    {remove && <Confirm title="删除这条记录？" label="删除" danger close={() => ask(undefined)} onConfirm={() => {
      app.profile({[remove.kind]: app.data.profile[remove.kind].filter((_, i) => i !== remove.index)})
      ask(undefined)
    }}>移出学习画像，保留原课记录。</Confirm>}
  </section>
}

function FlashCard({card, completed, remaining, rate}: {
  card: ReviewCard; completed: number; remaining: number; rate: (passed: boolean) => void
}) {
  const app = useSchool()
  const quiet = useQuietMotion()
  const present = useIsPresent()
  const course = app.course(card.lessonId)
  const [revealed, show] = useState(false)
  const answer = useRef<HTMLElement>(null)
  const draft = app.data.reviewDraft?.lessonId === card.lessonId ? app.data.reviewDraft.text : ''
  const board = card.origin === 'board'
  const original = card.origin === 'answer'
  const keyboard = app.state.keyboard
  useLayoutEffect(() => {
    if (revealed && !keyboard) answer.current?.scrollIntoView({block: 'nearest', behavior: quiet ? 'auto' : 'smooth'})
  }, [revealed, keyboard, quiet])
  return <m.div className="screen" inert={!present}
    initial={{x: 22, opacity: 0}} animate={{x: 0, opacity: 1}} exit={{x: -26, opacity: 0}}
    transition={{duration: .17, ease: 'easeOut'}}>
    <main className="scroll pad stack review-scroll">
      <div className="review-progress">
        <div className="line">
          <span className="pill">还剩 {remaining} 张</span>
          <small className="grow">离线自测</small>
          <Button className="link" haptic="light" onClick={() => app.openCourse(course)}>回到原课<ChevronRight size={16}/></Button>
        </div>
        <div role="progressbar" aria-label="当前卡片" aria-valuemin={0} aria-valuemax={completed + remaining} aria-valuenow={completed + 1}>
          <span style={{width: (completed + 1) * 100 / (completed + remaining) + '%'}}/>
        </div>
      </div>
      <article className="card stack review-face">
        <div className="line">
          <span className="pill">{original ? '原题复习' : board ? '回忆板书' : '复习题'}</span>
          <small className="grow">{title(course)}</small>
        </div>
        <Rich text={card.front}/>
      </article>
      <label className="review-note">先凭记忆作答
        <textarea rows={3} value={draft} onChange={e => app.change({reviewDraft:{lessonId:card.lessonId, text:e.target.value}})}
          placeholder="在这里打草稿，或先在心里想一遍"/>
      </label>
      {revealed && <m.article ref={answer} className="card stack tight review-answer" aria-live="polite"
        initial={{opacity: 0, y: 12, scale: .97}} animate={{opacity: 1, y: 0, scale: 1}} transition={SPRING_SMOOTH}>
        <h4><MessageSquareText size={17}/>{original ? '你上次的作答' : board ? '原课板书' : '参考答案'}</h4>
        <Rich text={card.back}/>
      </m.article>}
    </main>
    <footer className="dock review-dock">
      {revealed ? <>
        <small>自评只调整复习间隔，不改变掌握状态。</small>
        <div className="line">
          <Button className="secondary grow" disabled={!present} haptic="light" onClick={() => rate(false)}><RotateCcw size={17}/>还要练</Button>
          <Button className="primary grow" disabled={!present} haptic="success" onClick={() => rate(true)}><Check size={18}/>记得了</Button>
        </div>
      </> : <Button className="primary wide" haptic="medium" onClick={() => show(true)}>
        <BookOpen size={18}/>{original ? '看上次作答' : board ? '回看板书' : '看参考答案'}
      </Button>}
    </footer>
  </m.div>
}

export function Review() {
  const app = useSchool()
  const due = dueCards(app.data)
  const card = due[0]
  const [completed, setCompleted] = useState(0)
  const [now, update] = useState(Date.now())
  const next = [...app.data.profile.reviews].sort((a,b) => a.due - b.due)[0]
  useEffect(() => {
    if (!next || next.due <= now) return
    const t = setTimeout(() => update(Date.now()), Math.min(86400000, next.due - Date.now() + 50))
    return () => clearTimeout(t)
  }, [next, now])
  function rate(passed: boolean) {
    app.rate(card, passed)
    setCompleted(count => count + 1)
  }
  return <section className="screen">
    <Bar title="今日复习"/>
    <AnimatePresence initial={false} mode="wait">
      {card ? <FlashCard key={card.lessonId} card={card} completed={completed} remaining={due.length} rate={rate}/>
        : <m.main key="finished" className="scroll pad empty review-finished"
          initial={{opacity: 0, y: 10}} animate={{opacity: 1, y: 0}} transition={SPRING_SMOOTH}>
          <div className="review-halo"><BookmarkCheck size={42}/><Sparkles size={19}/></div>
          <h2>{completed ? '本轮复习完成' : '暂时没有到期的卡片'}</h2>
          <p>{next ? '下一张 · ' + date(next.due) + ' ' + new Date(next.due).toTimeString().slice(0,5) : '评课后会生成复习卡。'}</p>
          <Button className="primary" onClick={() => app.tab('learn')}>回到学习<ArrowRight size={17}/></Button>
        </m.main>}
    </AnimatePresence>
  </section>
}
