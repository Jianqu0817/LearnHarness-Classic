import { useEffect, useState } from 'react'
import { ArrowRight, CalendarClock, CircleCheck, Clock3 } from 'lucide-react'
import { createPractice, request } from '../app/connection'
import { demoMemory, formatReviewDate, learnerPath, masteryLabels } from '../dashboard/memory'
import type { KnowledgeConcept } from '../dashboard/memory'
import '../dashboard/dashboard.css'

const pageSize = 20

type ReviewQueueProps = {
  learnerId: string
  isDemo: boolean
  personaId?: string
  onOpenSession?: (sessionId: string) => Promise<void>
}

export function ReviewQueue({ learnerId, isDemo, personaId, onOpenSession }: ReviewQueueProps) {
  const [reviews, setReviews] = useState<KnowledgeConcept[] | null>(isDemo ? Object.values(demoMemory.knowledge_states) : null)
  const [limit, setLimit] = useState(pageSize)
  const [loading, setLoading] = useState(!isDemo)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [starting, setStarting] = useState<string>()
  const [practiceSessions, setPracticeSessions] = useState<Record<string, string>>({})
  const [practiceError, setPracticeError] = useState('')

  async function startPractice(concept: KnowledgeConcept) {
    if (!onOpenSession || starting) return
    setStarting(concept.concept_id)
    setPracticeError('')
    try {
      let sessionId = practiceSessions[concept.concept_id]
      if (!sessionId) {
        const { session } = await createPractice({
          concept_id: concept.concept_id, learner_id: learnerId, persona_id: personaId,
        })
        sessionId = session.session_id
        setPracticeSessions(previous => ({ ...previous, [concept.concept_id]: session.session_id }))
      }
      await onOpenSession(sessionId)
    } catch (err) {
      setPracticeError(err instanceof Error ? err.message : '未能打开练题。')
    } finally {
      setStarting(undefined)
    }
  }

  useEffect(() => {
    if (isDemo) {
      setReviews(Object.values(demoMemory.knowledge_states))
      setLoading(false)
      setError('')
      return
    }
    const controller = new AbortController()
    setLoading(true)
    setError('')
    void request<{ reviews: KnowledgeConcept[] }>(learnerPath(learnerId) + '/reviews/due?limit=' + (limit + 1), { signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted) setReviews(data.reviews)
      })
      .catch(failure => {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : '请求失败')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [learnerId, isDemo, limit, attempt])

  const visibleReviews = reviews?.slice(0, limit)
  return (
    <section className="study-view" aria-labelledby="review-title">
      <div className="study-view-heading">
        <span className="study-view-icon"><CalendarClock aria-hidden="true" /></span>
        <div><h1 id="review-title">到期复习</h1><p>按到期时间查看需要再想一遍的知识点。</p></div>
        {isDemo && <span className="study-tag">示范数据</span>}
      </div>
      <section className="study-panel review-panel" aria-labelledby="review-list-title">
        <header className="study-panel-header">
          <h2 id="review-list-title">待复习知识点</h2>
          {visibleReviews && <span className="study-tag">{visibleReviews.length}{reviews && reviews.length > limit ? '+' : ''} 项</span>}
        </header>
        <div className="study-panel-content">
          {error && <div className="study-inline"><p className="study-error" role="alert">未能加载到期复习：{error}</p><button type="button" className="study-btn" onClick={() => setAttempt(value => value + 1)}>重新加载</button></div>}
          {practiceError && <p className="study-error" role="alert">{practiceError}</p>}
          {loading && <p role="status" className="study-muted">正在加载到期复习…</p>}
          {!loading && !error && visibleReviews?.length === 0 && (
            <div className="study-empty study-empty-with-icon">
              <CircleCheck aria-hidden="true" />
              <div><h3>暂无到期项目</h3><p>课堂练习留下证据后，到期的知识点会出现在这里。</p></div>
            </div>
          )}
          {visibleReviews && visibleReviews.length > 0 && (
            <>
              <ul className="study-list review-list">
                {visibleReviews.map(concept => (
                  <li className="study-row study-row-header review-card" key={concept.concept_id}>
                    <div>
                      <h3>{concept.concept_name}</h3>
                      <p className="study-muted review-schedule">
                        {concept.next_review_at && <span><CalendarClock aria-hidden="true" />到期于 <time dateTime={concept.next_review_at}>{formatReviewDate(concept.next_review_at)}</time></span>}
                        {concept.interval_days > 0 && <span><Clock3 aria-hidden="true" />间隔 {concept.interval_days} 天</span>}
                      </p>
                    </div>
                    <div className="study-inline">
                      <span className="study-tag" data-status={concept.status}>{masteryLabels[concept.status]}</span>
                      {!isDemo && onOpenSession && <button type="button" className="study-btn study-primary"
                        aria-label={'开始练题：' + concept.concept_name} disabled={!!starting}
                        onClick={() => void startPractice(concept)}>
                        {starting === concept.concept_id ? '正在打开…' : '开始练题'}<ArrowRight aria-hidden="true"/>
                      </button>}
                    </div>
                  </li>
                ))}
              </ul>
              {!error && reviews && reviews.length > limit && (
                <button type="button" className="study-btn" disabled={loading} onClick={() => setLimit(value => value + pageSize)}>加载更多</button>
              )}
            </>
          )}
        </div>
      </section>
    </section>
  )
}
