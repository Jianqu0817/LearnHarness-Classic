import { useEffect, useState } from 'react'
import { ArrowRight, ClipboardCheck, GraduationCap } from 'lucide-react'
import { assessSession, createPractice, homeworkPack, listReports, nextLesson } from '../../app/connection'
import { useClassroomStore } from '../../app/classroomStore'
import type { AssessmentJob, AssessmentProgress, HomeworkPack } from '../../app/protocol'
import { isModePreferenceMessage } from './StudioView'
import { MarkdownText } from '../MarkdownText'
import { icapLabels } from '../../app/classroomLabels'

type LessonSummaryProps = {
  sessionId: string
  learnerId: string
  personaId: string
  busy: boolean
  atFinalStage?: boolean
  onEvidence: (messageId: string) => void
  onOpenSession: (sessionId: string, kind: 'teaching' | 'practice') => Promise<void>
  onLearningRecordChanged: () => void
}

type Action = 'assessment' | 'homework' | 'next' | 'practice'

const evidenceLabels: Record<string, string> = {
  explain_in_own_words: '自主解释', counterexample: '举出反例', transfer_task: '迁移应用',
  independent_solve: '独立解题', teach_back: '复述讲解', solo_relational_plus: '关联推理',
}

const isPending = (job?: AssessmentJob | null) => job?.status === 'queued' || job?.status === 'running'
const isFailed = (job?: AssessmentJob | null) => job?.status === 'failed' || job?.status === 'aborted'

function jobStatus(job: AssessmentJob | null, current: boolean, complete: string) {
  if (isPending(job)) return job?.status === 'queued' ? '等待处理' : '处理中'
  if (current && job?.status === 'completed') return complete
  if (current && isFailed(job)) return job?.error || '未完成，可重试'
  return job ? '有新作答，尚未更新' : '尚未生成'
}

export function LessonSummaryCard({
  sessionId, learnerId, personaId, busy, atFinalStage, onEvidence, onOpenSession, onLearningRecordChanged,
}: LessonSummaryProps) {
  const log = useClassroomStore(state => state.log)
  const [progress, setProgress] = useState<AssessmentProgress>()
  const [homework, setHomework] = useState<HomeworkPack>()
  const [nextId, setNextId] = useState<string>()
  const [practiceId, setPracticeId] = useState<string>()
  const [action, setAction] = useState<Action>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [progressError, setProgressError] = useState(false)
  const [reloadProgress, setReloadProgress] = useState(0)
  const [nextError, setNextError] = useState('')
  const assessment = progress?.assessment_job ?? null
  const memory = progress?.memory_job ?? null
  const pendingAssessment = isPending(assessment) || isPending(memory)
  const openingNext = action === 'next'
  const assessed = progress?.assessment_current && assessment?.status === 'completed'
  const consolidated = progress?.memory_current && memory?.status === 'completed'
  const report = progress?.assessment_current && assessment?.status === 'completed'
    ? progress.reports.find(item => item.report_id === assessment.result?.report_id)
    : undefined
  const hasAnswer = log.some(message => message.role === 'user' && !isModePreferenceMessage(message.content))
  const evidence = report?.proposed_mastery_updates.flatMap(update => {
    const quote = update.evidence_quote.trim()
    const label = evidenceLabels[update.evidence_type]
    if (!label || !quote) return []
    const message = log.findLast(entry => entry.role === 'user' && !isModePreferenceMessage(entry.content) && entry.content.includes(quote))
    return message ? [{ update, quote, label, messageId: message.id }] : []
  }) ?? []
  const weakPoint = report?.proposed_mastery_updates.find(update => update.misconception_detected)
    ?? report?.proposed_mastery_updates.find(update => update.proposed_status !== 'mastered')

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function refresh() {
      try {
        const latest = await listReports(sessionId, controller.signal)
        if (controller.signal.aborted) return
        setProgress(latest)
        setProgressError(false)
        if (isPending(latest.assessment_job) || isPending(latest.memory_job) || openingNext) {
          timer = window.setTimeout(refresh, 1800)
        }
      } catch {
        if (!controller.signal.aborted) setProgressError(true)
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }
    void refresh()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [sessionId, reloadProgress, openingNext])

  useEffect(() => {
    if (assessed || consolidated) onLearningRecordChanged()
  }, [assessed, consolidated, onLearningRecordChanged])

  async function run(kind: Action, operation: () => Promise<void>) {
    if (action) return
    setAction(kind)
    setError('')
    try {
      await operation()
    } catch (err) {
      setError(err instanceof Error ? err.message : '请求失败。')
    } finally {
      setAction(undefined)
    }
  }

  function evaluate() {
    if (pendingAssessment) return
    return run('assessment', async () => {
      try {
        const jobs = await assessSession(sessionId, false)
        setProgress(previous => ({...jobs, reports:previous?.reports ?? [], assessment_current:true, memory_current:true}))
      } finally {
        setReloadProgress(value => value + 1)
      }
    })
  }

  function openNext() {
    return run('next', async () => {
      setNextError('')
      try {
        let id = nextId
        if (!id) {
          const { session } = await nextLesson(sessionId)
          id = session.session_id
          setNextId(id)
        }
        await onOpenSession(id, 'teaching')
      } catch (err) {
        const reason = err instanceof Error ? err.message : '请稍后重试。'
        setNextError(reason)
      }
    })
  }

  function practice() {
    return run('practice', async () => {
      let id = practiceId
      if (!id) {
        const { session } = await createPractice(weakPoint
          ? { concept_id: weakPoint.concept_id, learner_id: learnerId, persona_id: personaId }
          : { source_session_id: sessionId })
        id = session.session_id
        setPracticeId(id)
      }
      await onOpenSession(id, 'practice')
    })
  }

  const disabled = loading || busy || !!action
  const retryNeeded = (progress?.assessment_current && isFailed(assessment)) || (progress?.memory_current && isFailed(memory))

  return <section className="drawer-stack" aria-label="课后学习小结">
    {loading ? <p className="empty" role="status">正在读取最近一次评估…</p> : <>
      {(hasAnswer || !!progress?.reports.length) && <div className="lesson-task-status" aria-label="课后任务" role="status">
        <p><strong>独立评估</strong><span>{jobStatus(assessment, !!progress?.assessment_current, '已生成')}</span></p>
        <p><strong>学习记忆</strong><span>{jobStatus(memory, !!progress?.memory_current, '提炼完成')}</span></p>
      </div>}
      {progressError && <div className="inline-actions">
        <p className="empty" role="alert">暂时无法读取课后任务状态。</p>
        <button type="button" className="button" onClick={() => setReloadProgress(value => value + 1)}>刷新状态</button>
      </div>}
      {report ? <>
        <div className="inline-actions">
          <span className="badge" title="SOLO 理解层级（1–5）">理解深度 {report.overall_solo_level} / 5</span>
          <span className="badge" title="ICAP 学习投入方式">参与方式 · {icapLabels[report.dominant_icap_mode]}</span>
        </div>
        <h3>学习表现证据</h3>
        {evidence.length ? <div className="drawer-stack">
          {evidence.map(({ update, quote, label, messageId }, index) => <div className="report-card" key={update.concept_id + ':' + index}>
            <strong>{update.concept_name} · {label}</strong>
            <button type="button" className="button" onClick={() => onEvidence(messageId)}
              style={{ justifyContent: 'flex-start', whiteSpace: 'normal', height: 'auto', paddingBlock: 'var(--space-2)', textAlign: 'start' }}>
              <span>「{quote}」</span>
            </button>
          </div>)}
        </div> : <p className="empty">本次评估还没有可定位到作答的表现证据。</p>}
        {weakPoint && <p>建议再练：{weakPoint.concept_name}</p>}
        <div className="inline-actions">
          <button type="button" className="button" disabled={disabled} onClick={() => void practice()}>
            <GraduationCap/>{action === 'practice' ? '正在打开练题…' : practiceId ? '继续打开练题' : weakPoint ? '针对薄弱点开始练题' : '开始同主题练题'}
          </button>
          <button type="button" className="primary" disabled={disabled || pendingAssessment} onClick={() => void openNext()}>
            {openingNext ? (nextId ? '正在打开下一课…' : '正在准备下一课…') : nextId ? '重试打开下一课' : '进入下一课'}<ArrowRight/>
          </button>
          {retryNeeded && <button type="button" className="button" disabled={disabled || pendingAssessment}
            onClick={() => void evaluate()}>重试未完成任务</button>}
        </div>
        {openingNext && <p className="empty" role="status">{nextId ? '下一课已备好。' : '正在根据本节表现准备下一课。'}</p>}
        {nextError && <p className="form-error" role="alert">{nextId ? '下一课已备好，打开失败：' : '未能进入下一课：'}{nextError}</p>}
        <section className="report-card" aria-label="课后作业">
          <h3>课后作业</h3>
          {!homework ? <div className="inline-actions"><button type="button" className="button" disabled={disabled}
            onClick={() => void run('homework', async () => setHomework(await homeworkPack(sessionId)))}>
            {action === 'homework' ? '正在准备作业…' : '查看作业包'}
          </button></div> : <>
            {[homework.quick, homework.deep].map(pack => pack && <details key={pack.duration_minutes}>
              <summary>{pack.duration_minutes} 分钟 · {pack === homework.quick ? '巩固练习' : '进阶练习'}</summary>
              <ol>{pack.problems.map((problem, index) => <li key={problem.problem_id ?? index} className="classroom-rich-text">
                <MarkdownText source={problem.prompt}/>
              </li>)}</ol>
            </details>)}
            {homework.oral && <details><summary>{homework.oral.duration_minutes} 分钟 · 口头复述</summary>
              <div className="classroom-rich-text"><MarkdownText source={homework.oral.prompt}/></div>
              <ul>{homework.oral.feynman_card.map(card =>
                <li key={card.label} className="classroom-rich-text"><strong>{card.label}：</strong><MarkdownText inline source={card.prompt}/></li>)}</ul>
            </details>}
            {!homework.quick && !homework.deep && !homework.oral && <p>按你的练习偏好，本节不另外布置作业。</p>}
          </>}
        </section>
      </> : hasAnswer ? <>
        <p className="empty">{pendingAssessment ? '评估与记忆分别处理，可以先离开，稍后回来查看。' : progress?.assessment_current && isFailed(assessment)
          ? '没有本次评估报告，不代表你没有学会。' : atFinalStage
            ? '最后一个环节学完后，可查看表现证据和下一课建议。' : '准备结束时，可以根据本节实际作答生成评估。'}</p>
        <div className="inline-actions"><button type="button" className="button" disabled={disabled || pendingAssessment || progressError}
          onClick={() => void evaluate()}><ClipboardCheck/>{action === 'assessment' ? '正在提交…' : pendingAssessment ? '课后任务处理中…'
            : retryNeeded ? '重试未完成任务' : '结束本节并查看评估'}</button></div>
      </> : <p className="empty">先完成一轮课堂对话，评估需要你的实际作答。</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </>}
  </section>
}
