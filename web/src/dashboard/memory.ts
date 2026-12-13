import { request } from '../app/connection'

type MasteryStatus = 'unseen' | 'tentative' | 'mastered'
type InsightCategory = 'cognitive_style' | 'effective_analogy' | 'interest_topic' | 'friction_trigger' | 'goal_context' | 'preference'

export interface KnowledgeConcept {
  concept_id: string
  concept_name: string
  status: MasteryStatus
  solo_level?: number
  confidence?: number
  evidence_ids: string[]
  next_review_at: string | null
  interval_days: number
  review_count: number
}

export interface Insight {
  insight_id: string
  category: InsightCategory
  summary: string
  evidence_quote: string
  pinned: boolean
  user_edited: boolean
  confidence?: number
  source_session_id?: string | null
}

export interface LearnerMemory {
  profile: {
    display_name: string
    background: string
    learning_goals: string[]
    target_depth: 'overview' | 'apply' | 'mastery'
    preferred_control_mode: 'guided' | 'self_directed' | 'hybrid'
    pace_preference: 'gentle' | 'balanced' | 'fast'
    cognitive_style_summary: string
    style_notes: string[]
    interests?: string[]
    personality_notes?: string
    teaching_style_preferences?: string[]
    learning_habits?: string[]
    friction_points?: string[]
    self_reported_knowledge?: { domain: string; level: 'heard_of' | 'basic' | 'working' | 'advanced'; note: string }[]
    practice_preference?: string
    onboarding_completed_at?: string | null
    onboarding_skipped_at?: string | null
  }
  knowledge_states: Record<string, KnowledgeConcept>
  misconceptions: { misconception_id: string; concept_id: string; description: string; resolved: boolean; evidence_quote: string }[]
  evidence_records: { evidence_id: string; evidence_quote: string; evidence_type: string; is_classroom_evidence: boolean }[]
  proposition_graph: {
    propositions: { prop_id: string; statement: string; domain_tag: string; source_session_id?: string | null }[]
    chains: { chain_id: string; premise_prop_ids: string[]; conclusion_prop_id: string; justification: string }[]
  }
  user_insights: Insight[]
}

export const masteryLabels: Record<MasteryStatus, string> = { unseen: '待学习', tentative: '初步理解', mastered: '已掌握' }
export const insightLabels: Record<InsightCategory, string> = {
  cognitive_style: '思考方式', effective_analogy: '有效类比', interest_topic: '兴趣主题',
  friction_trigger: '学习卡点', goal_context: '目标背景', preference: '学习偏好',
}

export function learnerPath(learnerId: string) {
  return '/api/learners/' + encodeURIComponent(learnerId)
}

export function getMemory(learnerId: string, signal: AbortSignal) {
  return request<LearnerMemory>(learnerPath(learnerId) + '/memory', { signal })
}

export interface LessonMatch {
  session_id: string
  message_id: string
  topic: string
  excerpt: string
  role: 'user' | 'assistant'
  reason: string
  created_at: string
}

export function searchLessons(learnerId: string, query: string) {
  return request<{matches: LessonMatch[]}>(learnerPath(learnerId) + '/history/search', {
    method: 'POST', body: JSON.stringify({query}),
  })
}

export function updateInsight(learnerId: string, insightId: string, patch: { summary?: string; pinned?: boolean }) {
  return request<{ insight: Insight }>(
    learnerPath(learnerId) + '/memory/insights/' + encodeURIComponent(insightId),
    { method: 'PATCH', body: JSON.stringify(patch) },
  )
}

export function deleteInsight(learnerId: string, insightId: string) {
  return request<{ deleted: true; insight_id: string }>(
    learnerPath(learnerId) + '/memory/insights/' + encodeURIComponent(insightId),
    { method: 'DELETE' },
  )
}

export function formatReviewDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium' }).format(new Date(value))
}

export const demoMemory: LearnerMemory = {
  profile: {
    display_name: '示范学员',
    background: '正在读 Transformer 原论文，想把公式和实际行为对上。',
    learning_goals: ['解释注意力为何要缩放', '能用一组分数复现 Softmax 的变化'],
    target_depth: 'apply',
    preferred_control_mode: 'guided',
    pace_preference: 'balanced',
    cognitive_style_summary: '先用可比较的小算例建立直觉，再从公式追问原因。',
    style_notes: ['给出两组数字让学员先预测，再一起核对。', '公式里的假设和结论分开说。'],
    interests: ['摄影', '数据可视化'],
    personality_notes: '喜欢追问一个结论什么时候会失效。',
    teaching_style_preferences: ['先看算例，再看公式', '保留独立推理时间'],
    learning_habits: ['边读论文边记疑问', '课后用自己的话复述'],
    friction_points: ['连续引入多个新符号'],
    practice_preference: 'dual_track',
    self_reported_knowledge: [
      { domain: 'Softmax', level: 'working', note: '可以手算简单例子，想理解它对分数差的敏感程度。' },
      { domain: '线性代数', level: 'advanced', note: '日常会用向量和矩阵运算。' },
      { domain: '概率分布', level: 'basic', note: '认识均值和方差，需要复习独立性。' },
      { domain: '多头注意力', level: 'heard_of', note: '' },
    ],
    onboarding_completed_at: '2026-11-30T03:00:00Z',
  },
  knowledge_states: {
    scaled_dot_product_attention: {
      concept_id: 'scaled_dot_product_attention',
      concept_name: '缩放点积注意力',
      status: 'tentative',
      solo_level: 3,
      confidence: 0.45,
      evidence_ids: ['demo-scaling'],
      next_review_at: '2026-12-01T00:00:00Z',
      interval_days: 1,
      review_count: 0,
    },
    softmax: {
      concept_id: 'softmax',
      concept_name: 'Softmax 权重分配',
      status: 'mastered',
      solo_level: 4,
      confidence: 0.88,
      evidence_ids: ['demo-softmax'],
      next_review_at: '2026-12-03T00:00:00Z',
      interval_days: 3,
      review_count: 1,
    },
    dot_product_variance: {
      concept_id: 'dot_product_variance',
      concept_name: '点积方差',
      status: 'tentative',
      solo_level: 2,
      confidence: 0.45,
      evidence_ids: ['demo-variance'],
      next_review_at: '2026-12-02T00:00:00Z',
      interval_days: 1,
      review_count: 0,
    },
  },
  misconceptions: [{
    misconception_id: 'demo-misconception',
    concept_id: 'scaled_dot_product_attention',
    description: '容易把除以 √dₖ 当作对 Softmax 权重的归一化。',
    resolved: false,
    evidence_quote: '除以根号 dₖ 是不是为了让权重加起来等于 1？',
  }],
  evidence_records: [
    {
      evidence_id: 'demo-variance',
      evidence_type: 'explain_in_own_words',
      is_classroom_evidence: true,
      evidence_quote: '维度更高时，点积累加的项变多；我还说不清方差和维度的关系。',
    },
    {
      evidence_id: 'demo-scaling',
      evidence_type: 'recall',
      is_classroom_evidence: true,
      evidence_quote: '缩放让较大的分数差变小，但我还不能解释为什么用根号 dₖ。',
    },
    {
      evidence_id: 'demo-softmax',
      evidence_type: 'teach_back',
      is_classroom_evidence: true,
      evidence_quote: '第二组分数差是 10，不是 1。取指数后，大分数分走的权重更多；整组加同一个数不会改变分数差，权重不变。',
    },
  ],
  proposition_graph: {
    propositions: [
      { prop_id: 'p1', statement: '在论文的独立性假设下，点积分数的方差为 dₖ。', domain_tag: 'Transformer' },
      { prop_id: 'p2', statement: '除以 √dₖ 后，分数的方差回到 1。', domain_tag: 'Transformer' },
    ],
    chains: [{ chain_id: 'c1', premise_prop_ids: ['p1'], conclusion_prop_id: 'p2', justification: '随机变量乘以常数时，方差乘以该常数的平方。' }],
  },
  user_insights: [
    {
      insight_id: 'demo-insight',
      category: 'effective_analogy',
      summary: '两组具体分数的对比，有助于理解 Softmax 的权重变化。',
      evidence_quote: '第二组分数差是 10，不是 1。',
      pinned: true,
      user_edited: false,
      confidence: 0.86,
      source_session_id: 'demo',
    },
    {
      insight_id: 'demo-friction',
      category: 'friction_trigger',
      summary: '从点积跳到方差时，容易漏检独立性这一假设。',
      evidence_quote: '项数变多就行吗？如果每一项不是独立的呢？',
      pinned: false,
      user_edited: false,
      confidence: 0.77,
      source_session_id: 'demo',
    },
  ],
}
