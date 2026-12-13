import type { EnginePorts, SearchHit } from '../ports.ts'

export const defaultPersona = '你是小Z，平时慢半拍的技术宅小狐，碰到关键条件会忽然认真。语气自然、轻松，偶尔吐槽自己的小失误。和成年人平等交谈，不用舞台动作、撒娇口癖或泛泛吹捧。'

export interface Page {
  id: string  // material id
  title: string
  page: number  // one-based
  text: string
}

export interface Context {
  ports: EnginePorts
  pages?: Page[]
  selectedPage?: Pick<Page, 'id' | 'page'>
  hits?: SearchHit[] // explicit lookup result for this lesson, [] means no matches
  profile?: Profile
  history?: Lesson[]
  parentId?: string
  sideMessages?: Message[] // local copy detection only, not sent to the grader
  persona?: string
  search?: boolean
  onStatus?: (message: string) => void
}

export interface LessonInput {
  topic: string
  goal?: string
  background?: string
  minutes?: number
  temporary?: boolean
  scenario?: 'exam' | 'skill' | 'paper' | 'general'
}

export interface Stage {
  kind: 'example' | 'practice' | 'transfer'
  title: string
  goal: string
  check: string
  cards: string[]
}

export interface Citation {
  title: string
  quote: string
  id?: string  // for local pages
  page?: number
  url?: string // for web hits
  kind?: SearchHit['kind']
}

export interface Step {
  stage: number // zero-based index into lesson.stages
  title: string
  board: { kind: 'text' | 'formula' | 'code' | 'example'; text: string }[]
  say: string
  mood: 'neutral' | 'curious' | 'explaining' | 'encouraging' | 'empathetic' | 'point_board'
  citations: Citation[]
  anchor?: Citation // on-device excerpt, never attributed to the teacher
  question?: string
  mathHelp?: boolean
}

export type Action =
  | { type: 'next' }
  | { type: 'hint' }
  | { type: 'answer'; text: string }
  | { type: 'skip' }

export interface Attempt {
  step: number
  text: string
  hint: number
  result: 'correct' | 'retry' | 'non_answer'
}

export interface Lesson {
  id: string
  input: LessonInput
  title: string
  objective: string
  stages: Stage[]
  stage: number
  steps: Step[]
  attempts: Attempt[]
  hint: number // 0..4
  // next: generate the first/next stage. answer: answer, hint or skip.
  // assess: ready to assess. done: report available.
  phase: 'next' | 'answer' | 'assess' | 'done'
  sources: SearchHit[]
  report?: Report
}

export interface Evidence {
  step: number // question step
  quote: string
}

export interface Insight extends Evidence {
  note: string
  scope?: 'preference' | 'topic'
}

export interface Report {
  summary: string
  status: 'tentative' | 'mastered'
  reason: string
  evidence?: Evidence
  solo: string
  icap: string
  friction: string
  insight?: Insight
  nextTopic: string
  review: ReviewContent
}

export interface ReviewContent {
  front: string
  back: string
  origin?: 'answer' | 'board'
}

export interface ReviewCard extends ReviewContent {
  lessonId: string
  topic: string
  level: number
  due: number // epoch ms
}

export interface Profile {
  knowledge: { lessonId: string; topic: string; status: Report['status']; evidence?: Evidence }[]
  insights: (Insight & { lessonId: string })[]
  reviews: ReviewCard[]
}

export interface Message {
  role: 'user' | 'assistant'
  text: string
}
