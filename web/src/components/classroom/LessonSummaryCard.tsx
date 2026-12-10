import { useEffect, useState } from 'react'
import { ArrowRight, ClipboardCheck, GraduationCap } from 'lucide-react'
import { assessSession, createPractice, homeworkPack, listReports, nextLesson } from '../../app/connection'
import { useClassroomStore } from '../../app/classroomStore'
import type { AssessmentReport, HomeworkPack } from '../../app/protocol'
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
}

type Action = 'assessment' | 'homework' | 'next' | 'practice'

const evidenceLabels: Record<string, string> = {
  explain_in_own_words: '自主解释', counterexample: '举出反例', transfer_task: '迁移应用',
  independent_solve: '独立解题', teach_back: '复述讲解', solo_relational_plus: '关联推理',
}

export function LessonSummaryCard({
  sessionId, learnerId, personaId, busy, atFinalStage, onEvidence, onOpenSession,
}: LessonSummaryProps) {
  const log = useClassroomStore(state => state.log)
  const [report, setReport] = useState<AssessmentReport>()
  const [homework, setHomework] = useState<HomeworkPack>()
  const [nextId, setNextId] = useState<string>()
  const [practiceId, setPracticeId] = useState<string>()
  const [action, setAction] = useState<Action>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [memoryWarning, setMemoryWarning] = useState('')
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
    setLoading(true)
    void listReports(sessionId, controller.signal).then(({ reports }) => {
      if (controller.signal.aborted) return
      setReport(reports[0])
    }).catch(err => {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : '评估报告未能加载。')
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [sessionId])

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
    return run('assessment', async () => {
      const { assessment_job, memory_job } = await assessSession(sessionId, true)
      if (assessment_job.status !== 'completed') {
        throw Error(assessment_job.error || '课后评估未完成。')
      }
      const { reports } = await listReports(sessionId)
      setReport(reports[0])
      setMemoryWarning(memory_job.status === 'completed' ? '' : '评估已完成，但学习记忆未更新。')
    })
  }

  function openNext() {
    return run('next', async () => {
      let id = nextId
      if (!id) {
        const { session } = await nextLesson(sessionId)
        id = session.session_id
        setNextId(id)
      }
      await onOpenSession(id, 'teaching')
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

  return <section className="drawer-stack" aria-label="课后学习小结">
    {loading ? <p className="empty" role="status">正在读取最近一次评估…</p> : <>
      {report ? <>
        <div className="inline-actions">
          <span className="badge" title="SOLO 理解层级（1–5）">理解深度 {report.overall_solo_level} / 5</span>
          <span className="badge" title="ICAP 学习投入方式">参与方式 · {icapLabels[report.dominant_icap_mode]}</span>
        </div>
        {report.summary && <div className="classroom-rich-text"><MarkdownText source={report.summary}/></div>}
        {memoryWarning && <p className="form-error" role="status">{memoryWarning}</p>}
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
        {weakPoint && <p>建议再练：{weakPoint.concept_name}{weakPoint.misconception_detected ? ' · ' + weakPoint.misconception_detected : ''}</p>}
        <div className="inline-actions">
          <button type="button" className="button" disabled={disabled} onClick={() => void practice()}>
            <GraduationCap/>{action === 'practice' ? '正在打开练题…' : practiceId ? '继续打开练题' : weakPoint ? '针对薄弱点开始练题' : '开始同主题练题'}
          </button>
          <button type="button" className="primary" disabled={disabled} onClick={() => void openNext()}>
            {action === 'next' ? '正在打开下一课…' : nextId ? '重试打开下一课' : '进入下一课'}<ArrowRight/>
          </button>
        </div>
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
        <p className="empty">{atFinalStage ? '最后一个环节学完后，可查看表现证据和下一课建议。' : '准备结束时，可以根据本节实际作答生成评估。'}</p>
        <div className="inline-actions"><button type="button" className="button" disabled={disabled}
          onClick={() => void evaluate()}><ClipboardCheck/>{action === 'assessment' ? '正在评估…' : '结束本节并查看评估'}</button></div>
      </> : <p className="empty">先完成一轮课堂对话，评估需要你的实际作答。</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </>}
  </section>
}
