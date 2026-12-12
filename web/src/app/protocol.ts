export type Layout = 'stage' | 'studio'
export type Pointer = {target_id: string; style: 'pointer_stick' | 'chalk_circle' | 'chalk_underline' | 'pulse_focus'; label: string}
export type Directive = {emotion: string; pose: string; pointer?: Pointer | null; beat_index?: number; recommended_layout?: Layout | null}
export type Source = {doc_id:string; title?:string; quote:string; anchor_id:string; page?:number; tier?:string; source_url?:string}
export type Section = {stage_title:string; stage_index:number; total_stages:number}
export type ToolProgress = {tool_name:string; status:'running'|'done'|'error'; label:string; round_index:number}
export type ToolStatus = {toolName:string; status:ToolProgress['status']; label:string}
export type Card = {card_id?:string; title:string; prompt:string; options?:string[]; card_kind?:string; hint_level?:number}
export type Cue =
  | {type:'whiteboard_patch'; payload:Record<string, unknown>}
  | {type:'stage_directive'; payload:Directive}
  | {type:'source_highlight'; payload:Source}
  | {type:'stage_change'; payload:Section}
  | {type:'interaction_card'; payload:Card}
  | {type:'evidence_logged'; payload:{concept_name:string; final_status:string; evidence_quote:string}}
export type ClassroomEvent = {
  seq:number; turn_id?:string | null; session_id:string; visibility?:'user'|'internal'
} & (Cue | {type:'command_approval_request';payload:{request_id:string;command:string;cwd:string;risk:'read_only';expires_in:number}}
    | {type:'tool_progress';payload:ToolProgress}
    | {type:'text_message_content';payload:{message_id:string; delta:string}}
    | {type:'text_message_start'|'text_message_end'|'run_started'|'run_finished';payload:{message_id?:string; role?:"assistant"|"user"}}
    | {type:'run_error';payload:{error:string}})
export type LogEntry = {id:string;role:'user'|'assistant';content:string}
export type CatalogEntry = {id:string;name:string;description:string}
export type Catalog = {personas:CatalogEntry[];scenes:CatalogEntry[]}
export type ControlMode = 'guided' | 'hybrid' | 'self_directed'
export type Scenario = 'exam' | 'skill' | 'paper' | 'general'
export type TargetDepth = 'overview' | 'apply' | 'mastery'
export type PracticePreference = 'dual_track' | 'practice_session' | 'homework_pack' | 'oral_teachback' | 'none'
export type LiveSession = {
  session_id:string;learner_id:string;topic:string;persona_id?:string;scene_id?:string;source_doc_ids:string[]
  kind?:'teaching'|'practice';control_mode?:ControlMode;scenario?:Scenario
  active_problem_id?:string|null;active_turn_id?:string|null;current_stage_id?:string;current_stage_index?:number;turn_count:number;updated_at:string
  hint_level?:number;using_fallback_card?:boolean;needs_macro_replan?:boolean;macro_replan_reason?:string|null
}
export type LearnerBlueprint = {
  is_fallback?:boolean
  lesson_index?:number
  paradigm_template?:string
  positioning?:'interleaved_transfer'|'blocked_drill'
  element_interactivity?:'low'|'medium'|'high'
  override_reason?:string|null
  contract?:{target_depth?:TargetDepth;surface_style:string;verification_rule:string;session_frequency_note?:string;practice_preference?:PracticePreference}
  stages:{stage_id:string;title:string;objective:string;exit_criteria:string;target_concepts?:string[];
    task_class?:string;is_transfer_variant?:boolean;duration_minutes?:number|null}[]
  adaptation_diff:string[]
}
export type CoursePlan = {
  plan_id:string; topic:string; current_lesson_index:number
  plan_mode?:'multi_lesson_syllabus'|'rolling_single';rationale?:string
  milestones:{lesson_index:number;title:string;focus_concepts:string[];status:'pending'|'active'|'completed'|'skipped'}[]
}
export type TeachingTelemetry = {
  hint_level:number;hint_level_name:string;using_fallback_card:boolean;needs_macro_replan:boolean;macro_replan_reason:string
  active_directive:{target_role:string;action:string;trigger_condition:string;acceptance_check:string}|null
  active_strategies:{title:string;category:string}[]
}
export type ActiveProfileFactors = {
  display_name:string;target_depth:TargetDepth;pace_preference:'gentle'|'balanced'|'fast';preferred_control_mode:ControlMode
  interests:string[];teaching_style_preferences:string[];friction_points:string[]
  pinned_insights:{insight_id:string;category:string;summary:string}[]
  matched_concepts:{concept_id:string;concept_name:string;status:'mastered'|'tentative';solo_level:number|null}[]
  active_misconceptions:{misconception_id:string;description:string}[]
}
export type PracticeProblem = {problem_id:string;prompt:string}
export type SideChatInput = {question:string;selected_quote?:string;anchor_message_id?:string}
export type SideChatExchange = {
  exchange_id:string;question:string;answer:string;selected_quote:string|null;anchor_message_id:string|null
}
export type LiveView = {
  session:LiveSession
  messages:{message_id:string;role:'user'|'assistant';content:string;turn_id?:string|null;stage_id?:string|null;partial?:boolean}[]
  blueprint?:LearnerBlueprint
  side_chats?:SideChatExchange[]
  course_plan?:CoursePlan|null
  problem?:PracticeProblem|null
  teaching_telemetry?:TeachingTelemetry
  active_profile?:ActiveProfileFactors
}

export type IntakeDecision = {ready:boolean;needs_web_research:boolean;goal:string;level:string;scenario?:Scenario;target_depth?:TargetDepth}
export type IntakeConfirmation = {
  updated_at:string;topic:string;goal:string;starting_point:'background'|'apply';scenario:Scenario;target_depth:TargetDepth
}
export type GroundingUpload = {doc_id:string;title:string;chunk_count:number}
export type IntakeView = {
  id:string;title:string;phase:'intake'|'ready'|'lesson';updated_at:string
  preparation?:'researching'|'compiling'|null
  messages:{role:'user'|'assistant'|'system';content:string;speaker?:string}[]
  source_doc_ids:string[];attached_materials:GroundingUpload[];decision:IntakeDecision
  recovery?: {
    reason:'length'|'invalid_output'|'unanswered';topic:string;goal:string;latest_message:string;previous_goal:string
    scenario:Scenario;target_depth:TargetDepth
  } | null
}

export type HomeworkPack = {
  preference:PracticePreference
  quick:{duration_minutes:number;problems:{problem_id?:string;prompt:string}[]}|null
  deep:{duration_minutes:number;problems:{problem_id?:string;prompt:string}[]}|null
  oral:{duration_minutes:number;prompt:string;feynman_card:{label:string;prompt:string}[]}|null
}
export type AssessmentReport = {
  report_id:string;summary:string;overall_solo_level:number;dominant_icap_mode:'passive'|'active'|'constructive'|'interactive'
  tone_score:number;structure_score:number;pseudo_effective_flag:boolean
  proposed_mastery_updates:{
    concept_id:string;concept_name:string;proposed_status:'unseen'|'tentative'|'mastered'
    evidence_type:string;evidence_quote:string;solo_level:number;rationale:string;misconception_detected?:string|null
  }[]
  friction_points:{stage_id:string;turn_id:string|null;symptom:string;evidence_quote:string}[]
  directive:{action:string;trigger_condition:string;acceptance_check:string}
}
export type AssessmentJob = {job_id:string;status:'queued'|'running'|'completed'|'failed'|'aborted';error:string|null;result?:{report_id?:string}|null}
export type AssessmentProgress = {
  reports:AssessmentReport[]; assessment_job:AssessmentJob|null; memory_job:AssessmentJob|null
  assessment_current:boolean; memory_current:boolean
}

export type TtsInput = {text:string;emotion?:string;persona_id?:string;voice_id?:string}
export const demoPersonaId = 'zhipu_xiaoz'
export const demoCatalog:Catalog = {
  personas:[
    {id:demoPersonaId,name:'小Z',description:'平时慢半拍，说到推导就利落。'},
    {id:'mentor_warm',name:'暖予老师',description:'从直觉和小例子开始，慢慢把问题想清楚。'},
    {id:'professor_logic',name:'林序教授',description:'从前提到结论，逐步拆解问题。'},
  ],
  scenes:[{id:'study_warm',name:'暮色书房',description:'夕照、木书架与一方黑板。'},{id:'seminar_day',name:'日光研讨室',description:'明亮窗光下的共同推演。'}],
}
