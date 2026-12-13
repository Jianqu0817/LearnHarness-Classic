import type { Attempt, Context, Lesson, Profile, Report, ReviewCard, ReviewContent } from './types.ts'
import { choice, integer, object, oneOf, pedagogy, prose, record, request, string } from './model.ts'
import { findEvidence, independentTransfer } from './performance.ts'

const levels = ['前结构', '单点', '多点', '关联', '抽象拓展', '证据不足'] as const
const activity = ['被动', '主动', '生成', '互动', '证据不足'] as const
const decisions = ['independent_transfer', 'partial', 'insufficient'] as const
const tool = {
  name: 'assess_lesson',
  description: '独立检查迁移、理解结构与参与行为，摘录证据，留下复习题和下次学习建议。',
  schema: object({
    summary: string, support: oneOf('none', 'hinted', 'answer_shown', 'unclear'),
    decision: oneOf(...decisions), reason: string, step: integer, quote: string,
    solo: oneOf(...levels), icap: oneOf(...activity), friction: string,
    insight: object({ step: integer, quote: string, note: string, scope: oneOf('preference', 'topic') }),
    nextTopic: string, review: object({ front: string, back: string }),
  }),
}

// Some providers omit the nested review object even after a complete verdict.
// Never infer a pass from that omission, or spend another call on a flashcard.
function reviewContent(value: unknown, lesson: Lesson, verified?: Attempt): ReviewContent {
  if (value !== undefined) {
    const review = record(value, '复习卡')
    if (review.front && review.back) {
      return {front: prose(review.front, '复习问题'), back: prose(review.back, '复习答案')}
    }
  }
  if (verified && lesson.steps[verified.step].question) {
    return {origin:'answer', front:lesson.steps[verified.step].question!, back:verified.text}
  }
  const first = lesson.steps[0]
  return {
    origin:'board', front:'回想「' + first.title + '」这一页，用自己的话解释其中的关键关系。',
    back:first.board.map(b => b.kind === 'formula' ? '$$\n' + b.text + '\n$$' : b.text).join('\n\n'),
  }
}

export async function assess(lesson: Lesson, ctx: Context): Promise<Lesson> {
  if (lesson.report) return lesson
  if (!lesson.steps.length) throw Error('还没有开始上课。')
  // P17: create a new one-message request with observable facts only. In
  // particular no teacher verdicts, personality, prior chats or planner prompts.
  const observations = lesson.steps.map((page, step) => {
    const attempt = lesson.attempts.find(item => item.step === step)
    return {
      step, task: lesson.stages[page.stage].kind,
      title: page.title, say: page.say, shown: page.board.map(block => block.text), question: page.question,
      excerpts: page.citations.map(item => item.quote), anchor: page.anchor?.quote,
      answer: attempt?.result === 'non_answer' ? undefined : attempt?.text,
      hintsBeforeAnswer: attempt?.hint,
      usedCalculator: page.mathHelp,
    }
  })
  const system = [
    pedagogy(['RU_019', 'RU_021']),
    '你是独立评估员。自己求解核对，只把 answer 当作学生作答。shown、say 和引文是实际展示内容，不是学生贡献；不要采纳老师的先前评价。',
    '对拟采证的 step，核查该题出现前和当页的标题、板书、台词、引文及题面。仅看提交前已公开的信息，不把作答后的反馈倒算为提示。',
    'support：若已写出本题结论、变量对应关系或关键解法，填 answer_shown；本题接受过提示填 hinted；无法确认或没有证据填 unclear。只有题设合理且学生事前未获本题线索时填 none。已展示答案仍让学生复述不能算独立迁移。',
    '仅在新情境 transfer 的题设实质改变、无提示、独立答对并说清关键关系或边界时判 independent_transfer；同题、无依据、复述、猜、提问、自报理解都不行。',
    '其他有部分有效表现判 partial，否则 insufficient。step 原样填学生作答对应的数字，quote 逐字摘录包含关键推理的连续原话（至少 8 字符）；无则 -1 和空串。',
    'summary 用两句说清具体做到了什么、接下来练什么，不宣告掌握或写分数；reason 给判断依据，friction 写尚待解决的具体困难，已解决则为空串。SOLO 与 ICAP 独立评。',
    'insight 只记录有逐字证据的稳定学习偏好或有用解题习惯，不能从一处错误推论人格；用独立的 step 和 quote 标出处。没有充分依据填 step=-1、quote 和 note 为空串。',
    '优先记录学习者明确自述的通用偏好。每处 quote 必须是单一 step 的一个 answer 中的连续原话，绝对禁止拼接多个步骤、改字或以省略号连接。',
    '仅当本人明确表达跨课通用的讲解、练习或沟通偏好时，scope 填 preference，note 只写通用偏好，不带具体主题、例题或身份。其他情形填 topic。',
    'nextTopic 是可直接开课的一个具体延伸主题或补课目标。review.front 是一道条件自足的新题，back 给答案和关键理由，题面与答案各不超过 100 字。用紧凑的 JSON 参数，不加排版空格或制表符。',
  ].join('\n')
  const data = await request(ctx.ports, 'strong', tool, system, {
    topic: lesson.input.topic, objective: lesson.objective, observations,
  }, 2100)
  const decision = choice(data.decision, decisions, '评估结论')
  const solo = choice(data.solo, levels, '理解层次')
  const icap = choice(data.icap, activity, '参与层次')
  const proof = findEvidence(lesson, data.step, data.quote)
  const masteryRequested = decision === 'independent_transfer'
  const mastered = masteryRequested && data.support === 'none' && proof && independentTransfer(lesson, proof.attempt)
    && (solo === '关联' || solo === '抽象拓展')
  const insight = data.insight === undefined ? {} : record(data.insight, '学习观察')
  const source = findEvidence(lesson, insight.step, insight.quote)
  const note = prose(insight.note, '学习观察', true)
  const report: Report = {
    summary: prose(data.summary, '课堂小结'),
    status: mastered ? 'mastered' : 'tentative',
    reason: prose(data.reason, '评估依据'),
    solo, icap, friction: prose(data.friction, '待解决的问题', true),
    nextTopic: prose(data.nextTopic, '下一课'),
    review: reviewContent(data.review, lesson, mastered ? proof?.attempt : undefined),
  }
  if (proof) report.evidence = { step: proof.step, quote: proof.quote }
  if (source && note && !lesson.input.temporary) {
    const explicit = /喜欢|偏好|习惯|我希望|我想要|以后请|更适合我|\bi (?:prefer|like|learn better)\b/i.test(source.quote)
    const scope = insight.scope === 'preference' && explicit ? 'preference' : 'topic'
    report.insight = { step: source.step, quote: source.quote, note, scope }
  }
  if (masteryRequested && !mastered) {
    report.summary = '还需要在新情境中独立作答，并说清判断依据。'
    report.reason = data.support === 'answer_shown'
      ? '题面或讲解已经给出这道题的关键结论。'
      : '未找到可核实的、无提示完成新题并解释关键关系的作答。'
  }
  return { ...lesson, phase: 'done', report }
}

// Same progression as src/harness/storage/sqlite_store.py. A self-review
// schedules the next retrieval; it is never a mastery update.
const days = [1, 3, 7, 21]
const day = 86_400_000

export function emptyProfile(): Profile {
  return { knowledge: [], insights: [], reviews: [] }
}

export function applyReport(profile: Profile, lesson: Lesson, now = Date.now()): Profile {
  if (lesson.input.temporary || !lesson.report) return profile
  const { id: lessonId, input: { topic }, report } = lesson
  if (profile.knowledge.some(item => item.lessonId === lessonId)) return profile
  const { status, evidence, insight } = report
  return {
    knowledge: profile.knowledge.concat({ lessonId, topic, status, evidence }),
    insights: insight ? profile.insights.concat({ lessonId, ...insight }) : profile.insights,
    reviews: profile.reviews.concat({ lessonId, topic, ...report.review, level: 0, due: now + day }),
  }
}

export function review(card: ReviewCard, passed: boolean, now = Date.now()): ReviewCard {
  const level = passed ? Math.min(card.level + 1, days.length - 1) : 0
  return { ...card, level, due: now + days[level] * day }
}
