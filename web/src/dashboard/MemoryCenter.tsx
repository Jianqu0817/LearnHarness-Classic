import { useEffect, useRef, useState } from 'react'
import { ArrowRight, BrainCircuit, BookCheck, Compass, GitFork, Layers3, List, Pencil, Pin, PinOff, Search, Trash2, UserRound } from 'lucide-react'
import { SelectionPill } from '../theme/MotionShell'
import { KnowledgeGraphCanvas } from './KnowledgeGraphCanvas'
import { submitTextarea } from '../app/shortcuts'
import { deleteInsight, demoMemory, formatReviewDate, getMemory, insightLabels, masteryLabels, searchLessons, updateInsight } from './memory'
import type { Insight, KnowledgeConcept, LearnerMemory, LessonMatch } from './memory'
import './dashboard.css'

const layers = [
  { id: 'profile', title: '学习画像', description: '目标与偏好', icon: UserRound },
  { id: 'knowledge', title: '知识掌握', description: '掌握进度与依据', icon: BookCheck },
  { id: 'graph', title: '知识关联', description: '跨课知识点与推理', icon: GitFork },
  { id: 'insights', title: '学习习惯', description: '查看和修正 AI 对你的了解', icon: BrainCircuit },
  { id: 'history', title: '查找往课', description: '从概念回到原话', icon: Search },
] as const

type Layer = typeof layers[number]['id']
type Profile = LearnerMemory['profile']
const depthLabels = { overview: '了解', apply: '能应用', mastery: '深入掌握' }
const modeLabels = { guided: '老师引导', hybrid: '混合', self_directed: '自主探索' }
const paceLabels = { gentle: '舒缓', balanced: '适中', fast: '快速' }
const knowledgeLevels = {
  heard_of: { label: '听说过', value: 1 },
  basic: { label: '入门', value: 2 },
  working: { label: '能独立使用', value: 3 },
  advanced: { label: '熟练', value: 4 },
}
const soloLevels = [1, 2, 3, 4, 5] as const

function LearningAxis({ label, current, stops }: { label: string; current: string; stops: Record<string, string> }) {
  return (
    <div className="portrait-axis">
      <span>{label}</span>
      <ol aria-label={label}>{Object.entries(stops).map(([key, value]) => (
        <li key={key} aria-current={key === current ? 'true' : undefined}>{value}</li>
      ))}</ol>
    </div>
  )
}

function SoloDistribution({ concepts }: { concepts: KnowledgeConcept[] }) {
  const levels = soloLevels.map(level => ({ level, count: concepts.filter(item => item.solo_level === level).length }))
  const total = levels.reduce((count, item) => count + item.count, 0)
  return (
    <div className="portrait-solo">
      <h4>SOLO 理解分布 <small>{total} 个知识点</small></h4>
      {total > 0 ? (
        <>
          <div className="portrait-solo-bar" aria-hidden="true">
            {levels.filter(({ count }) => count > 0).map(({ level, count }) => (
              <span key={level} data-solo={level} style={{ flexGrow: count }} />
            ))}
          </div>
          <ul className="portrait-solo-legend" aria-label="SOLO 各级知识点数">
            {levels.map(({ level, count }) => <li key={level} data-solo={level}><span>L{level}</span><strong>{count}</strong></li>)}
          </ul>
        </>
      ) : <p className="portrait-empty">有课堂评估后，这里会显示各理解层级的知识点。</p>}
    </div>
  )
}

function isRelatedDomain(domain: string, concept: KnowledgeConcept) {
  const normalize = (text: string) => text.normalize('NFKC').toLowerCase().match(/[a-z0-9]+|[\p{Script=Han}]+/gu)?.join(' ') ?? ''
  const query = normalize(domain)
  return !!query && [concept.concept_name, concept.concept_id].some(value => {
    const candidate = normalize(value)
    if (!candidate) return false
    if (candidate === query) return true
    const [shorter, longer] = query.length <= candidate.length ? [query, candidate] : [candidate, query]
    // Keep word boundaries for Latin names; Chinese compound names have no word separators.
    return shorter.length >= 3 && (/^\p{Script=Han}+$/u.test(shorter)
      ? longer.includes(shorter)
      : ` ${longer} `.includes(` ${shorter} `))
  })
}

function VerificationTracks({ reported, verified }: {
  reported: NonNullable<Profile['self_reported_knowledge']>
  verified: { concept: KnowledgeConcept; quote: string }[]
}) {
  return (
    <section className="portrait-card portrait-wide portrait-verification" aria-labelledby="portrait-verification-title">
      <div>
        <h3 id="portrait-verification-title">自述基础与课堂实证</h3>
        <p className="study-muted">自述来自问卷，用于热身和举例。只有课堂真实作答的证据，才能把知识点标为「已掌握」。</p>
      </div>
      <div className="portrait-grid">
        <section className="portrait-track" data-source="reported" aria-labelledby="portrait-reported-title">
          <header><h4 id="portrait-reported-title">自述已有知识</h4><span className="study-tag">自述 · 未经课堂验证</span></header>
          {!reported.length ? <p className="study-muted">你可以在问卷中补充已有基础。</p> : (
            <ul className="portrait-track-list">{reported.map(({ domain, level, note }, index) => {
              const { label, value } = knowledgeLevels[level]
              return (
                <li key={index}>
                  <div className="portrait-item-heading"><strong>{domain}</strong></div>
                  <div className="portrait-proficiency">
                    <div className="portrait-proficiency-bar" aria-hidden="true">
                      {[1, 2, 3, 4].map(segment => <span key={segment} data-filled={segment <= value} />)}
                    </div>
                    <span>{label} {value}/4</span>
                  </div>
                  {note && <p className="study-muted">{note}</p>}
                  {verified.some(({ concept }) => isRelatedDomain(domain, concept)) && <span className="study-tag portrait-checked">已进入课堂核验</span>}
                </li>
              )
            })}</ul>
          )}
        </section>
        <section className="portrait-track" data-source="verified" aria-labelledby="portrait-verified-title">
          <header><h4 id="portrait-verified-title">课堂实证掌握</h4><span className="study-tag portrait-checked">课堂表现</span></header>
          {!verified.length ? <p className="study-muted">完成课堂作答后，这里会显示知识点的理解状态和依据。</p> : (
            <ul className="portrait-track-list">{verified.map(({ concept, quote }) => (
              <li key={concept.concept_id}>
                <div className="portrait-item-heading"><strong>{concept.concept_name}</strong></div>
                <div className="portrait-tags">
                  <span className="study-tag" data-status={concept.status}>{masteryLabels[concept.status]}</span>
                  {concept.solo_level && <span className="study-tag">SOLO L{concept.solo_level}</span>}
                </div>
                <p className="study-muted">{concept.next_review_at
                  ? <>下次复习：<time dateTime={concept.next_review_at}>{formatReviewDate(concept.next_review_at)}</time></>
                  : '尚未安排复习'}</p>
                <details className="study-detail portrait-evidence">
                  <summary>最近课堂作答</summary>
                  <blockquote>{quote}</blockquote>
                </details>
              </li>
            ))}</ul>
          )}
        </section>
      </div>
    </section>
  )
}

function ProfileView({ memory, isDemo, onEditProfile, onOpenLayer }: {
  memory: LearnerMemory
  isDemo: boolean
  onEditProfile?: () => void
  onOpenLayer: (layer: Layer) => void
}) {
  const profile = memory.profile
  const { user_insights: insights, evidence_records: evidence } = memory
  const concepts = Object.values(memory.knowledge_states)
  const classroomQuotes = new Map(evidence.filter(item => item.is_classroom_evidence)
    .map(item => [item.evidence_id, item.evidence_quote]))
  const verified = concepts.flatMap(concept => {
    if (concept.status === 'unseen') return []
    const evidenceId = concept.evidence_ids.findLast(id => classroomQuotes.has(id))
    const quote = evidenceId ? classroomQuotes.get(evidenceId) : undefined
    return quote ? [{ concept, quote }] : []
  }).sort(({ concept: first }, { concept: second }) => Number(second.status === 'mastered') - Number(first.status === 'mastered'))
  const misconceptions = memory.misconceptions.filter(item => !item.resolved)
  const frictionInsights = insights.filter(item => item.category === 'friction_trigger')
  const traits = [
    { label: '偏好教法', values: profile.teaching_style_preferences },
    { label: '类比素材', values: profile.interests, note: '老师举例时优先从这里找类比。' },
    { label: '学习习惯', values: profile.learning_habits },
    { label: '学习目标', values: profile.learning_goals },
    { label: '自述性格', values: profile.personality_notes ? [profile.personality_notes] : [] },
  ]
  const kpis: { label: string; count: number; target: Layer; tone?: string }[] = [
    { label: '已掌握', count: concepts.filter(item => item.status === 'mastered').length, target: 'knowledge', tone: 'success' },
    { label: '初步理解', count: concepts.filter(item => item.status === 'tentative').length, target: 'knowledge' },
    { label: '待解误区', count: misconceptions.length, target: 'knowledge', tone: 'warning' },
    { label: '实证记录', count: classroomQuotes.size, target: 'knowledge' },
    { label: '学习洞察', count: insights.length, target: 'insights' },
  ]
  const pinned = insights.find(item => item.pinned)
  const mappings = [
    { label: '目标深度', value: depthLabels[profile.target_depth], decision: '用来设定课程目标与验收深度。' },
    { label: '兴趣', value: profile.interests?.[0], decision: '用于挑选课堂例子和类比。' },
    { label: '置顶洞察', value: pinned?.summary, decision: '优先带入后续课程，作为老师调整教法的参考。' },
    { label: '待解误区', value: misconceptions[0]?.description, decision: '在相关课程里优先复核。' },
    { label: '偏好教法', value: profile.teaching_style_preferences?.[0], decision: '作为设计示例、引导与练习的参考。' },
    { label: '课堂主导', value: modeLabels[profile.preferred_control_mode], decision: '用来设定默认的课堂参与方式。' },
    { label: '学习节奏', value: paceLabels[profile.pace_preference], decision: '作为安排讲解和练习节奏的参考。' },
  ].filter(item => item.value).slice(0, 5)

  return (
    <div className="portrait-grid portrait">
      <section className="portrait-card portrait-identity" aria-labelledby="portrait-name">
        <header className="portrait-identity-header">
          <span className="portrait-avatar" aria-hidden="true">{Array.from(profile.display_name.trim())[0] || '学'}</span>
          <div className="portrait-identity-copy">
            <h3 id="portrait-name">{profile.display_name || '学习者'}</h3>
            <span className="study-tag" data-status={profile.onboarding_completed_at ? 'mastered' : undefined}>
              {profile.onboarding_completed_at ? '问卷已完成' : '问卷待完善'}
            </span>
          </div>
          {onEditProfile && (
            <button className="study-btn portrait-edit" type="button" onClick={onEditProfile} disabled={isDemo}
              title={isDemo ? '示范数据不可重填' : undefined}>
              <Pencil aria-hidden="true" />{profile.onboarding_completed_at ? '重填问卷' : '更新画像'}
            </button>
          )}
          {!onEditProfile && isDemo && <span className="study-tag">示范问卷</span>}
        </header>
        <p className="portrait-background">{profile.background || '还没有学习背景，可以在个人问卷里补充。'}</p>
        <div className="portrait-kpis" role="group" aria-label="学习记录统计">
          {kpis.map(({ label, count, target, tone }) => (
            <button type="button" key={label} onClick={() => onOpenLayer(target)} data-tone={tone}>
              <strong>{count}</strong><span>{label}</span>
            </button>
          ))}
        </div>
      </section>
      <section className="portrait-card" aria-labelledby="portrait-coordinates-title">
        <h3 id="portrait-coordinates-title"><Compass aria-hidden="true" />学习坐标</h3>
        <div className="portrait-axes">
          <LearningAxis label="目标深度" current={profile.target_depth} stops={depthLabels} />
          <LearningAxis label="课堂主导" current={profile.preferred_control_mode} stops={modeLabels} />
          <LearningAxis label="学习节奏" current={profile.pace_preference} stops={paceLabels} />
        </div>
        <SoloDistribution concepts={verified.map(({ concept }) => concept)} />
      </section>
      <section className="portrait-card" aria-labelledby="portrait-cooperation-title">
        <h3 id="portrait-cooperation-title">AI 如何与你配合</h3>
        {(profile.cognitive_style_summary || profile.style_notes.length > 0) && (
          <div className="portrait-style">
            <span className="study-tag">AI 归纳</span>
            {profile.cognitive_style_summary && <p>{profile.cognitive_style_summary}</p>}
            {profile.style_notes.length > 0 && <ul>{profile.style_notes.map((note, index) => <li key={index}>{note}</li>)}</ul>}
          </div>
        )}
        {traits.some(({ values }) => values?.length) ? (
          <dl className="portrait-traits">{traits.filter(({ values }) => values?.length).map(({ label, values, note }) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd><div className="portrait-tags">{values?.map((value, index) => <span className="study-tag" key={index}>{value}</span>)}</div>
                {note && <p className="study-muted">{note}</p>}
              </dd>
            </div>
          ))}</dl>
        ) : <p className="study-muted">填写问卷或体验课堂后，这里会显示协作偏好。</p>}
      </section>
      <section className="portrait-card" aria-labelledby="portrait-risks-title">
        <h3 id="portrait-risks-title">风险与易卡点雷达</h3>
        {(profile.friction_points?.length || frictionInsights.length) ? (
          <ul className="portrait-risk-list">
            {profile.friction_points?.map((point, index) => <li key={index}><span className="study-tag">自述</span>{point}</li>)}
            {frictionInsights.map(item => <li key={item.insight_id}><span className="study-tag portrait-observation">
              {item.source_session_id === null ? '学习洞察' : '课堂观察'}
            </span>{item.summary}</li>)}
          </ul>
        ) : <p className="study-muted">暂无问卷自述或课堂观察到的卡点。</p>}
        <div className="portrait-misconceptions">
          <h4>待解误区 <small>{misconceptions.length} 条</small></h4>
          {misconceptions.length > 0 ? (
            <ul>{misconceptions.slice(0, 3).map(item => (
              <li key={item.misconception_id}>
                <button className="study-btn portrait-link" type="button" onClick={() => onOpenLayer('knowledge')}>
                  {item.description}<ArrowRight aria-hidden="true" />
                </button>
              </li>
            ))}</ul>
          ) : <p className="study-muted">暂无尚未修正的误区。</p>}
        </div>
      </section>
      <VerificationTracks reported={profile.self_reported_knowledge ?? []} verified={verified} />
      <section className="portrait-card portrait-wide" aria-labelledby="portrait-mapping-title">
        <header className="portrait-section-heading">
          <div><h3 id="portrait-mapping-title">画像 → 教学决策</h3><p className="study-muted">这些信息会怎样影响备课和课堂引导。</p></div>
          <button className="study-btn portrait-link" type="button" onClick={() => onOpenLayer('insights')}>
            管理学习洞察<ArrowRight aria-hidden="true" />
          </button>
        </header>
        <ul className="portrait-mappings">{mappings.map(({ label, value, decision }) => (
          <li key={label}>
            <div><span className="portrait-mapping-label">{label}</span><strong>{value}</strong></div>
            <ArrowRight className="portrait-mapping-arrow" aria-hidden="true" />
            <p>{decision}</p>
          </li>
        ))}</ul>
      </section>
    </div>
  )
}

function KnowledgeView({ memory }: { memory: LearnerMemory }) {
  const concepts = Object.values(memory.knowledge_states)
  if (!concepts.length && !memory.misconceptions.length) {
    return <p className="study-empty">还没有知识记录。课堂作答获得核验后，掌握度和原始证据会出现在这里。</p>
  }
  const records = new Map(memory.evidence_records.map(record => [record.evidence_id, record]))
  return (
    <ul className="study-list">
      {concepts.map(concept => {
        const entries = concept.evidence_ids.flatMap(id => records.get(id) ?? [])
        const quotes = entries.filter(record => record.is_classroom_evidence).map(record => record.evidence_quote)
        const selfReports = entries.filter(record => record.evidence_type === 'self_report' &&
          record.evidence_quote && record.evidence_quote !== '(no verbatim quote)').map(record => record.evidence_quote)
        return (
          <li className="study-row" key={concept.concept_id}>
            <div className="study-row-header">
              <h3>{concept.concept_name}</h3>
              <span className="study-tag" data-status={concept.status}>{masteryLabels[concept.status]}</span>
            </div>
            {concept.next_review_at && <p className="study-muted">下次复习：<time dateTime={concept.next_review_at}>{formatReviewDate(concept.next_review_at)}</time></p>}
            {quotes.length > 0 && (
              <details className="study-detail">
                <summary>课堂实证 · {quotes.length} 条</summary>
                {quotes.map((quote, index) => <blockquote key={index}>{quote}</blockquote>)}
              </details>
            )}
            {selfReports.length > 0 && (
              <details className="study-detail">
                <summary>课堂自述 · 未经核验</summary>
                {selfReports.map((quote, index) => <blockquote key={index}>{quote}</blockquote>)}
              </details>
            )}
          </li>
        )
      })}
      {memory.misconceptions.map(item => (
        <li className="study-row" key={item.misconception_id}>
          <div className="study-row-header">
            <h3>{item.description}</h3>
            <span className="study-tag">{item.resolved ? '误区已修正' : '误区待修正'}</span>
          </div>
          {!!item.evidence_quote.trim() && <blockquote>{item.evidence_quote}</blockquote>}
        </li>
      ))}
    </ul>
  )
}

type GraphViewProps = {
  graph: LearnerMemory['proposition_graph']
  onOpenSession?: (sessionId: string) => void
}

function GraphList({ graph, onOpenSession }: GraphViewProps) {
  const propositions = new Map(graph.propositions.map(proposition => [proposition.prop_id, proposition.statement]))
  return (
    <>
      <ul className="study-list">
        {graph.propositions.map(proposition => {
          const sourceSession = proposition.source_session_id
          return (
            <li className="study-row" key={proposition.prop_id}>
              <div className="study-row-header">
                <span>{proposition.statement}</span>
                {proposition.domain_tag !== 'general' && <span className="study-tag">{proposition.domain_tag}</span>}
              </div>
              {sourceSession && onOpenSession && (
                <button className="study-btn" type="button" onClick={() => onOpenSession(sourceSession)}>回到来源课程</button>
              )}
            </li>
          )
        })}
      </ul>
      {graph.chains.length > 0 && (
        <div className="study-chain">
          <h3>推理关系</h3>
          <ul className="study-list">
            {graph.chains.map(chain => (
              <li className="study-row" key={chain.chain_id}>
                <p>{chain.premise_prop_ids.map(id => propositions.get(id) ?? id).join('；')}</p>
                <p><span className="study-muted">因此：</span>{propositions.get(chain.conclusion_prop_id) ?? chain.conclusion_prop_id}</p>
                {chain.justification && <p className="study-muted">{chain.justification}</p>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}

function GraphView({ graph, onOpenSession }: GraphViewProps) {
  const [mode, setMode] = useState<'canvas' | 'list'>('canvas')
  return (
    <div className="study-graph-view">
      <div className="study-segment study-graph-switch" role="group" aria-label="命题视图">
        <button type="button" className="study-btn" aria-pressed={mode === 'canvas'} onClick={() => setMode('canvas')}>
          {mode === 'canvas' && <SelectionPill layoutId="graph-view-pill" />}
          <GitFork aria-hidden="true" />星图
        </button>
        <button type="button" className="study-btn" aria-pressed={mode === 'list'} onClick={() => setMode('list')}>
          {mode === 'list' && <SelectionPill layoutId="graph-view-pill" />}
          <List aria-hidden="true" />列表
        </button>
      </div>
      {!graph.propositions.length ? <p className="study-empty">还没有命题记录。课后提炼出的知识和推理关系会出现在这里。</p>
        : mode === 'canvas' ? <KnowledgeGraphCanvas graph={graph} onOpenSession={onOpenSession} />
          : <GraphList graph={graph} onOpenSession={onOpenSession} />}
    </div>
  )
}

function InsightView({ insights, learnerId, isDemo, onUpdate }: {
  insights: Insight[]
  learnerId: string
  isDemo: boolean
  onUpdate: (next: (previous: Insight[]) => Insight[]) => void
}) {
  const [editingId, setEditingId] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [removingId, setRemovingId] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  async function change(insight: Insight, patch: { summary?: string; pinned?: boolean } | null) {
    setPending(true)
    setError('')
    setNotice('')
    try {
      if (patch === null) {
        if (!isDemo) await deleteInsight(learnerId, insight.insight_id)
        onUpdate(previous => previous.filter(item => item.insight_id !== insight.insight_id))
        setRemovingId(null)
        setNotice('洞察已删除。')
      } else {
        const updated = isDemo
          ? { ...insight, ...patch, user_edited: patch.summary !== undefined || insight.user_edited }
          : (await updateInsight(learnerId, insight.insight_id, patch)).insight
        onUpdate(previous => previous.map(item => item.insight_id === updated.insight_id ? updated : item)
          .sort((first, second) => Number(second.pinned) - Number(first.pinned)))
        if (patch.summary !== undefined) {
          setEditingId(null)
          setNotice('洞察已更新。')
        } else {
          setNotice(patch.pinned ? '洞察已置顶。' : '已取消置顶。')
        }
      }
    } catch (failure) {
      setError('未能保存洞察：' + (failure instanceof Error ? failure.message : '请求失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <>
      <p className="study-explainer">这些洞察会帮助老师调整教法。你可以修正理解、置顶想保留的洞察，或删除不准确的内容。</p>
      {isDemo && <p className="study-muted">示例修改仅在本次打开记忆中心时有效。</p>}
      {error && <p className="study-error" role="alert">{error}</p>}
      {notice && <p className="study-feedback" role="status">{notice}</p>}
      {!insights.length ? <p className="study-empty">还没有学习洞察。有了实际课堂对话后，系统会尝试提炼有依据的偏好和学习卡点。</p> : (
        <ul className="study-list">
          {insights.map(insight => (
            <li key={insight.insight_id} className="study-row study-insight" aria-busy={pending}>
              <div className="study-row-header">
                <div className="study-inline">
                  <span className="study-tag">{insightLabels[insight.category]}</span>
                  {insight.pinned && <span className="study-tag study-pinned"><Pin /> 已置顶</span>}
                  {insight.user_edited && <span className="study-muted">已由你修正</span>}
                </div>
                <div className="study-inline">
                  <button type="button" className="study-btn study-quiet" disabled={pending} onClick={() => {
                    setEditingId(insight.insight_id)
                    setRemovingId(null)
                    setDraft(insight.summary)
                  }}><Pencil /> 编辑</button>
                  <button type="button" className="study-btn study-quiet" disabled={pending} onClick={() => void change(insight, { pinned: !insight.pinned })}>
                    {insight.pinned ? <><PinOff /> 取消置顶</> : <><Pin /> 置顶</>}
                  </button>
                  <button type="button" className="study-btn study-quiet" disabled={pending} onClick={() => {
                    setRemovingId(insight.insight_id)
                    setEditingId(null)
                  }}><Trash2 /> 删除</button>
                </div>
              </div>
              {editingId === insight.insight_id ? (
                <form className="study-inline-form" onSubmit={event => {
                  event.preventDefault()
                  if (!draft.trim() || pending) return
                  void change(insight, { summary: draft.trim() })
                }}>
                  <label className="study-field"><span>洞察内容</span>
                    <textarea rows={3} autoFocus value={draft} onChange={event => setDraft(event.target.value)} disabled={pending}
                      onKeyDown={event => submitTextarea(event, !pending && !!draft.trim() && draft.trim() !== insight.summary)} />
                  </label>
                  <div className="study-inline">
                    <button className="study-btn study-primary" title="保存（Ctrl+Enter）"
                      disabled={pending || !draft.trim() || draft.trim() === insight.summary}>保存</button>
                    <button className="study-btn" type="button" disabled={pending} onClick={() => setEditingId(null)}>取消</button>
                  </div>
                </form>
              ) : <h3>{insight.summary}</h3>}
              <blockquote><span className="study-muted">依据：</span>{insight.evidence_quote}</blockquote>
              {removingId === insight.insight_id && (
                <div className="study-confirm">
                  <p>确定删除这条洞察？它将不再用于后续教学。</p>
                  <div className="study-inline">
                    <button type="button" className="study-btn study-danger" disabled={pending} onClick={() => void change(insight, null)}>确认删除</button>
                    <button type="button" className="study-btn" disabled={pending} onClick={() => setRemovingId(null)}>取消</button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

function LessonSearch({learnerId, onOpenSession}: {learnerId: string; onOpenSession?: (id: string) => void}) {
  const [query, setQuery] = useState('')
  const [matches, setMatches] = useState<LessonMatch[] | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  async function search() {
    if (pending || !query.trim()) return
    setPending(true)
    setError('')
    try {
      setMatches((await searchLessons(learnerId, query.trim())).matches)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '暂时无法读取往课。')
    } finally {
      setPending(false)
    }
  }

  return <>
    <form className="study-inline lesson-search" role="search" onSubmit={e => { e.preventDefault(); void search() }}>
      <label className="study-field">
        <input type="search" aria-label="查找往课" maxLength={240} placeholder="输入概念或记得的一句话"
          value={query} disabled={pending} onChange={e => { setQuery(e.target.value); setMatches(null); setError('') }} />
      </label>
      <button type="submit" className="study-btn study-primary" disabled={pending || !query.trim()}>
        <Search aria-hidden="true"/>{pending ? '查找中…' : '查找'}
      </button>
    </form>
    {error ? <p className="study-error" role="alert">{error}</p> :
      <p className="study-muted" role="status">{matches === null
        ? '只查本机课堂记录、知识关联和作答依据，不调用模型。'
        : matches.length ? `找到 ${matches.length} 节相关课堂` : '没找到相关记录，试试换个说法。'}</p>}
    {!!matches?.length && <ul className="study-list">
      {matches.map(hit => <li className="study-row" key={hit.message_id}>
        <div className="study-row-header">
          <h3>{hit.topic}</h3>
          {onOpenSession && <button className="study-btn" type="button" onClick={() => onOpenSession(hit.session_id)}>
            回到课堂 <ArrowRight aria-hidden="true"/>
          </button>}
        </div>
        <p className="study-muted">{new Date(hit.created_at).toLocaleDateString()} · {hit.reason}</p>
        <blockquote>{hit.role === 'user' ? '我' : '老师'}：{hit.excerpt}</blockquote>
      </li>)}
    </ul>}
  </>
}

export function MemoryCenter({ learnerId, isDemo, onOpenSession, onEditProfile, profileVersion = 0 }: {
  learnerId: string
  isDemo: boolean
  onOpenSession?: (sessionId: string) => void
  onEditProfile?: () => void
  profileVersion?: number
}) {
  const [layer, setLayer] = useState<Layer>('profile')
  const [memory, setMemory] = useState<LearnerMemory | null>(isDemo ? demoMemory : null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const layerHeading = useRef<HTMLHeadingElement>(null)
  const focusLayer = useRef(false)
  useEffect(() => {
    if (isDemo) {
      setMemory(demoMemory)
      setError('')
      return
    }
    const controller = new AbortController()
    setMemory(null)
    setError('')
    void getMemory(learnerId, controller.signal).then(data => {
      if (!controller.signal.aborted) setMemory(data)
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : '请求失败')
    })
    return () => controller.abort()
  }, [learnerId, isDemo, attempt, profileVersion])

  useEffect(() => {
    if (focusLayer.current) {
      focusLayer.current = false
      layerHeading.current?.focus()
    }
  }, [layer])

  function openLayerFromProfile(nextLayer: Layer) {
    focusLayer.current = true
    setLayer(nextLayer)
  }

  const active = layers.find(item => item.id === layer)!
  return (
    <section className="study-view" aria-labelledby="memory-title">
      <div className="study-view-heading">
        <span className="study-view-icon"><Layers3 aria-hidden="true" /></span>
        <div><h1 id="memory-title">记忆中心</h1><p>从课堂证据到学习偏好，查看系统记住了什么。</p></div>
        {isDemo && <span className="study-tag">示范数据</span>}
      </div>
      {error ? (
        <div className="study-empty"><p className="study-error" role="alert">未能加载学习记忆：{error}</p><button type="button" className="study-btn" onClick={() => {
          setError('')
          setAttempt(value => value + 1)
        }}>重新加载</button></div>
      ) : !memory ? <p className="study-empty" role="status">正在加载学习记忆…</p> : (
        <>
          <div className="study-layers" role="group" aria-label="记忆层级">
            {layers.filter(item => !isDemo || item.id !== 'history').map(({ id, title, description, icon: Icon }) => (
              <button key={id} type="button" aria-pressed={layer === id} aria-controls="memory-layer" onClick={() => setLayer(id)}>
                {layer === id && <SelectionPill layoutId="memory-layer-pill" />}
                <span className="study-layer-marker"><Icon aria-hidden="true" /></span>
                <strong>{title}</strong><small>{description}</small>
              </button>
            ))}
          </div>
          <section className="study-panel" data-layer={layer} id="memory-layer" aria-labelledby="memory-layer-title">
            <header className="study-panel-header"><h2 id="memory-layer-title" ref={layerHeading} tabIndex={-1}>{active.title}</h2></header>
            <div className="study-panel-content">
              {layer === 'profile' && <ProfileView memory={memory} isDemo={isDemo} onEditProfile={onEditProfile} onOpenLayer={openLayerFromProfile} />}
              {layer === 'knowledge' && <KnowledgeView memory={memory} />}
              {layer === 'graph' && <GraphView graph={memory.proposition_graph} onOpenSession={onOpenSession} />}
              {layer === 'history' && !isDemo && <LessonSearch learnerId={learnerId} onOpenSession={onOpenSession}/>}
              {layer === 'insights' && <InsightView insights={memory.user_insights} key={learnerId} learnerId={learnerId} isDemo={isDemo} onUpdate={next => {
                setMemory(previous => previous && { ...previous, user_insights: next(previous.user_insights) })
              }} />}
            </div>
          </section>
        </>
      )}
    </section>
  )
}
