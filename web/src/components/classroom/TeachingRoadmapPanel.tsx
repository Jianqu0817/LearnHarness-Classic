import {ArrowRight, Check, ChevronDown, Compass, Map, Route, Sparkles, UserRound, Waypoints} from 'lucide-react'
import type {ReactNode} from 'react'
import type {ActiveProfileFactors, ControlMode, CoursePlan, LearnerBlueprint, LiveSession, LiveView, Section, TeachingTelemetry} from '../../app/protocol'

const milestoneLabels = {active:'本课', completed:'已完成', pending:'待学习', skipped:'已跳过'}
const stageLabels = {active:'进行中', completed:'已完成', pending:'待推进'}
const paradigmLabels: Record<string, string> = {
  cognitive_apprenticeship:'认知学徒制', mastery_learning:'掌握学习',
}
const positioningLabels = {interleaved_transfer:'交错迁移', blocked_drill:'分块精练'}
const complexityLabels = {low:'低复杂度', medium:'中复杂度', high:'高复杂度'}
const controlLabels = {guided:'老师引导', hybrid:'共同推进', self_directed:'自主探索', socratic:'苏格拉底追问'}
const depthLabels = {overview:'了解', apply:'能应用', mastery:'深入掌握'}
const paceLabels = {gentle:'舒缓', balanced:'适中', fast:'快速'}
const categoryLabels: Record<string, string> = {
  '01_goal_and_decomposition':'目标拆解', '02_learner_diagnostics':'学情诊断',
  '03_pedagogical_patterns':'教学模式', '04_tutor_micro_skills':'执教微技能',
  '05_fewshot_dialogues':'对话示例', '06_assessment_rubrics':'评估标准',
  '07_meta_coaching':'学习策略', '08_domain_packs':'学科教法',
}
const hintLabels = ['独立尝试', '追问', '提示', '分步引导', '讲解后复述']

export type RoadmapEntryProps = {
  blueprint?: LearnerBlueprint; section?: Section | null; stageIndex?: number; onRoadmap?: () => void
}

function progress(section?: Section | null, stageIndex?: number) {
  return section?.stage_index ?? stageIndex ?? 0
}

export function RoadmapStageRibbon({blueprint, section, stageIndex, onRoadmap, compact = false}:
  RoadmapEntryProps & {compact?: boolean}) {
  const total = blueprint?.stages.length || section?.total_stages || 0
  if (!onRoadmap || !total) return null
  const index = progress(section, stageIndex)
  const title = section?.stage_title || blueprint?.stages[index]?.title
  const counter = `${index + 1}/${total}`
  const routeLabel = blueprint?.is_fallback ? '通用路线 · ' : ''
  const description = `${routeLabel}环节 ${counter}${title ? ` · ${title}` : ''}`

  if (compact) return <button type="button" className="stage-roadmap-button" aria-controls="classroom-drawer"
    aria-label={`查看路线，${description}`} title={description} onClick={onRoadmap}>
    <Route aria-hidden="true"/><b>{counter}</b>{title && <span>{routeLabel}{title}</span>}
  </button>

  return <div className="stage-ribbon">
    <span className="stage-ribbon__track" aria-hidden="true">
      {Array.from({length:total}, (_, step) => <i key={step}
        data-state={step < index ? 'completed' : step === index ? 'active' : 'pending'}/>)}
    </span>
    <span className="stage-ribbon__label"><b>{routeLabel}环节 {counter}</b>{title && <span> · {title}</span>}</span>
    <button type="button" className="stage-ribbon__link" aria-controls="classroom-drawer" onClick={onRoadmap}>
      查看路线<ArrowRight aria-hidden="true"/>
    </button>
  </div>
}

function Tags({values}: {values: string[]}) {
  if (!values.length) return null
  return <ul className="roadmap-tags">{values.map((value, index) => <li key={`${value}:${index}`}>{value}</li>)}</ul>
}

function Disclosure({label, children}: {label: string; children: ReactNode}) {
  return <details className="roadmap-disclosure">
    <summary>{label}<ChevronDown aria-hidden="true"/></summary>
    <div className="roadmap-disclosure__body">{children}</div>
  </details>
}

function DesignerRoadmap({coursePlan, blueprint}: {coursePlan?: CoursePlan | null; blueprint?: LearnerBlueprint}) {
  const contract = blueprint?.contract
  const design = [
    blueprint?.paradigm_template && (paradigmLabels[blueprint.paradigm_template] ?? blueprint.paradigm_template),
    blueprint?.positioning && positioningLabels[blueprint.positioning],
    blueprint?.element_interactivity && complexityLabels[blueprint.element_interactivity],
  ].filter((value): value is string => !!value)
  return <section className="roadmap-card" aria-label="教研员的宏观规划">
    <header className="roadmap-card__heading">
      <span className="roadmap-card__icon"><Map aria-hidden="true"/></span>
      <h4>课程路线<small>教研员 · 宏观规划</small></h4>
    </header>
    {coursePlan?.milestones.length ? <ol className="roadmap-rail roadmap-rail--course">
      {coursePlan.milestones.map(lesson => <li key={lesson.lesson_index} data-state={lesson.status}
        aria-current={lesson.status === 'active' ? 'step' : undefined}>
        <span className="roadmap-rail__node" aria-hidden="true">{lesson.status === 'completed' ? <Check/> : lesson.lesson_index}</span>
        <div className="roadmap-rail__body">
          <div className="roadmap-rail__heading"><strong>第 {lesson.lesson_index} 课 · {lesson.title}</strong>
            <span className="roadmap-status" data-state={lesson.status}>{milestoneLabels[lesson.status]}</span></div>
        </div>
      </li>)}
      {coursePlan.plan_mode === 'rolling_single' && <li data-state="extension">
        <span className="roadmap-rail__node" aria-hidden="true">···</span>
        <p className="roadmap-extension">课后依据表现动态生成下一课</p>
      </li>}
    </ol> : <p className="roadmap-muted">这节课没有跨课里程碑。</p>}
    <Tags values={design}/>
    {(coursePlan?.rationale || contract) && <Disclosure label={coursePlan?.rationale && contract ? '排课依据与学习契约' : contract ? '学习契约' : '排课依据'}>
      {coursePlan?.rationale && <p>{coursePlan.rationale}</p>}
      {contract && <dl className="roadmap-contract">
        <div><dt>表层迎合风格</dt><dd>{contract.surface_style}</dd></div>
        <div><dt>底层验收红线</dt><dd>{contract.verification_rule}</dd></div>
      </dl>}
    </Disclosure>}
    {(!!blueprint?.adaptation_diff.length || blueprint?.override_reason) && <Disclosure label="跨课改课日志">
      {!!blueprint.adaptation_diff.length && <ul className="roadmap-list">
        {blueprint.adaptation_diff.map((change, index) => <li key={`${change}:${index}`}>{change}</li>)}
      </ul>}
      {blueprint.override_reason && <p><strong>调整原因：</strong>{blueprint.override_reason}</p>}
    </Disclosure>}
  </section>
}

function TeacherNavigation({blueprint, session, section, telemetry, mode}: {
  blueprint?: LearnerBlueprint; session?: LiveSession; section?: Section | null
  telemetry?: TeachingTelemetry; mode?: keyof typeof controlLabels
}) {
  const index = progress(section, session?.current_stage_index)
  const hintLevel = telemetry?.hint_level ?? session?.hint_level
  const rescue = telemetry?.using_fallback_card ?? session?.using_fallback_card
  const replan = telemetry?.needs_macro_replan ?? session?.needs_macro_replan
  const replanReason = telemetry?.macro_replan_reason ?? session?.macro_replan_reason
  const directive = telemetry?.active_directive
  const strategies = telemetry?.active_strategies
  const depth = blueprint?.contract?.target_depth

  return <section className="roadmap-card roadmap-card--teacher" aria-label="老师的微观执教">
    <header className="roadmap-card__heading">
      <span className="roadmap-card__icon"><Compass aria-hidden="true"/></span>
      <h4>本课导航<small>老师 · 微观执教</small></h4>
    </header>
    {blueprint?.stages.length ? <ol className="roadmap-rail roadmap-rail--stages">
      {blueprint.stages.map((stage, step) => {
        const state = step === index ? 'active' : step < index ? 'completed' : 'pending'
        return <li key={stage.stage_id} data-state={state} aria-current={state === 'active' ? 'step' : undefined}>
          <span className="roadmap-rail__node" aria-hidden="true">{state === 'completed' ? <Check/> : step + 1}</span>
          <details open={state === 'active'} className="roadmap-stage">
            <summary>
              <span className="roadmap-rail__heading"><strong>{stage.title}</strong><ChevronDown aria-hidden="true"/></span>
              <span className="roadmap-stage__meta">
                <span className="roadmap-status" data-state={state}>{stageLabels[state]}</span>
                {stage.duration_minutes != null && <span>约 {stage.duration_minutes} 分钟</span>}
                {stage.is_transfer_variant && <span className="roadmap-transfer">迁移检验</span>}
              </span>
            </summary>
            <div className="roadmap-stage__body">
              {stage.objective && <p>{stage.objective}</p>}
              {stage.exit_criteria && <p><strong>完成条件：</strong>{stage.exit_criteria}</p>}
            </div>
          </details>
        </li>
      })}
    </ol> : <p className="roadmap-muted">{section ? `当前环节：${section.stage_title}` : '本课尚无环节安排。'}</p>}
    {(depth || mode || hintLevel != null || rescue) && <div className="roadmap-live">
      <div className="roadmap-live__heading">
        <strong>实时执教</strong>
        {mode && <span className="roadmap-status" data-state="active">当前主导：{controlLabels[mode]}</span>}
      </div>
      {depth && <Tags values={[`本课目标：${depthLabels[depth]}`]}/>}
      {hintLevel != null && <div className="roadmap-hints">
        <p>提示阶梯<span><b>{hintLevel}</b> · {hintLabels[hintLevel]}</span></p>
        <ol aria-label="五级提示阶梯">
          {hintLabels.map((label, level) => <li key={label} title={`${level} · ${label}`}
            data-state={level === hintLevel ? 'active' : undefined} aria-current={level === hintLevel ? 'step' : undefined}>
            <i aria-hidden="true"/><span>{label}</span>
          </li>)}
        </ol>
      </div>}
      {rescue && <span className="roadmap-fallback"><Sparkles aria-hidden="true"/>已启用降阶支架</span>}
    </div>}
    {replan && <div className="roadmap-note" data-tone="warm">
      <strong>老师建议下轮由教研员调整路线</strong>{replanReason && <p>{replanReason}</p>}
    </div>}
    {directive && <div className="roadmap-note">
      <strong>上节评估改课指令</strong><p>{directive.action}</p>
      {directive.trigger_condition && <small>触发时机：{directive.trigger_condition}</small>}
    </div>}
    {!!strategies?.length && <Disclosure label="教法透视">
      <ul className="roadmap-strategies">
        {strategies.map(({title, category}, step) => <li key={`${title}:${step}`}>
          <span>{title}</span><span className="roadmap-status">{categoryLabels[category] ?? category}</span>
        </li>)}
      </ul>
      <small>只展示当前教法策略名称，不展示底层提示词。</small>
    </Disclosure>}
  </section>
}

function ProfileStrip({profile, onOpenMemory}: {profile?: ActiveProfileFactors; onOpenMemory: () => void}) {
  const coordinates = [profile?.target_depth && `默认目标：${depthLabels[profile.target_depth]}`,
    profile?.pace_preference && `偏好节奏：${paceLabels[profile.pace_preference]}`,
    profile?.preferred_control_mode && `默认主导：${controlLabels[profile.preferred_control_mode]}`,
  ].filter((value): value is string => !!value)
  return <section className="roadmap-card roadmap-card--profile" aria-label="个人默认与课堂参考">
    <header className="roadmap-card__heading">
      <span className="roadmap-card__icon"><UserRound aria-hidden="true"/></span>
      <h4>个人默认与课堂参考</h4>
      <button type="button" className="roadmap-memory" onClick={onOpenMemory}>查看完整画像<ArrowRight aria-hidden="true"/></button>
    </header>
    {!profile ? <p className="roadmap-muted">暂无可展示的画像资料。</p> : <>
      <Tags values={coordinates}/>
      <dl className="roadmap-profile">
        {!!profile.interests.length && <div><dt>类比素材</dt><dd><Tags values={profile.interests}/></dd></div>}
        {!!profile.teaching_style_preferences.length && <div><dt>偏好教法</dt><dd><Tags values={profile.teaching_style_preferences}/></dd></div>}
        {!!profile.friction_points.length && <div><dt>自述卡点</dt><dd><Tags values={profile.friction_points}/></dd></div>}
        {!!profile.pinned_insights.length && <div><dt>置顶洞察</dt><dd><ul className="roadmap-list">
          {profile.pinned_insights.map(insight => <li key={insight.insight_id}>{insight.summary}</li>)}
        </ul></dd></div>}
        {!!profile.matched_concepts.length && <div><dt>课堂实证参考</dt><dd><ul className="roadmap-profile__concepts">
          {profile.matched_concepts.map(concept => <li key={concept.concept_id}>
            {concept.concept_name}<span className="roadmap-status" data-state={concept.status === 'mastered' ? 'completed' : 'pending'}>
              {concept.status === 'mastered' ? '已掌握' : '初步理解'}
            </span>
          </li>)}
        </ul></dd></div>}
        {!!profile.active_misconceptions.length && <div><dt>待解误区</dt><dd><ul className="roadmap-list">
          {profile.active_misconceptions.map(item => <li key={item.misconception_id}>{item.description}</li>)}
        </ul></dd></div>}
      </dl>
    </>}
  </section>
}

export function TeachingRoadmapPanel({snapshot, section, mode, isDemo, onOpenMemory}: {
  snapshot?: LiveView | null; section?: Section | null; mode?: ControlMode | 'socratic'
  isDemo: boolean; onOpenMemory: () => void
}) {
  if (!snapshot && !section) return <div className="roadmap-empty">
    <Route aria-hidden="true"/><strong>路线会随课堂展开</strong>
    <p>打开一节课后，在这里查看课程安排和本课进度。</p>
  </div>
  const session = snapshot?.session
  if (session?.kind === 'practice') return <div className="teaching-roadmap">
    <div className="roadmap-empty">
      <Waypoints aria-hidden="true"/><strong>当前是独立练习</strong>
      <p>练习按题目推进，没有课程里程碑或授课环节。回到授课课堂就能查看教学路线。</p>
    </div>
    <ProfileStrip profile={snapshot?.active_profile} onOpenMemory={onOpenMemory}/>
  </div>

  return <div className="teaching-roadmap">
    {isDemo && <span className="roadmap-demo"><Sparkles aria-hidden="true"/>示范课路线</span>}
    {snapshot?.blueprint?.is_fallback && <div className="roadmap-note" data-tone="warm">
      <strong>本课使用通用路线</strong><p>专门备课未能生成可用安排，老师会按通用环节带你学习。</p>
    </div>}
    <DesignerRoadmap coursePlan={snapshot?.course_plan} blueprint={snapshot?.blueprint}/>
    <TeacherNavigation blueprint={snapshot?.blueprint} session={session} section={section}
      telemetry={snapshot?.teaching_telemetry} mode={mode ?? session?.control_mode}/>
    <ProfileStrip profile={snapshot?.active_profile} onOpenMemory={onOpenMemory}/>
  </div>
}
