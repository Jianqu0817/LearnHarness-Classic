import {useId, useState} from 'react'
import {Modal} from './dialog'
import {skipOnboarding, submitOnboarding, type OnboardingAnswers, type OnboardingProfile, type SelfReportedDomain, type KnowledgeLevel} from './connection'
import type {ControlMode, PracticePreference, TargetDepth} from './protocol'
import '../dashboard/dashboard.css'
import './onboarding.css'

const goals = ['应付考试', '提升工作技能', '读懂论文', '转行或求职', '兴趣探索', '做项目作品']
const interests = ['阅读', '游戏', '电影与剧集', '音乐', '运动健身', '旅行', '烹饪', '摄影与设计', '编程与数码', '动漫', '历史人文', '科学科普']
const personalities = ['外向', '内向', '好奇心强', '追求严谨', '容易焦虑', '慢热', '喜欢挑战', '容易分心', '完美主义', '随性']
const teachingStyles = ['先讲例子再讲原理', '先讲原理再做题', '多用比喻类比', '多画图看图', '一步步拆开讲', '直接给结论再补细节', '多提问让我自己想', '少说教、简洁']
const habits = ['早晨效率高', '晚上效率高', '每次 15 分钟左右', '每次半小时到一小时', '喜欢做笔记', '喜欢边做边学', '需要安静环境', '拖延到最后才开始', '靠截止日期推动', '喜欢定期复习']
const frictions = ['被问「听懂了吗」', '讲得太快', '术语太多', '例子太抽象', '被催促', '一次给太多内容', '被反复打断', '得不到明确答案']
const levels: {value: KnowledgeLevel; label: string}[] = [
  {value: 'heard_of', label: '听说过'}, {value: 'basic', label: '入门'},
  {value: 'working', label: '能独立使用'}, {value: 'advanced', label: '熟练'},
]
const depths: {value: TargetDepth; label: string}[] = [
  {value: 'overview', label: '了解大意'}, {value: 'apply', label: '能应用'}, {value: 'mastery', label: '深入掌握'},
]
const paces = [{value: 'gentle', label: '舒缓'}, {value: 'balanced', label: '适中'}, {value: 'fast', label: '快速'}] as const
const modes: {value: ControlMode; label: string}[] = [
  {value: 'guided', label: '老师带着走'}, {value: 'hybrid', label: '混合'}, {value: 'self_directed', label: '我自己探索'},
]
const practices: {value: PracticePreference; label: string}[] = [
  {value: 'dual_track', label: '互动练题＋课后作业'}, {value: 'practice_session', label: '只要互动练题'},
  {value: 'homework_pack', label: '只要课后作业'}, {value: 'oral_teachback', label: '用自己的话口头复述'},
  {value: 'none', label: '暂不需要练习'},
]
const stepTitles = ['关于你', '兴趣爱好', '性格', '喜欢的教法', '学习习惯', '已有的知识', '学习节奏']
const maxListItems = 12
const maxItemChars = 80
const maxKnowledgeItems = 20
type ChipField = 'learning_goals' | 'interests' | 'personality_tags' | 'teaching_styles' | 'habit_tags' | 'friction_points'
const chipFieldsByStep: ChipField[][] = [['learning_goals'], ['interests'], ['personality_tags'], ['teaching_styles'], ['habit_tags', 'friction_points']]

const split = (text: string) => text.split(/[，,、；;\n]/).map(item => item.trim()).filter(Boolean)
const unique = (items: string[]) => [...new Set(items)]
const pairedAnswers: [keyof OnboardingAnswers, keyof OnboardingAnswers][] = [
  ['personality_tags', 'personality_note'], ['teaching_styles', 'teaching_note'], ['habit_tags', 'habit_note'],
]

function ChipGroup({label, options, value, original, onChange, hint, draft, onDraftChange}: {
  label: string; options: string[]; value: string[]; original: string[]; onChange: (next: string[]) => void; hint?: string
  draft: string; onDraftChange: (next: string) => void
}) {
  const groupId = useId()
  const [error, setError] = useState('')
  const all = unique([...options, ...value])
  const apply = (next: string[]) => {
    const added = next.filter(item => !original.includes(item))
    if (added.some(item => Array.from(item).length > maxItemChars)) {
      setError(`每条新标签最多 ${maxItemChars} 字，请缩短后再添加。`)
      return false
    }
    if (added.length && next.length > maxListItems) {
      setError(`最多选择 ${maxListItems} 项。新增前请先移除一些已选项。`)
      return false
    }
    setError('')
    onChange(next)
    return true
  }
  const toggle = (item: string) => apply(value.includes(item) ? value.filter(v => v !== item) : [...value, item])
  const add = () => {
    const items = split(draft).map(item => original.includes(item) ? item : item.replace(/\s+/g, ' '))
    if (apply(unique([...value, ...items]))) onDraftChange('')
  }
  const limitId = `${groupId}-limits`
  const errorId = `${groupId}-error`
  return <fieldset className="onboarding-group" aria-describedby={limitId}>
    <legend>{label}</legend>
    {hint && <p className="study-muted">{hint}</p>}
    <div className="onboarding-chips">
      {all.map(item => <button key={item} type="button" className="onboarding-chip" aria-pressed={value.includes(item)}
        onClick={() => toggle(item)}>{item}</button>)}
    </div>
    <div className="onboarding-add">
      <input value={draft} placeholder="没有合适的？自己写一个，回车添加" aria-label={label + '：自定义'}
        aria-describedby={error ? `${limitId} ${errorId}` : limitId}
        onChange={event => { onDraftChange(event.target.value); setError('') }}
        onKeyDown={event => { if (event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); add() } }} />
      <button type="button" className="study-btn" onClick={add} disabled={!draft.trim()}>添加</button>
    </div>
    <p id={limitId} className="study-muted onboarding-limit">已选 {value.length} 项 · 每组最多 {maxListItems} 项，每条新标签最多 {maxItemChars} 字。
      {value.length > maxListItems && '原有选项可保留或移除。'}</p>
    {error && <p id={errorId} className="study-error onboarding-limit" role="alert">{error}</p>}
  </fieldset>
}

function Choice<T extends string>({label, value, options, onChange}: {
  label: string; value: T; options: readonly {value: T; label: string}[]; onChange: (next: T) => void
}) {
  return <fieldset className="onboarding-group">
    <legend>{label}</legend>
    <div className="onboarding-chips">
      {options.map(option => <button key={option.value} type="button" className="onboarding-chip"
        aria-pressed={value === option.value} onClick={() => onChange(option.value)}>{option.label}</button>)}
    </div>
  </fieldset>
}

function Note({label, value, onChange, placeholder, maxLength = 400}: {
  label: string; value: string; onChange: (v: string) => void; placeholder: string; maxLength?: number
}) {
  return <label className="study-field"><span>{label}</span>
    <textarea rows={3} value={value} maxLength={maxLength} placeholder={placeholder} onChange={event => onChange(event.target.value)} /></label>
}

function initial(profile?: OnboardingProfile | null): OnboardingAnswers {
  const joined = (items?: string[]) => items ?? []
  return {
    display_name: profile?.display_name && profile.display_name !== 'Learner' ? profile.display_name : '',
    background: profile?.background ?? '', learning_goals: joined(profile?.learning_goals),
    interests: joined(profile?.interests),
    personality_tags: profile?.personality_notes?.split('；').filter(item => item.trim()) ?? [],
    personality_note: '', teaching_styles: joined(profile?.teaching_style_preferences), teaching_note: '',
    habit_tags: joined(profile?.learning_habits), habit_note: '', friction_points: joined(profile?.friction_points),
    knowledge: profile?.self_reported_knowledge ?? [],
    target_depth: profile?.target_depth ?? 'apply', pace_preference: profile?.pace_preference ?? 'balanced',
    preferred_control_mode: profile?.preferred_control_mode ?? 'guided',
    practice_preference: profile?.practice_preference ?? 'dual_track',
  }
}

export function OnboardingWizard({learnerId, profile, redo = false, onDone, onClose}: {
  learnerId: string; profile?: OnboardingProfile | null; redo?: boolean; onDone: () => void; onClose: () => void
}) {
  const [step, setStep] = useState(0)
  const [original] = useState(() => initial(profile))
  const [answers, setAnswers] = useState(original)
  const [drafts, setDrafts] = useState<Partial<Record<ChipField, string>>>({})
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const set = <K extends keyof OnboardingAnswers>(key: K, value: OnboardingAnswers[K]) =>
    setAnswers(previous => ({...previous, [key]: value}))
  const last = step === stepTitles.length - 1

  const updateKnowledge = (index: number, patch: Partial<SelfReportedDomain>) =>
    set('knowledge', answers.knowledge.map((item, i) => i === index ? {...item, ...patch} : item))

  const chipGroup = (field: ChipField, label: string, options: string[], hint?: string) =>
    <ChipGroup key={field} label={label} options={options} value={answers[field]} original={original[field]} hint={hint}
      draft={drafts[field] ?? ''} onChange={value => set(field, value)}
      onDraftChange={draft => setDrafts(previous => ({...previous, [field]: draft}))} />

  function advance() {
    if (chipFieldsByStep[step]?.some(field => split(drafts[field] ?? '').length > 0)) {
      setError('还有自定义内容未添加。请点「添加」，或清空输入框后继续。')
      return
    }
    if (step === 5 && answers.knowledge !== original.knowledge) {
      if (answers.knowledge.some(item => !item.domain.trim() && (item.note.trim() || item.level !== 'basic'))) {
        setError('请为已填写的知识补上领域名称，或删除该行。')
        return
      }
      const domains = answers.knowledge.map(item => item.domain.trim().toLowerCase()).filter(Boolean)
      if (new Set(domains).size < domains.length) {
        setError('领域名称重复了，请合并或修改重复项。')
        return
      }
    }
    setError('')
    setStep(step + 1)
  }

  async function finish() {
    if (!last || saving) return
    setSaving(true); setError('')
    try {
      const valid = {...answers, knowledge: answers.knowledge.filter(item => item.domain.trim())}
      const changed = new Set((Object.keys(valid) as (keyof OnboardingAnswers)[]).filter(key =>
        JSON.stringify(valid[key]) !== JSON.stringify(original[key]),
      ))
      for (const [tags, note] of pairedAnswers) {
        if (changed.has(tags) || changed.has(note)) {
          changed.add(tags)
          changed.add(note)
        }
      }
      const patch = Object.fromEntries([...changed].map(key => [key, valid[key]])) as Partial<OnboardingAnswers>
      await submitOnboarding(learnerId, patch)
      onDone()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    } finally { setSaving(false) }
  }

  async function skip() {
    if (redo) { onClose(); return }
    setSaving(true); setError('')
    try { await skipOnboarding(learnerId); onClose() }
    catch (err) { setError(err instanceof Error ? err.message : '操作失败') }
    finally { setSaving(false) }
  }

  return <Modal label="个人画像问答" onClose={() => { if (!saving) void skip() }}>
    <form className="setup-panel onboarding" onSubmit={event => event.preventDefault()} noValidate>
      <header className="onboarding-head">
        <p className="onboarding-step" aria-live="polite">第 {step + 1} / {stepTitles.length} 步 · {stepTitles[step]}</p>
        <h2>{step === 0 ? (redo ? '更新你的个人画像' : '先认识一下你') : stepTitles[step]}</h2>
        <p className="study-muted">{step === 0
          ? '回答得越具体，老师越能贴合你。全部可以跳过，之后也能在「设置 → 学习偏好」和「记忆中心」里随时修改。'
          : '这些是你自己的说法，老师会参考它来调整讲法，但不会据此认定你已经学会。'}</p>
        <progress value={step + 1} max={stepTitles.length} aria-hidden="true" />
      </header>

      <div className="onboarding-body">
        {step === 0 && <>
          <label className="study-field"><span>怎么称呼你</span>
            <input value={answers.display_name} maxLength={40} onChange={event => set('display_name', event.target.value)} /></label>
          <Note label="你的身份与背景" value={answers.background} onChange={value => set('background', value)} maxLength={600}
            placeholder="例如：大三软件工程，学过线性代数和 Python，没接触过机器学习" />
          {chipGroup('learning_goals', '你想学东西的目的', goals)}
        </>}
        {step === 1 && chipGroup('interests', '平时喜欢做什么', interests, '老师会尽量用这些领域的例子来讲。')}
        {step === 2 && <>
          {chipGroup('personality_tags', '你觉得自己是什么样的人', personalities)}
          <Note label="补充说明（可选）" value={answers.personality_note} onChange={value => set('personality_note', value)}
            placeholder="例如：遇到不会的题容易烦躁，但被肯定后会很有动力" />
        </>}
        {step === 3 && <>
          {chipGroup('teaching_styles', '哪些讲法对你更有效', teachingStyles)}
          <Note label="补充说明（可选）" value={answers.teaching_note} onChange={value => set('teaching_note', value)}
            placeholder="例如：之前最喜欢的老师总是先让我猜结论，再一起验证" />
        </>}
        {step === 4 && <>
          {chipGroup('habit_tags', '你的学习习惯', habits)}
          <Note label="补充说明（可选）" value={answers.habit_note} onChange={value => set('habit_note', value)}
            placeholder="例如：工作日晚上 9 点以后学，周末可以连续学两小时" />
          {chipGroup('friction_points', '学习时容易让你烦躁或卡住的事', frictions)}
        </>}
        {step === 5 && <>
          <p className="study-muted">写下你已经接触过的知识和领域，并选一个大致程度。这是自述，老师会用一两个小问题确认，不会直接当作已掌握。</p>
          {answers.knowledge.map((item, index) => <div className="onboarding-knowledge" key={index}>
            <input value={item.domain} placeholder="领域或知识点，如：线性代数" aria-label={'已有知识 ' + (index + 1)}
              maxLength={60} onChange={event => updateKnowledge(index, {domain: event.target.value})} />
            <select value={item.level} aria-label="程度" onChange={event => updateKnowledge(index, {level: event.target.value as KnowledgeLevel})}>
              {levels.map(level => <option key={level.value} value={level.value}>{level.label}</option>)}
            </select>
            <input value={item.note} placeholder="补充（可选）" aria-label="补充" maxLength={200}
              onChange={event => updateKnowledge(index, {note: event.target.value})} />
            <button type="button" className="study-btn study-quiet" aria-label="删除这一行"
              onClick={() => set('knowledge', answers.knowledge.filter((_, i) => i !== index))}>删除</button>
          </div>)}
          <p className="study-muted onboarding-limit">已填 {answers.knowledge.filter(item => item.domain.trim()).length} 项 · 最多 {maxKnowledgeItems} 项。</p>
          <button type="button" className="study-btn" disabled={answers.knowledge.length >= maxKnowledgeItems}
            onClick={() => set('knowledge', [...answers.knowledge, {domain: '', level: 'basic', note: ''}])}>＋ 添加一项</button>
        </>}
        {step === 6 && <>
          <Choice label="大多数时候想学到什么程度" value={answers.target_depth} options={depths}
            onChange={value => setAnswers(previous => ({
              ...previous, target_depth:value,
              practice_preference:value !== 'overview' && previous.practice_preference === 'none' ? 'dual_track' : previous.practice_preference,
            }))} />
          <Choice label="讲课节奏" value={answers.pace_preference} options={paces} onChange={value => set('pace_preference', value)} />
          <Choice label="课堂由谁主导" value={answers.preferred_control_mode} options={modes} onChange={value => set('preferred_control_mode', value)} />
          <Choice label="练习方式" value={answers.practice_preference}
            options={answers.target_depth === 'overview' ? practices : practices.filter(item => item.value !== 'none')}
            onChange={value => set('practice_preference', value)} />
        </>}
      </div>

      {error && <p className="study-error" role="alert">{error}</p>}
      <footer className="onboarding-foot">
        <button type="button" className="study-btn study-quiet" disabled={saving} onClick={() => void skip()}>
          {redo ? '取消' : '稍后再说'}</button>
        <div className="study-inline">
          <button type="button" className="study-btn" disabled={saving || step === 0}
            onClick={() => { setError(''); setStep(step - 1) }}>上一步</button>
          {last
            ? <button type="button" className="study-btn study-primary" disabled={saving}
              onClick={() => void finish()}>{saving ? '正在保存…' : '完成'}</button>
            : <button type="button" className="study-btn study-primary" onClick={advance}>下一步</button>}
        </div>
      </footer>
    </form>
  </Modal>
}
