import {z} from 'zod'
import {defaultPersona, emptyProfile, type Lesson, type Profile} from './engine/index.ts'
import {findEvidence, independentTransfer} from './engine/performance.ts'
import {contextCeiling} from './engine/model.ts'
import type {Snapshot} from './phone.ts'

const text = z.string()
const index = z.int().nonnegative()
const page = z.int().positive()
const uuid = z.uuid()
const link = z.url({protocol: /^https?$/})
const sourceKind = z.enum(['abstract', 'snippet', 'full'])
const hit = z.object({title: text, url: link, excerpt: text, date: text.optional(), kind: sourceKind})
const evidence = z.object({step: index, quote: text})
const insight = evidence.extend({note: text, scope: z.enum(['preference', 'topic']).optional()})
const status = z.enum(['mastered', 'tentative'])
const question = z.object({front: text, back: text, origin: z.enum(['answer', 'board']).optional()})
const profile: z.ZodType<Profile> = z.object({
  knowledge: z.array(z.object({lessonId: uuid, topic: text, status, evidence: evidence.optional()})),
  insights: z.array(insight.extend({lessonId: uuid})),
  reviews: z.array(question.extend({lessonId: uuid, topic: text, level: index.max(3), due: index})),
})
const input = z.object({
  topic: text, goal: text.optional(), background: text.optional(), temporary: z.boolean().optional(),
  scenario: z.enum(['exam', 'skill', 'paper', 'general']).optional(), minutes: z.number().optional(),
})
const citation = z.object({
  title: text, quote: text, id: uuid.optional(), page: page.optional(), url: link.optional(), kind: sourceKind.optional(),
})
const step = z.object({
  stage: index.max(2), title: text, say: text, question: text.optional(), mathHelp: z.boolean().optional(),
  mood: z.enum(['neutral', 'curious', 'explaining', 'encouraging', 'empathetic', 'point_board']),
  board: z.array(z.object({kind: z.enum(['text', 'code', 'formula', 'example']), text})),
  citations: z.array(citation), anchor: citation.optional(),
})
const lesson: z.ZodType<Lesson> = z.object({
  id: uuid, input, title: text, objective: text, stage: index.max(2),
  stages: z.array(z.object({
    kind: z.enum(['example', 'practice', 'transfer']), title: text, goal: text, check: text, cards: z.array(text),
  })).length(3),
  steps: z.array(step), attempts: z.array(z.object({
    step: index, text, hint: index, result: z.enum(['correct', 'retry', 'non_answer']),
  })), phase: z.enum(['next', 'answer', 'assess', 'done']), hint: index.max(4), sources: z.array(hit),
  report: z.object({
    summary: text, status, reason: text, evidence: evidence.optional(), solo: text, icap: text, friction: text,
    insight: insight.optional(), nextTopic: text, review: question,
  }).optional(),
})
const material = z.object({
  id: uuid, title: text, kind: z.enum(['text', 'image', 'pdf']), pages: page, size: index,
})
const allowance = z.object({id: uuid, from: page, to: page})
const draft = z.object({input, attachments: z.array(allowance), online: z.boolean(), parentId: uuid.optional()})
const thread = z.object({
  id: uuid, step: index, draft: text, selection: text.optional(),
  origin: z.object({id: uuid, page}).optional(),
  messages: z.array(z.object({role: z.enum(['user', 'assistant']), text})),
})
const job = z.object({
  kind: z.enum(['prepare', 'next', 'hint', 'answer', 'chat', 'assess']),
  text: text.optional(), threadId: uuid.optional(), partial: text.optional(), error: text.optional(),
})
const course = draft.extend({
  id: uuid, updated: index, cursor: index, answer: text, threads: z.array(thread),
  lesson: lesson.optional(), job: job.optional(), ended: z.boolean(),
  sources: z.array(hit), selectedUrls: z.array(text), searchInfo: text.optional(),
  searchResult: z.object({query:text, urls:z.array(text)}).optional(),
})
const prefs = z.object({
  contextTokens: z.int().positive().max(contextCeiling).optional(),
  palette: z.enum(['雾蓝', '松石', '琥珀', '鸢尾', '蔷薇']), dark: z.boolean(),
  themeMode: z.enum(['system', 'light', 'dark']).optional(),
  motion: z.enum(['full', 'saver', 'static']),
  grading: z.enum(['ask', 'auto', 'manual']),
  persona: z.object({name: text, tone: text, habit: text, body: text}),
})
const position = z.object({
  page, offset: z.number().nonnegative(), view: z.enum(['image', 'text']), zoom: z.number().min(1).max(3),
  imageLeft: z.number().nonnegative().optional(), imageTop: z.number().nonnegative().optional(),
})
const route = z.object({
  name: z.enum(['learn', 'library', 'settings', 'model', 'persona', 'profile', 'review', 'classroom',
    'summary', 'side', 'reader', 'timeline', 'sources', 'backup']),
  courseId: uuid.optional(), materialId: uuid.optional(), threadId: uuid.optional(), quote: text.optional(),
})
const schema = z.object({
  version: z.literal(1), courses: z.array(course), profile, prefs, draft,
  positions: z.record(uuid, position), notes: z.record(z.string(), text),
  imageDrafts: z.record(z.string(),text).optional(),
  reviewDraft: z.object({lessonId: uuid, text}).optional(),
  requiresTest: z.boolean(), unlocked: z.boolean(), resume: z.array(route),
})

export type Material = z.infer<typeof material>
export type Allowance = z.infer<typeof allowance>
export type Course = z.infer<typeof course>
export type Draft = z.infer<typeof draft>
export type Preferences = z.infer<typeof prefs>
export type StudyData = z.infer<typeof schema>
export type Thread = z.infer<typeof thread>
export type Job = z.infer<typeof job>
export type Route = z.infer<typeof route>
export type Position = z.infer<typeof position>

export function starter(): Draft {
  return {input: {topic: '', minutes: 20, temporary: false}, online: true, attachments: []}
}

export function fresh(): StudyData {
  return {
    version: 1, courses: [], notes: {}, positions: {}, profile: emptyProfile(), draft: starter(),
    prefs: {
      palette: '雾蓝', dark: false, motion: 'full', grading: 'ask',
      persona: {name: '', tone: '自然', habit: '', body: defaultPersona},
    },
    requiresTest: false, unlocked: false, resume: [],
  }
}

export function validate(snapshot: Snapshot) {
  const parsed = schema.safeParse(snapshot.data)
  const files = z.array(material).safeParse(snapshot.materials)
  if (!parsed.success || !files.success) throw Error('读不到完整的课堂记录，或数据版本不兼容。')
  const data = parsed.data
  const available = new Map(files.data.map(m => [m.id, m.pages]))
  const courses = new Map(data.courses.map(c => [c.id,c]))
  if (courses.size !== data.courses.length) throw Error('存在重复的课程编号。')
  for (const entry of [data.draft, ...data.courses]) {
    for (const {id, from, to} of entry.attachments) {
      if ((entry !== data.draft && from > to) || Math.max(from,to) > (available.get(id) ?? 0)) {
        throw Error('课程所需材料或页码缺失。')
      }
    }
  }
  for (const c of data.courses) {
    const l = c.lesson
    if (!l) continue
    if (l.id !== c.id || !!c.input.temporary !== !!l.input.temporary || c.cursor >= Math.max(1, l.steps.length)
      || l.attempts.some(a => !l.steps[a.step]?.question) || c.threads.some(t => !l.steps[t.step])
      || (l.phase === 'answer' && !l.steps[l.steps.length - 1]?.question)
      || (l.phase === 'done' && !l.report)) throw Error('备份中的课堂进度不完整。')
    const allowed = (id: string, page?: number) => c.attachments.some(a =>
      a.id === id && page !== undefined && page >= a.from && page <= a.to)
    if (c.threads.some(t => t.origin && !allowed(t.origin.id, t.origin.page))) {
      throw Error('追问所引用的材料页不在本课范围内。')
    }
    for (const s of l.steps) {
      for (const ref of s.anchor ? [...s.citations,s.anchor] : s.citations) {
        if (ref.id && !allowed(ref.id, ref.page)) {
          throw Error('课堂引用指向不存在或未授权的原文。')
        }
      }
    }
    if (l.report?.status === 'mastered') {
      const evidence = l.report.evidence
      const proof = evidence && findEvidence(l,evidence.step,evidence.quote)
      if (!proof || !independentTransfer(l,proof.attempt)) throw Error('掌握记录缺少可核对的独立作答。')
    }
  }
  const p = data.profile
  for (const item of [...p.knowledge, ...p.insights, ...p.reviews]) {
    const c = courses.get(item.lessonId)
    if (!c?.lesson?.report || c.input.temporary) throw Error('学习记录找不到可用的来源评课。')
    if ('status' in item && item.status === 'mastered' && (c.lesson.report.status !== 'mastered' ||
        !item.evidence || item.evidence.quote !== c.lesson.report.evidence?.quote ||
        item.evidence.step !== c.lesson.report.evidence.step)) throw Error('画像与来源作答不一致。')
    if ('note' in item && !findEvidence(c.lesson,item.step,item.quote)) throw Error('学习观察缺少原始作答。')
  }
  for (const r of data.resume) {
    const c = r.courseId ? courses.get(r.courseId) : undefined
    if (r.courseId && !c || r.materialId && !available.has(r.materialId) ||
        r.name === 'reader' && !r.materialId ||
        ['classroom','timeline','side','summary','sources'].includes(r.name) && !c ||
        ['timeline','summary','side'].includes(r.name) && !c?.lesson?.steps.length ||
        r.name === 'side' && !c?.threads.some(t => t.id === r.threadId)) {
      data.resume = []
      break
    }
  }
  return data
}

export function personaText(p: Preferences['persona']) {
  return [p.body, p.name && '称呼学习者为' + p.name, '讲课风格：' + p.tone, p.habit].filter(Boolean).join('\n')
}

export function defaultPosition(file: Material): Position {
  return {page: 1, offset: 0, view: file.kind === 'image' ? 'image' : 'text', zoom: 1}
}

export function dueCards(data: StudyData, now = Date.now()) {
  return data.profile.reviews.filter(card => card.due <= now).sort((a, b) => a.due - b.due)
}

export function title(c: Course) { return c.lesson?.title || c.input.topic }
export function keyFor(id: string, page: number) { return id + ':' + page }
