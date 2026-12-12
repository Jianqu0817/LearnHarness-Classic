import type {
  AssessmentJob, AssessmentProgress, Catalog, ClassroomEvent, ControlMode, CoursePlan, GroundingUpload, HomeworkPack,
  IntakeConfirmation, IntakeDecision, IntakeView, LearnerBlueprint, LiveSession, LiveView, PracticePreference, PracticeProblem, Scenario, SideChatExchange,
  SideChatInput, TargetDepth, TtsInput,
} from './protocol'

export const mockMode = import.meta.env.VITE_MOCK_MODE === 'true'
export const nativeWindow = new URLSearchParams(location.search).has('desktop')

export class RequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

async function fetchResponse(route: string, options: RequestInit = {}): Promise<Response> {
  const headers = new Headers(options.headers)
  if (typeof options.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(route, {...options, headers})
  if (!res.ok) {
    const info = await res.json().catch(() => ({detail:res.statusText}))
    throw new RequestError(typeof info?.detail === 'string' && info.detail ? info.detail : `请求失败（${res.status}）`, res.status)
  }
  return res
}

export async function request<T>(route: string, options?: RequestInit): Promise<T> {
  return (await fetchResponse(route, options)).json()
}

function post(body?: unknown): RequestInit {
  return {method:'POST', body:body === undefined ? undefined : JSON.stringify(body)}
}

const sessionPath = (id: string) => '/api/sessions/' + encodeURIComponent(id)
const intakePath = (id: string) => '/api/courses/intake/' + encodeURIComponent(id)

export const catalog = () => request<Catalog>('/api/personas')
export const sessions = async () => (await request<{sessions:LiveSession[]}>('/api/sessions')).sessions
export const getView = (id: string, signal?: AbortSignal) => request<LiveView>(sessionPath(id), {signal})
export type SessionOptions = {scenario?:Scenario; target_depth?:TargetDepth; source_doc_ids?:string[]}
export const createSession = (topic: string, persona_id: string, scene_id: string, options: SessionOptions = {}) =>
  request<{session:LiveSession; blueprint:LearnerBlueprint; course_plan:CoursePlan|null}>(
    '/api/sessions', post({topic, persona_id, scene_id, ...options}),
  )
export const submit = (id: string, message: string) =>
  request<{turn_id:string}>(sessionPath(id) + '/turns', post({message}))

export const startIntake = () =>
  request<{course_id:string;opening:string;view:IntakeView}>('/api/courses/intake', post())
// The current durable intake view includes the entire message history.
export const getIntake = (id: string, signal?: AbortSignal) => request<IntakeView>(intakePath(id), {signal})
export const sendIntakeMessage = (id: string, message: string) =>
  request<{view:IntakeView;decision:IntakeDecision}>(intakePath(id) + '/messages', post({message}))
export const confirmIntake = (id: string, confirmation: IntakeConfirmation) =>
  request<IntakeView>(intakePath(id) + '/confirm', post(confirmation))
export const prepareIntake = (id: string, persona_id: string, scene_id: string, signal?: AbortSignal) =>
  request<{session_id:string;session:LiveSession;blueprint:LearnerBlueprint}>(intakePath(id) + '/prepare', {...post({persona_id, scene_id}), signal})

export type SourceDoc = {
  doc_id:string;title:string;tier:string;source_url?:string;source_path?:string|null;chunks:{anchor_id:string;text:string;page:number}[]
  source_kind?:string|null;source_form?:'excerpt'|'summary'|null;author?:string|null
}
export const getDoc = (id: string) => request<SourceDoc>('/api/grounding/' + encodeURIComponent(id))

export function uploadGrounding(file: File, target: {course_id:string} | {session_id:string}) {
  const form = new FormData()
  form.set('file', file)
  if ('course_id' in target) form.set('course_id', target.course_id)
  else form.set('session_id', target.session_id)
  return request<GroundingUpload>('/api/grounding/upload', {method:'POST', body:form})
}

export type PracticeInput = {source_session_id?:string;topic?:string;concept_id?:string;learner_id?:string;persona_id?:string}
export const createPractice = (input: PracticeInput) =>
  request<{session:LiveSession;blueprint:LearnerBlueprint;problem:PracticeProblem}>('/api/sessions/practice', post(input))
export const nextLesson = (id: string) =>
  request<{session:LiveSession;blueprint:LearnerBlueprint;adaptation_diff:string[];course_plan:CoursePlan}>(
    sessionPath(id) + '/next-lesson', post(),
  )
export const homeworkPack = (id: string) => request<HomeworkPack>(sessionPath(id) + '/homework-pack')
export const updateMode = (id: string, control_mode: ControlMode) =>
  request<{session:LiveSession}>(sessionPath(id) + '/mode', {method:'PATCH', body:JSON.stringify({control_mode})})
export const abortTurn = (id: string) =>
  request<{session_id:string;aborted:boolean}>(sessionPath(id) + '/abort', post())
export const listReports = (id: string, signal?: AbortSignal) =>
  request<AssessmentProgress>(sessionPath(id) + '/reports', {signal})
export const assessSession = (id: string, wait = true) =>
  request<{assessment_job:AssessmentJob;memory_job:AssessmentJob}>(sessionPath(id) + '/assess?wait=' + wait, post())
export const createSideChat = (id: string, input: SideChatInput) =>
  request<{exchange:SideChatExchange}>(sessionPath(id) + '/side-chats', post(input))
export const listSideChats = (id: string, signal?: AbortSignal) =>
  request<{side_chats:SideChatExchange[]}>(sessionPath(id) + '/side-chats', {signal})

export const fetchTts = (input: TtsInput, signal?: AbortSignal) =>
  fetchResponse('/api/audio/tts', {...post(input), signal})
export const testTts = (input?: TtsInput, signal?: AbortSignal) =>
  fetchResponse('/api/audio/test', {...post(input), signal})

export type LlmProviderKind = 'openai_compat' | 'anthropic'
export type LlmTestInput = {
  provider_kind?: LlmProviderKind; base_url?: string; model?: string; api_key?: string; max_tokens?: number
}
export const testLlm = (input: LlmTestInput, signal?: AbortSignal) =>
  request<{ok:boolean;latency_ms:number;model:string;message:string}>('/api/settings/test-llm', {...post(input), signal})
export const getAudioCacheStats = (signal?: AbortSignal) =>
  request<{files:number;total_bytes:number}>('/api/audio/cache-stats', {signal})
export const clearAudioCache = () =>
  request<{deleted_files:number;freed_bytes:number}>('/api/audio/cache', {method:'DELETE'})
export const getHealth = (signal?: AbortSignal) =>
  request<{status:string;data_dir:string;kb_cards_indexed:number;fake_provider:boolean}>('/api/health', {signal})

export type LearnerProfilePreferences = {
  display_name: string
  background: string
  target_depth: TargetDepth
  preferred_control_mode: ControlMode
  practice_preference: PracticePreference
  pace_preference: 'gentle' | 'balanced' | 'fast'
}
const learnerMemoryPath = (id: string) => '/api/learners/' + encodeURIComponent(id) + '/memory'
export const getLearnerProfile = async (id: string, signal?: AbortSignal) =>
  (await request<{profile:LearnerProfilePreferences}>(learnerMemoryPath(id), {signal})).profile
export const patchLearnerProfile = async (id: string, patch: Partial<LearnerProfilePreferences>) =>
  (await request<{profile:LearnerProfilePreferences}>(learnerMemoryPath(id) + '/profile',
    {method:'PATCH', body:JSON.stringify(patch)})).profile

export type KnowledgeLevel = 'heard_of' | 'basic' | 'working' | 'advanced'
export type SelfReportedDomain = {domain:string; level:KnowledgeLevel; note:string}
export type OnboardingAnswers = {
  display_name:string; background:string; learning_goals:string[]; interests:string[]
  personality_tags:string[]; personality_note:string; teaching_styles:string[]; teaching_note:string
  habit_tags:string[]; habit_note:string; friction_points:string[]; knowledge:SelfReportedDomain[]
  target_depth:TargetDepth; pace_preference:'gentle'|'balanced'|'fast'
  preferred_control_mode:ControlMode; practice_preference:PracticePreference
}
export type OnboardingStatus = 'pending' | 'completed' | 'skipped'
export type OnboardingProfile = Partial<LearnerProfilePreferences> & {
  learning_goals?:string[]; interests?:string[]; personality_notes?:string; teaching_style_preferences?:string[]
  learning_habits?:string[]; friction_points?:string[]; self_reported_knowledge?:SelfReportedDomain[]
}
const onboardingPath = (id: string) => '/api/learners/' + encodeURIComponent(id) + '/onboarding'
export const getOnboarding = (id: string, signal?: AbortSignal) =>
  request<{status:OnboardingStatus; profile:OnboardingProfile}>(onboardingPath(id), {signal})
export const submitOnboarding = (id: string, answers: Partial<OnboardingAnswers>) =>
  request<{status:OnboardingStatus; profile:OnboardingProfile}>(onboardingPath(id), post(answers))
export const skipOnboarding = (id: string) =>
  request<{status:OnboardingStatus}>(onboardingPath(id) + '/skip', post())
export type ResetScope = 'memory' | 'all'
export const resetLearnerData = (id: string, scope: ResetScope) =>
  request<{scope:ResetScope; deleted_dirs:string[]}>(
    '/api/learners/' + encodeURIComponent(id) + '/reset-data', post({scope, confirm:true}))

/** A fetch stream can be cancelled on course switch. Reconnect from the last accepted sequence. */
export async function readSSE(route:string, signal:AbortSignal, accept:(event:ClassroomEvent)=>void, opened?:()=>void) {
  const res=await fetch(route,{signal,headers:{Accept:'text/event-stream'}})
  if(!res.ok || !res.body) throw Error(`无法连接课堂事件流（${res.status}）`)
  opened?.()
  const reader=res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer=''
  function dispatch(frame:string) {
    const data=frame.split(/\r?\n/).filter(line=>line.startsWith('data:'))
      .map(line=>line.slice(5).replace(/^ /, '')).join('\n')
    if (!data.trim()) return
    let event:ClassroomEvent
    try {
      event=JSON.parse(data)
    } catch {
      console.warn('Skipped malformed classroom SSE frame.')
      return
    }
    accept(event)
  }
  try {
    while(true) {
      const {done,value}=await reader.read()
      if(done) {
        if(buffer.trim()) dispatch(buffer)
        break
      }
      buffer+=value
      let separator:RegExpMatchArray|null
      while((separator=buffer.match(/\r?\n\r?\n/))) {
        const frame=buffer.slice(0,separator.index)
        buffer=buffer.slice(separator.index!+separator[0].length)
        dispatch(frame)
      }
    }
  }finally { reader.releaseLock() }
}
