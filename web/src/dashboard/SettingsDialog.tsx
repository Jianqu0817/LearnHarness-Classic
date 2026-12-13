import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  AudioLines, Check, ChevronDown, Clipboard, Database, Eye, EyeOff, Image,
  Mic, Moon, Palette, Plug, RotateCcw, SlidersHorizontal, Sun, UserRound, Volume2, X,
} from 'lucide-react'
import { Modal } from '../app/dialog'
import {
  clearAudioCache, getAudioCacheStats, getHealth, getLearnerProfile, nativeWindow,
  patchLearnerProfile, resetLearnerData, testLlm, testTts,
} from '../app/connection'
import type { LearnerProfilePreferences, ResetScope } from '../app/connection'
import type { CatalogEntry } from '../app/protocol'
import { audioEngine } from '../multimodal/audioEngine'
import { createSpeechInput, windowsVoiceTyping } from '../multimodal/speechInput'
import { SelectionPill } from '../theme/MotionShell'
import { AvatarRenderer } from '../theme/AvatarRenderer'
import { StagePaletteChoices, type StagePalette } from '../theme/StagePalette'
import './dashboard.css'

export interface DashboardSettings {
  theme: 'light' | 'dark'
  stage_palette: StagePalette
  font_scale: number
  default_persona_id: string
  default_scene_id: string
  default_view_mode: 'stage' | 'studio'
  typewriter_speed: 'normal' | 'fast' | 'off'
  auto_advance_speed: 'slow' | 'normal' | 'fast'
  tts_enabled: boolean
  sfx_enabled: boolean
  white_noise: boolean
  speech_volume: number
  speech_muted: boolean
  minimax_base_url: string
  minimax_tts_model: string
  minimax_voice_id: string
  minimax_persona_voice_ids: Record<string, string>
  minimax_group_id: string
  has_minimax_api_key: boolean
  llm_strong_model: string
  llm_model: string
  llm_cheap_model: string
  llm_vision_model: string
  llm_base_url: string
  llm_context_window?: number
  lh_anthropic_max_tokens: number
  has_llm_api_key: boolean
  has_anthropic_api_key: boolean
  fake_provider: boolean
}

type MutableSettings = Omit<DashboardSettings, 'has_llm_api_key' | 'has_anthropic_api_key' | 'has_minimax_api_key'>
type KeyField = 'llm_api_key' | 'anthropic_api_key' | 'minimax_api_key'
type KeyEdit = { value: string; clear?: boolean }
const clearKeyFields = {
  llm_api_key: 'clear_llm_api_key',
  anthropic_api_key: 'clear_anthropic_api_key',
  minimax_api_key: 'clear_minimax_api_key',
} as const
export type DashboardSettingsPatch = Partial<MutableSettings & Record<KeyField, string> &
  Record<typeof clearKeyFields[KeyField], boolean>>
export type SettingsTab = 'appearance' | 'learning' | 'models' | 'audio' | 'diagnostics'

interface SettingsDialogProps {
  settings: DashboardSettings
  isDemo: boolean
  localServices: boolean
  initialTab?: SettingsTab
  learnerId: string
  onUnlockAudio: () => void
  onSave: (patch: DashboardSettingsPatch) => Promise<void>
  onClose: () => void
  onOpenOnboarding?: () => void
  onProfileSaved?: () => void
  onDataReset?: (scope: ResetScope) => void
  personas: CatalogEntry[]
  activePersonaId: string
  scenes: CatalogEntry[]
}

const tabs = [
  { id: 'appearance', label: '外观与舞台', hint: '主题、老师和课堂的默认布置。', icon: Palette },
  { id: 'learning', label: '学习偏好', hint: '让新课堂从适合你的目标和节奏开始。', icon: UserRound },
  { id: 'models', label: '模型与 API', hint: '选择模型服务，填写密钥并确认连接。', icon: Plug },
  { id: 'audio', label: '语音与音效', hint: '调整朗读、麦克风支持和本地语音缓存。', icon: AudioLines },
  { id: 'diagnostics', label: '数据与诊断', hint: '查看当前运行状态及本机数据位置。', icon: Database },
] as const

const appearanceDefaults = {
  theme: 'light', stage_palette: 'classic', font_scale: 1, default_persona_id: 'zhipu_xiaoz', default_scene_id: 'clean_white',
  default_view_mode: 'stage', typewriter_speed: 'normal', auto_advance_speed: 'normal',
} as const
const primarySettings = [
  'theme', 'stage_palette', 'font_scale', 'default_persona_id', 'default_scene_id', 'default_view_mode', 'typewriter_speed',
  'auto_advance_speed', 'tts_enabled', 'sfx_enabled', 'white_noise', 'speech_muted', 'speech_volume',
] as const
const voiceFields = ['minimax_base_url', 'minimax_group_id', 'minimax_tts_model', 'minimax_voice_id'] as const
const modelFields = ['llm_base_url', 'llm_model', 'llm_strong_model', 'llm_cheap_model', 'llm_vision_model'] as const
const advancedModels = [
  { field: 'llm_strong_model', label: '强模型（备课与评估）' },
  { field: 'llm_cheap_model', label: '经济模型' },
  { field: 'llm_vision_model', label: '视觉模型' },
] as const
const profileFields: (keyof LearnerProfilePreferences)[] = [
  'display_name', 'background', 'target_depth', 'preferred_control_mode', 'practice_preference', 'pace_preference',
]
const presets = [
  { label: 'Z.AI GLM', protocol: 'Anthropic 兼容', url: 'https://api.z.ai/api/anthropic', model: 'glm-5.3-flash' },
  { label: '智谱 GLM', protocol: 'OpenAI 兼容', url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4.5-flash', strong: 'glm-4.5' },
  { label: '智谱 Coding', protocol: 'Anthropic 兼容', url: 'https://open.bigmodel.cn/api/anthropic', model: 'glm-4.5' },
  { label: 'DeepSeek', url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  { label: 'OpenAI', url: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
  { label: 'Anthropic', url: '', model: 'claude-haiku-4-5' },
  { label: '本地 Ollama', url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:14b' },
] as const
const anthropicOfficial = 'https://api.anthropic.com'
const openAiOfficial = 'https://api.openai.com/v1'
const sceneImages: Record<string, string> = {
  study_warm: '/assets/scenes/study_warm.webp',
  seminar_day: '/assets/scenes/seminar_day.webp',
}
// MiniMax's Mandarin system voices: https://platform.minimax.io/docs/faq/system-voice-id
const voices = [
  { label: '温暖女声', id: 'Chinese (Mandarin)_Warm_Girl' },
  { label: '清晰女声', id: 'Chinese (Mandarin)_Crisp_Girl' },
  { label: '温柔男声', id: 'Chinese (Mandarin)_Gentle_Youth' },
] as const
const keyLabels: Record<KeyField, string> = {
  llm_api_key: '服务 API Key', anthropic_api_key: 'Anthropic API Key', minimax_api_key: 'MiniMax API Key',
}
const keyFields: KeyField[] = ['llm_api_key', 'anthropic_api_key', 'minimax_api_key']
const profileOptions = {
  target_depth: { overview: '了解', apply: '能应用', mastery: '深入掌握' },
  preferred_control_mode: { guided: '老师引导', self_directed: '自主探索', hybrid: '混合' },
  practice_preference: { dual_track: '互动练题＋课后作业', practice_session: '互动练题', homework_pack: '课后作业', oral_teachback: '口头复述', none: '不安排练习' },
  pace_preference: { gentle: '慢一点', balanced: '循序渐进', fast: '快一点' },
} satisfies { [K in Exclude<keyof LearnerProfilePreferences, 'display_name' | 'background'>]: Record<LearnerProfilePreferences[K], string> }

function message(error: unknown) { return error instanceof Error ? error.message : '请求失败' }
function assetVoiceLabel(voiceId: string) { return voices.find(choice => choice.id === voiceId)?.label ?? voiceId }

function addChange<T extends object, K extends keyof T>(patch: Partial<NoInfer<T>>, base: T, key: K, value: T[K]) {
  if (base[key] !== value) patch[key] = value
}

function validEndpoint(value: string) {
  const url = URL.canParse(value) ? new URL(value) : undefined
  if (url && ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && !url.search && !url.hash) return url
}

function formatBytes(bytes: number) {
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(bytes / 1024 ** 2) + ' MB'
}

function Group({ label, children }: { label: string; children: ReactNode }) {
  return <fieldset className="study-settings-group"><legend>{label}</legend>{children}</fieldset>
}

function Segment<T extends string>({ label, value, choices, onChange }: {
  label: string; value: T; choices: ReadonlyArray<{ value: T; label: string; icon?: ReactNode }>; onChange: (value: T) => void
}) {
  const id = useId()
  return <div className="study-settings-row">
    <span id={id}>{label}</span>
    <div className="study-segment" role="group" aria-labelledby={id}>
      {choices.map(choice => <button type="button" key={choice.value} className="study-btn"
        aria-pressed={choice.value === value} onClick={() => onChange(choice.value)}>
        {choice.value === value && <SelectionPill layoutId={id} />}
        {choice.icon}{choice.label}
      </button>)}
    </div>
  </div>
}

function SettingSelect<T extends string>({ label, value, choices, onChange, exclude }: {
  label: string; value: T; choices: Record<T, string>; onChange: (value: T) => void; exclude?: T
}) {
  return <label className="study-field"><span>{label}</span>
    <select value={value} onChange={event => onChange(event.target.value as T)}>
      {(Object.keys(choices) as T[]).map(choice => <option key={choice} value={choice} disabled={choice === exclude}>{choices[choice]}</option>)}
    </select>
  </label>
}

function SettingToggle({ label, value, onChange }: { label: string; value: boolean; onChange: (value: boolean) => void }) {
  return <label className="study-settings-row"><span>{label}</span>
    <input className="study-settings-toggle" type="checkbox" role="switch" checked={value} onChange={event => onChange(event.target.checked)} />
  </label>
}

function SettingRange({ label, value, min, max, onChange }: {
  label: string; value: number; min: number; max: number; onChange: (value: number) => void
}) {
  const percent = Math.round(value * 100) + '%'
  return <label className="study-settings-row"><span>{label}</span><span className="study-inline">
    <input className="study-settings-range" type="range" min={min} max={max} step={0.05} value={value}
      aria-valuetext={percent} onChange={event => onChange(event.target.valueAsNumber)} />
    <output>{percent}</output></span>
  </label>
}

function KeyInput({ field, saved, draft, onChange, label = keyLabels[field], hint }: {
  field: KeyField; saved: boolean; draft?: KeyEdit; onChange: (value: string, clear?: boolean) => void; label?: string; hint?: string
}) {
  const [reveal, setReveal] = useState(false)
  const inputId = useId()
  const value = draft?.value ?? ''
  return <div className="study-field study-key">
    <label htmlFor={inputId}>{label}</label>
    <div className="study-key-input">
      <input id={inputId} type={reveal ? 'text' : 'password'} value={value} autoComplete="new-password" spellCheck={false}
        placeholder={draft?.clear ? '保存后清除' : saved ? '****' : hint ?? '输入 API Key'}
        onChange={event => onChange(event.target.value)} />
      <button type="button" className="study-btn study-quiet" disabled={!value} aria-label={reveal ? '隐藏' + label : '显示' + label}
        title={reveal ? '隐藏密钥' : '显示密钥'} onClick={() => setReveal(!reveal)}>
        {reveal ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
      </button>
    </div>
    {saved && <div className="study-inline">
      <button type="button" className="study-btn study-quiet study-key-clear" onClick={() => { setReveal(false); onChange('', !draft?.clear) }}>
        {draft?.clear ? '撤销清除' : '清除已存密钥'}
      </button>
      {draft?.clear && <small>点击「保存设置」后生效。</small>}
    </div>}
  </div>
}

function CatalogTiles({ type, label, items, value, settings, onChange }: {
  type: 'teacher' | 'scene'; label: string; items: CatalogEntry[]; value: string; settings: DashboardSettings; onChange: (value: string) => void
}) {
  return <Group label={label}>{items.length ? (
    <div className="study-settings-tiles" role="group" aria-label={label}>
      {items.map(item => {
        const selected = item.id === value
        const voice = settings.minimax_persona_voice_ids[item.id] || settings.minimax_voice_id
        const image = sceneImages[item.id]
        return <button type="button" className="study-settings-tile" data-tile={type} key={item.id}
          aria-pressed={selected} onClick={() => onChange(item.id)}>
          <span className="study-settings-thumb" aria-hidden="true">
            {type === 'teacher' ? <AvatarRenderer personaId={item.id} compact />
              : image ? <img src={image} alt="" /> : <Image />}
          </span>
          <span className="study-settings-tile-copy">
            <strong>{item.name}</strong><small>{item.description}</small>
            {type === 'teacher' && <span className="study-voice-caption" title={voice}>{voice ? assetVoiceLabel(voice) : '未配置音色'}</span>}
          </span>
          {selected && <Check className="study-settings-tile-check" aria-hidden="true" />}
        </button>
      })}
    </div>
  ) : <p className="study-muted">暂无可用选项。</p>}</Group>
}

function VoiceInput({ label, value, onChange, placeholder, disabled }: {
  label: string; value: string; onChange: (value: string) => void; placeholder: string; disabled?: boolean
}) {
  return <div className="study-settings-voice-field">
    <label className="study-field"><span>{label}</span><input disabled={disabled} value={value} placeholder={placeholder}
      onChange={event => onChange(event.target.value)} /></label>
    <div className="study-inline" role="group" aria-label={label + '推荐'}>
      {voices.map(voice => <button type="button" className="study-btn study-settings-chip" key={voice.id}
        aria-pressed={value.trim() === voice.id} disabled={disabled} onClick={() => onChange(voice.id)}>{voice.label}</button>)}
    </div>
  </div>
}

export function SettingsDialog({ settings, isDemo, localServices, learnerId, onSave, onClose, onUnlockAudio, initialTab, personas, activePersonaId, scenes, onOpenOnboarding, onProfileSaved, onDataReset }: SettingsDialogProps) {
  const [resetScope, setResetScope] = useState<ResetScope | null>(null)
  const [resetting, setResetting] = useState(false)
  const [resetError, setResetError] = useState('')
  const [tab, setTab] = useState<SettingsTab>(initialTab ?? 'appearance')
  const [edits, setEdits] = useState<Partial<MutableSettings>>({})
  const [keyEdits, setKeyEdits] = useState<Partial<Record<KeyField, KeyEdit>>>({})
  const [profile, setProfile] = useState<LearnerProfilePreferences>()
  const [profileEdits, setProfileEdits] = useState<Partial<LearnerProfilePreferences>>({})
  const [profileError, setProfileError] = useState('')
  const [maxTokens, setMaxTokens] = useState<string | null>(null)
  const [contextWindow, setContextWindow] = useState<string | null>(null)
  const [preset, setPreset] = useState<string>()
  const [voicePersona, setVoicePersona] = useState(activePersonaId)
  const [previewing, setPreviewing] = useState(false)
  const [previewError, setPreviewError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [probe, setProbe] = useState<Awaited<ReturnType<typeof testLlm>>>()
  const [probeError, setProbeError] = useState('')
  const [testing, setTesting] = useState(false)
  const [cache, setCache] = useState<Awaited<ReturnType<typeof getAudioCacheStats>>>()
  const [cacheVersion, setCacheVersion] = useState(0)
  const [cacheError, setCacheError] = useState('')
  const [cacheNotice, setCacheNotice] = useState('')
  const [clearingCache, setClearingCache] = useState(false)
  const [confirmCache, setConfirmCache] = useState(false)
  const [health, setHealth] = useState<Awaited<ReturnType<typeof getHealth>>>()
  const [healthError, setHealthError] = useState('')
  const [copyStatus, setCopyStatus] = useState('')
  const activeNav = useRef<HTMLButtonElement | null>(null)
  const probeController = useRef<AbortController | undefined>(undefined)
  const previewActive = useRef(false)
  const [speechSupported] = useState(() => createSpeechInput({ onTranscript: () => {} }).supported)
  const heading = tabs.find(item => item.id === tab)!

  useEffect(() => {
    if (isDemo) return
    const controller = new AbortController()
    setProfile(undefined)
    setProfileEdits({})
    setProfileError('')
    void getLearnerProfile(learnerId, controller.signal).then(setProfile, error => {
      if (!controller.signal.aborted) setProfileError('无法读取学习偏好：' + message(error))
    })
    return () => controller.abort()
  }, [isDemo, learnerId])

  useEffect(() => {
    if (!localServices || tab !== 'audio') return
    const controller = new AbortController()
    setCacheError('')
    void getAudioCacheStats(controller.signal).then(setCache, error => {
      if (!controller.signal.aborted) setCacheError('无法读取语音缓存：' + message(error))
    })
    return () => controller.abort()
  }, [localServices, tab, cacheVersion])

  useEffect(() => {
    if (isDemo || tab !== 'diagnostics') return
    const controller = new AbortController()
    setHealthError('')
    void getHealth(controller.signal).then(setHealth, error => {
      if (!controller.signal.aborted) setHealthError('无法读取本机服务状态：' + message(error))
    })
    return () => controller.abort()
  }, [isDemo, tab])

  useEffect(() => {
    activeNav.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [tab])

  useEffect(() => () => {
    probeController.current?.abort()
    if (previewActive.current) audioEngine.stop()
  }, [])

  function edit<K extends keyof MutableSettings>(key: K, value: MutableSettings[K]) {
    setEdits(previous => ({ ...previous, [key]: value }))
  }

  function editProfile<K extends keyof LearnerProfilePreferences>(key: K, value: LearnerProfilePreferences[K]) {
    setProfileEdits(previous => ({ ...previous, [key]: value }))
  }

  const draft = { ...settings, ...edits }

  // Preview only on the document. Closing without saving restores the persisted palette.
  useLayoutEffect(() => {
    if (draft.stage_palette === settings.stage_palette) return
    document.documentElement.dataset.palette = draft.stage_palette
    return () => { document.documentElement.dataset.palette = settings.stage_palette }
  }, [draft.stage_palette, settings.stage_palette])

  const draftProfile = profile && { ...profile, ...profileEdits }
  const profilePatch: Partial<LearnerProfilePreferences> = {}
  if (!isDemo && profile && draftProfile) {
    for (const key of profileFields) addChange(profilePatch, profile, key, draftProfile[key])
  }
  const profileChanged = Object.keys(profilePatch).length
  const voicePatch: DashboardSettingsPatch = {}
  const patch: DashboardSettingsPatch = {}
  for (const key of primarySettings) addChange(patch, settings, key, draft[key])

  if (localServices) {
    addChange(patch, settings, 'fake_provider', draft.fake_provider)
    for (const key of voiceFields) {
      if (edits[key] !== undefined) addChange(voicePatch, settings, key, draft[key].trim())
    }
    if (edits.minimax_persona_voice_ids) {
      const voiceMap = Object.fromEntries(Object.entries(draft.minimax_persona_voice_ids)
        .map(([id, voice]) => [id, voice.trim()]).filter(([, voice]) => voice))
      const savedVoices = settings.minimax_persona_voice_ids
      if (Object.keys(voiceMap).length !== Object.keys(savedVoices).length ||
        Object.entries(voiceMap).some(([id, voice]) => savedVoices[id] !== voice)) {
        voicePatch.minimax_persona_voice_ids = voiceMap
      }
    }
    for (const key of modelFields) {
      if (edits[key] !== undefined) addChange(patch, settings, key, draft[key].trim())
    }
    if (maxTokens !== null) addChange(patch, settings, 'lh_anthropic_max_tokens', Number(maxTokens))
    if (contextWindow !== null) addChange(patch, settings, 'llm_context_window', Number(contextWindow))
    for (const field of keyFields) {
      const key = keyEdits[field]
      const destination = field === 'minimax_api_key' ? voicePatch : patch
      if (key?.clear) destination[clearKeyFields[field]] = true
      else if (key?.value.trim()) destination[field] = key.value.trim()
    }
    Object.assign(patch, voicePatch)
  }
  const settingsChanged = Object.keys(patch).length
  const voiceChanged = Object.keys(voicePatch).length
  const changes = settingsChanged + profileChanged
  const anyStreaming = previewing || clearingCache
  const hasAppearanceChanges = (Object.keys(appearanceDefaults) as (keyof typeof appearanceDefaults)[])
    .some(key => draft[key] !== appearanceDefaults[key])

  const selectedTeacher = personas.find(persona => persona.id === voicePersona)
  const selectedVoice = draft.minimax_persona_voice_ids[voicePersona] ?? ''
  const savedKey = {
    llm_api_key: settings.has_llm_api_key,
    anthropic_api_key: settings.has_anthropic_api_key,
    minimax_api_key: settings.has_minimax_api_key,
  }
  const endpoint = validEndpoint(draft.llm_base_url.trim() || openAiOfficial)
  const savedEndpoint = validEndpoint(settings.llm_base_url.trim() || openAiOfficial)
  const changedOrigin = Boolean(endpoint && endpoint.origin !== savedEndpoint?.origin)
  const customAnthropic = endpoint?.pathname.replace(/\/+$/, '').endsWith('/anthropic')
  const officialAnthropic = endpoint?.origin === anthropicOfficial ||
    (!draft.llm_base_url.trim() && draft.llm_model.trim().startsWith('claude'))
  const modelKeyField = officialAnthropic ? 'anthropic_api_key' : 'llm_api_key'
  const alternateKeyField = officialAnthropic ? 'llm_api_key' : 'anthropic_api_key'
  const modelKey = keyEdits[modelKeyField]
  const alternateLabel = officialAnthropic ? 'OpenAI 兼容服务 API Key' : 'Anthropic 官方 API Key'
  const localOllama = endpoint?.hostname === '127.0.0.1' && endpoint.port === '11434'
  const saveConnectionFirst = changedOrigin && !officialAnthropic && savedKey.llm_api_key && !modelKey?.value.trim()

  function resetProbe() {
    probeController.current?.abort()
    setTesting(false)
    setProbe(undefined)
    setProbeError('')
  }

  function editKey(field: KeyField, value: string, clear = false) {
    if (field !== 'minimax_api_key') resetProbe()
    setKeyEdits(previous => ({
      ...previous, [field]: { value, clear },
    }))
  }

  function pickPreset(choice: typeof presets[number]) {
    resetProbe()
    setPreset(choice.label)
    const serviceChanged = draft.llm_base_url.trim().replace(/\/+$/, '') !== choice.url ||
      officialAnthropic !== (choice.label === 'Anthropic')
    setEdits(previous => ({
      ...previous,
      llm_base_url: choice.url,
      llm_model: choice.model,
      ...(serviceChanged ? { llm_strong_model: '', llm_cheap_model: '', llm_vision_model: '' } : {}),
      ...('strong' in choice ? { llm_strong_model: choice.strong } : {}),
    }))
    if (choice.label === '本地 Ollama') {
      setKeyEdits(previous => ({ ...previous, llm_api_key: { value: 'ollama' } }))
    }
  }

  function resetAppearance() {
    setEdits(previous => ({ ...previous, ...appearanceDefaults }))
    setTab('appearance')
  }

  async function probeModel() {
    resetProbe()
    const model = draft.llm_model.trim()
    if (!endpoint || !model) {
      setProbeError(!model ? '请填写主模型。' : '请填写有效的 HTTP(S) 服务地址，且不要附带凭据、查询或片段。')
      return
    }
    if (!modelKey?.value.trim() && (!savedKey[modelKeyField] || modelKey?.clear)) {
      setProbeError('请填写此服务的 API Key，再测试连接。')
      return
    }
    const controller = new AbortController()
    probeController.current = controller
    setTesting(true)
    try {
      if (saveConnectionFirst) {
        await onSave(Object.fromEntries(modelFields.map(field => [field, draft[field].trim()])))
      }
      const result = await testLlm({
        provider_kind: customAnthropic || officialAnthropic ? 'anthropic' : 'openai_compat',
        base_url: officialAnthropic ? anthropicOfficial : draft.llm_base_url.trim() || openAiOfficial,
        model, api_key: modelKey?.value.trim() || undefined,
      }, controller.signal)
      if (!controller.signal.aborted) setProbe(result)
    } catch (error) {
      if (!controller.signal.aborted) setProbeError(message(error))
    } finally {
      if (!controller.signal.aborted) {
        probeController.current = undefined
        setTesting(false)
      }
    }
  }

  async function preview() {
    if (previewing || saving || draft.speech_muted || draft.speech_volume === 0) return
    setPreviewError('')
    if (!(keyEdits.minimax_api_key?.value.trim() || (settings.has_minimax_api_key && !keyEdits.minimax_api_key?.clear))) {
      setPreviewError('请先填写 MiniMax API Key。'); return
    }
    setPreviewing(true)
    previewActive.current = true
    try {
      await audioEngine.playPreview(async signal => {
        if (voiceChanged) {
          await onSave(voicePatch)
          setEdits(previous => {
            const remaining = { ...previous }
            for (const field of voiceFields) delete remaining[field]
            delete remaining.minimax_persona_voice_ids
            return remaining
          })
          setKeyEdits(previous => ({ ...previous, minimax_api_key: undefined }))
          signal.throwIfAborted()
        }
        return testTts({ persona_id: voicePersona, text: '你好，我是' + (selectedTeacher?.name ?? '你的老师') + '。我们从一个小例子开始吧。' }, signal)
      }, draft.speech_volume)
      setCacheVersion(previous => previous + 1)
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) setPreviewError(message(error))
    } finally {
      previewActive.current = false
      setPreviewing(false)
    }
  }

  async function removeCache() {
    setClearingCache(true)
    setConfirmCache(false)
    setCacheError('')
    setCacheNotice('')
    try {
      const result = await clearAudioCache()
      setCacheNotice('已清除 ' + result.deleted_files + ' 个文件，释放 ' + formatBytes(result.freed_bytes) + '。')
      setCacheVersion(previous => previous + 1)
    } catch (error) {
      setCacheError('无法清空语音缓存：' + message(error))
    } finally {
      setClearingCache(false)
    }
  }

  async function copyDataDir() {
    if (!health) return
    try {
      await navigator.clipboard.writeText(health.data_dir)
      setCopyStatus('路径已复制。')
    } catch {
      setCopyStatus('无法访问剪贴板，请手动选中并复制路径。')
    }
  }

  async function runReset() {
    if (!resetScope) return
    setResetting(true)
    setResetError('')
    try {
      await resetLearnerData(learnerId, resetScope)
      onDataReset?.(resetScope)
    } catch (error) {
      setResetError('清除失败：' + message(error))
      setResetting(false)
    }
  }

  function close() {
    if (!saving && !previewing && !clearingCache && !resetting) onClose()
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!changes || saving || anyStreaming) return
    setSaveError('')
    const totalWindow = patch.llm_context_window
    if (totalWindow !== undefined && totalWindow !== 0 &&
      (!Number.isInteger(totalWindow) || totalWindow < 4096 || totalWindow > 10_000_000)) {
      setTab('models')
      setSaveError('模型总窗口请填写 4096 到 10000000 之间的整数，或留空自动判断。')
      return
    }
    if (patch.llm_model === '' || (patch.llm_base_url !== undefined && !endpoint) ||
      (patch.lh_anthropic_max_tokens !== undefined &&
        (!Number.isInteger(patch.lh_anthropic_max_tokens) || patch.lh_anthropic_max_tokens < 1))) {
      setTab('models')
      setSaveError(patch.llm_model === '' ? '请填写主模型。' :
        (!endpoint ? '请填写有效的 HTTP(S) 服务地址，且不要附带凭据、查询或片段。' : 'Anthropic 输出上限必须是正整数。'))
      return
    }
    if (patch.minimax_tts_model === '') {
      setTab('audio')
      setSaveError('请填写语音模型。')
      return
    }
    if (profileChanged && draftProfile?.practice_preference === 'none' && draftProfile.target_depth !== 'overview') {
      setTab('learning')
      setSaveError('目标为「能应用」或「深入掌握」时，请选择一种练习方式。')
      return
    }
    if (patch.sfx_enabled || patch.white_noise || (draft.tts_enabled && !draft.speech_muted && draft.speech_volume > 0 &&
      (patch.tts_enabled || patch.speech_muted === false || patch.speech_volume !== undefined || voiceChanged))) onUnlockAudio()

    setSaving(true)
    const [settingsResult, profileResult] = await Promise.allSettled([
      settingsChanged ? onSave(patch) : undefined,
      profileChanged ? patchLearnerProfile(learnerId, profilePatch) : undefined,
    ])
    const failures: string[] = []
    if (settingsResult.status === 'fulfilled') {
      setEdits({})
      setMaxTokens(null)
      setContextWindow(null)
      setKeyEdits({})
    } else {
      failures.push('设置未保存：' + message(settingsResult.reason))
    }
    if (profileResult.status === 'fulfilled') {
      if (profileResult.value) {
        setProfile(profileResult.value)
        onProfileSaved?.()
      }
      setProfileEdits({})
    } else {
      failures.push('学习偏好未保存：' + message(profileResult.reason))
    }
    setSaving(false)
    if (!failures.length) { onClose(); return }
    setSaveError(failures.join('；'))
  }

  function renderKey(field: KeyField, label?: string, hint?: string) {
    return <KeyInput key={field} field={field} label={label} hint={hint} saved={savedKey[field]}
      draft={keyEdits[field]} onChange={(value, clear) => editKey(field, value, clear)} />
  }

  return <Modal label="设置" onClose={close}>
    <form className="study-settings" onSubmit={save} noValidate>
      <header className="study-settings-heading">
        <span className="study-view-icon"><SlidersHorizontal aria-hidden="true" /></span>
        <div><h2>设置</h2><p>LearnHarness 工作台</p></div>
        <button type="button" className="study-btn study-quiet study-close" aria-label="关闭设置" disabled={saving || anyStreaming} onClick={close}><X /></button>
      </header>

      <div className="study-settings-shell">
        <nav className="study-settings-tabs" aria-label="设置分类">
          {tabs.map(({ id, icon: Icon, label }) => <button type="button" key={id} className="study-btn study-quiet"
            ref={tab === id ? activeNav : undefined} aria-pressed={tab === id} aria-controls="settings-content" onClick={() => setTab(id)}>
            {tab === id && <SelectionPill layoutId="settings-tab-pill" />}
            <Icon aria-hidden="true" />{label}
          </button>)}
        </nav>

        <section key={tab} className="study-settings-content" id="settings-content" aria-labelledby="settings-page-title" aria-busy={saving}>
          <div className="study-settings-page-header">
            <h3 id="settings-page-title">{heading.label}</h3><p>{heading.hint}</p>
          </div>
          <fieldset className="study-settings-page" disabled={saving}>
            {tab === 'appearance' && <>
              <div className="study-settings-preview" data-theme={draft.theme} style={{ fontSize: 14 * draft.font_scale }}>
                <span className="study-settings-preview-icon"><span aria-hidden="true">Aa</span></span>
                <div><strong>实时效果预览</strong><p>先从一个小例子开始吧。</p></div>
                <small>{draft.theme === 'light' ? '浅色' : '深色'} · {Math.round(draft.font_scale * 100)}%</small>
              </div>
              <Group label="显示">
                <Segment label="主题" value={draft.theme} choices={[
                  { value: 'light', label: '浅色', icon: <Sun aria-hidden="true" /> },
                  { value: 'dark', label: '深色', icon: <Moon aria-hidden="true" /> },
                ]} onChange={value => edit('theme', value)} />
                <SettingRange label="字体缩放" value={draft.font_scale} min={0.9} max={1.3} onChange={value => edit('font_scale', value)} />
              </Group>
              <Group label="主题配色">
                <StagePaletteChoices value={draft.stage_palette} onChange={value => edit('stage_palette', value)} />
              </Group>
              <CatalogTiles type="teacher" label="教师角色" items={personas} value={draft.default_persona_id}
                settings={draft} onChange={value => edit('default_persona_id', value)} />
              <CatalogTiles type="scene" label="课堂背景" items={scenes} value={draft.default_scene_id}
                settings={draft} onChange={value => edit('default_scene_id', value)} />
              <p className="study-muted">{isDemo ? '保存后将应用到示范课堂。' : '背景保存后应用；已有课堂保留原老师。'}</p>
              <Group label="舞台与节奏">
                <Segment label="默认进入模式" value={draft.default_view_mode} choices={[
                  { value: 'stage', label: '沉浸课堂' }, { value: 'studio', label: '工作台' },
                ]} onChange={value => edit('default_view_mode', value)} />
                <Segment label="逐字打字速度" value={draft.typewriter_speed} choices={[
                  { value: 'normal', label: '标准' }, { value: 'fast', label: '快速' }, { value: 'off', label: '关闭' },
                ]} onChange={value => edit('typewriter_speed', value)} />
                <Segment label="自动推进等待" value={draft.auto_advance_speed} choices={[
                  { value: 'slow', label: '慢' }, { value: 'normal', label: '标准' }, { value: 'fast', label: '快' },
                ]} onChange={value => edit('auto_advance_speed', value)} />
              </Group>
            </>}

            {tab === 'learning' && (isDemo
              ? <p className="study-empty">示范课堂不会读取或修改你的学习画像。进入在线课堂后即可设置。</p>
              : profileError ? <p className="study-error" role="alert">{profileError}</p>
              : !draftProfile ? <p className="study-muted" role="status">正在读取学习偏好…</p>
              : <>
                <Group label="基本资料">
                  <label className="study-field"><span>称呼</span><input value={draftProfile.display_name}
                    onChange={event => editProfile('display_name', event.target.value)} /></label>
                  <label className="study-field"><span>学科背景</span><textarea rows={3} value={draftProfile.background}
                    placeholder="例如：学过线性代数，没接触过机器学习" onChange={event => editProfile('background', event.target.value)} /></label>
                </Group>
                <Group label="新课堂的默认偏好">
                  <div className="study-fields-grid">
                    <SettingSelect label="默认深度" value={draftProfile.target_depth} choices={profileOptions.target_depth} onChange={value => {
                      setProfileEdits(previous => ({ ...previous, target_depth: value,
                        ...(value !== 'overview' && draftProfile.practice_preference === 'none' ? { practice_preference: 'dual_track' } : {}),
                      }))
                    }} />
                    <SettingSelect label="默认引导模式" value={draftProfile.preferred_control_mode}
                      choices={profileOptions.preferred_control_mode} onChange={value => editProfile('preferred_control_mode', value)} />
                    <SettingSelect label="练题偏好" value={draftProfile.practice_preference} choices={profileOptions.practice_preference}
                      exclude={draftProfile.target_depth === 'overview' ? undefined : 'none'} onChange={value => editProfile('practice_preference', value)} />
                    <SettingSelect label="教学节奏" value={draftProfile.pace_preference} choices={profileOptions.pace_preference}
                      onChange={value => editProfile('pace_preference', value)} />
                  </div>
                  <p className="study-muted">目标为「能应用」或「深入掌握」时，默认安排至少一种练习。</p>
                </Group>
                <Group label="详细个人画像">
                  <p className="study-muted">兴趣、性格、喜欢的教法、学习习惯和已有知识，会让老师的讲法更贴合你。随时可以重新填写，已填内容会自动带出。</p>
                  <div className="study-inline">
                    <button type="button" className="study-btn" onClick={onOpenOnboarding} disabled={!onOpenOnboarding || !!changes || saving}>填写或更新个人问卷</button>
                  </div>
                  {!!changes && <p className="study-muted">保存当前修改后，再打开个人问卷。</p>}
                </Group>
              </>)}

            {tab === 'models' && (!localServices
              ? <p className="study-empty">当前是独立演示页面。打开本机工作台即可保存模型与 API 设置。</p>
              : <>
                <Group label="课堂模型模式">
                  <Segment label="模型模式" value={draft.fake_provider ? 'fake' : 'real'} choices={[
                    { value: 'fake', label: '模拟模型' }, { value: 'real', label: '真实模型' },
                  ]} onChange={value => edit('fake_provider', value === 'fake')} />
                  <p className="study-settings-note">模拟模式只播放固定的注意力示例，不能解答自定义问题；真实模式会调用配置的模型服务，可能产生费用。</p>
                  <p className="study-muted">当前课堂使用{settings.fake_provider ? '模拟模型' : '真实模型'}。模式选择在保存后生效，生成回复期间不能切换。填写密钥或测试连接不会改变模式；测试连接仍会请求所填的服务。</p>
                </Group>
                <Group label="快速厂商预设">
                  <div className="study-inline" role="group" aria-label="快速厂商预设">
                    {presets.map(choice => <button key={choice.label} type="button" className="study-btn study-settings-chip"
                      aria-pressed={(preset ?? presets.find(item => item.url === draft.llm_base_url && item.model === draft.llm_model)?.label) === choice.label}
                      onClick={() => pickPreset(choice)}>
                      {choice.label}{'protocol' in choice && <small>· {choice.protocol}</small>}
                    </button>)}
                    <button type="button" className="study-btn study-settings-chip"
                      aria-pressed={preset === '自定义' || (!preset && !presets.some(item => item.url === draft.llm_base_url && item.model === draft.llm_model))}
                      onClick={() => setPreset('自定义')}>自定义</button>
                  </div>
                </Group>
                <Group label="服务连接">
                  <label className="study-field"><span>服务地址</span>
                    <input type="url" spellCheck={false} value={draft.llm_base_url} autoComplete="off"
                      placeholder={officialAnthropic ? '留空使用 Anthropic 官方地址' : '留空使用 OpenAI 官方地址'}
                      onChange={event => { resetProbe(); setPreset('自定义'); edit('llm_base_url', event.target.value) }} />
                  </label>
                  <label className="study-field"><span>主模型</span>
                    <input value={draft.llm_model} autoComplete="off" spellCheck={false} placeholder="如 gpt-4o-mini"
                      onChange={event => { resetProbe(); setPreset('自定义'); edit('llm_model', event.target.value) }} />
                  </label>
                  <label className="study-field"><span>模型总窗口（token，可选）</span>
                    <input type="number" min={4096} max={10000000} step={1} placeholder="自动（压缩上限 500000）"
                      value={contextWindow ?? (settings.llm_context_window || '')}
                      onChange={event => setContextWindow(event.target.value)} />
                    <small>若模型窗口较小，请按服务商提供的总量填写。系统会预留输出空间，历史自动压缩阈值不超过 500000 token。</small>
                  </label>
                  {renderKey(modelKeyField, officialAnthropic ? 'Anthropic API Key' : 'API Key', localOllama ? '本地默认填 ollama' : undefined)}
                  {localOllama && <p className="study-muted">Ollama 默认无需鉴权，兼容接口可填写占位值 <code>ollama</code>。</p>}

                  <div className="study-inline study-settings-probe">
                    <button type="button" className="study-btn" disabled={testing} onClick={() => void probeModel()}>
                      <Plug aria-hidden="true" />{testing ? '正在测试…' : saveConnectionFirst ? '保存地址并测试' : '测试连接'}
                    </button>
                    {probe && <span className={probe.ok ? 'study-feedback' : 'study-error'} role="status">
                      {probe.ok ? '连接成功' : '连接失败'} · {probe.latency_ms} ms{!probe.ok ? ' · ' + probe.message : ''}
                    </span>}
                    {probeError && <span className="study-error" role="alert">{probeError}</span>}
                  </div>
                </Group>
                <details className="study-settings-details">
                  <summary>高级：多槽位模型路由<ChevronDown aria-hidden="true" /></summary>
                  <div className="study-fields-grid">
                    {advancedModels.map(({ field, label }) => <label className="study-field" key={field}><span>{label}</span>
                      <input value={draft[field]} autoComplete="off" spellCheck={false} placeholder="留空则使用主模型"
                        onChange={event => edit(field, event.target.value)} />
                    </label>)}
                    <label className="study-field"><span>Anthropic 输出上限（tokens）</span>
                      <input type="number" step={1} min={1} value={maxTokens ?? settings.lh_anthropic_max_tokens}
                        onChange={event => setMaxTokens(event.target.value)} />
                    </label>
                  </div>
                  {renderKey(alternateKeyField, alternateLabel)}
                </details>
              </>)}

            {tab === 'audio' && <>
              <Group label="课堂声音">
                <SettingToggle label="逐拍朗读老师台词" value={draft.tts_enabled} onChange={value => edit('tts_enabled', value)} />
                <SettingRange label="朗读音量" value={draft.speech_volume} min={0} max={1} onChange={value => {
                  if (!value && previewActive.current) audioEngine.stop()
                  edit('speech_volume', value)
                }} />
                <SettingToggle label="静音朗读" value={draft.speech_muted} onChange={value => {
                  if (value && previewActive.current) audioEngine.stop()
                  edit('speech_muted', value)
                }} />
                <SettingToggle label="粉笔、翻页与证据提示音" value={draft.sfx_enabled} onChange={value => edit('sfx_enabled', value)} />
                <SettingToggle label="背景白噪音" value={draft.white_noise} onChange={value => edit('white_noise', value)} />
              </Group>
              <div className="study-settings-row study-settings-note">
                <span className="study-inline"><Mic aria-hidden="true" />{windowsVoiceTyping ? 'Windows 听写' : '浏览器听写'}</span>
                <span className="study-tag" data-status={windowsVoiceTyping || speechSupported ? 'mastered' : undefined}>
                  {windowsVoiceTyping ? '在发言框按 Win + H' : speechSupported ? '可使用麦克风输入' : '当前浏览器不支持'}
                </span>
              </div>
              {!localServices ? <p className="study-empty">打开本机工作台即可配置 MiniMax 并试听。</p> : <>
                <fieldset className="study-settings-group" disabled={previewing || clearingCache}>
                  <legend>MiniMax 语音服务</legend>
                  <label className="study-field"><span>服务节点</span>
                    <select value={draft.minimax_base_url} onChange={event => edit('minimax_base_url', event.target.value)}>
                      {!draft.minimax_base_url && <option value="">请选择服务节点</option>}
                      <option value="https://api.minimaxi.com">国内 · api.minimaxi.com</option>
                      <option value="https://api.minimax.cn">国内 · api.minimax.cn</option>
                      <option value="https://api.minimax.io">国际 · api.minimax.io</option>
                    </select>
                  </label>
                  {renderKey('minimax_api_key')}
                  <div className="study-fields-grid">
                    <label className="study-field"><span>Group ID（可选）</span><input value={draft.minimax_group_id}
                      onChange={event => edit('minimax_group_id', event.target.value)} /></label>
                    <label className="study-field"><span>语音模型</span><input value={draft.minimax_tts_model}
                      onChange={event => edit('minimax_tts_model', event.target.value)} /></label>
                  </div>
                  <VoiceInput label="默认音色 ID" value={draft.minimax_voice_id} placeholder="用于未单独设置音色的老师"
                    onChange={value => edit('minimax_voice_id', value)} />
                  <label className="study-field"><span>教师角色</span>
                    <select value={voicePersona} onChange={event => setVoicePersona(event.target.value)} disabled={!personas.length}>
                      {!selectedTeacher && <option value={voicePersona}>请选择</option>}
                      {personas.map(persona => <option key={persona.id} value={persona.id}>{persona.name}</option>)}
                    </select>
                  </label>
                  <VoiceInput label="角色音色 ID" value={selectedVoice} placeholder="留空则使用默认音色" disabled={!selectedTeacher}
                    onChange={value => edit('minimax_persona_voice_ids', { ...draft.minimax_persona_voice_ids, [voicePersona]: value })} />
                  <div className="study-inline">
                    <button type="button" className="study-btn" onClick={() => void preview()} disabled={Boolean(
                      previewing || saving || draft.speech_muted || draft.speech_volume === 0
                    )}><Volume2 aria-hidden="true" />{previewing ? '试听中…' : voiceChanged ? '保存语音配置并试听' : '试听'}{!previewing && selectedTeacher ? ' · ' + selectedTeacher.name : ''}</button>
                    <small className="study-muted">{draft.speech_muted || draft.speech_volume === 0 ? '取消静音并调高音量后可试听。' : '首次合成使用 MiniMax 额度。'}</small>
                  </div>
                  {previewError && <p className="study-error" role="alert">{previewError}</p>}
                </fieldset>
                <Group label="本地语音缓存">
                  <div className="study-settings-row">
                    <span>{cache ? '共 ' + cache.files + ' 个文件 · ' + formatBytes(cache.total_bytes) : cacheError ? '统计不可用' : '正在统计…'}</span>
                    <button type="button" className="study-btn study-danger" disabled={!cache?.files || anyStreaming || confirmCache}
                      onClick={() => setConfirmCache(true)}>{clearingCache ? '清理中…' : '清空缓存'}</button>
                  </div>
                  {confirmCache && <div className="study-settings-note study-confirm">
                    <p>清空已合成的语音。再次播放时可能需要重新合成。</p>
                    <div className="study-inline">
                      <button type="button" className="study-btn" onClick={() => setConfirmCache(false)}>保留缓存</button>
                      <button type="button" className="study-btn study-danger" disabled={anyStreaming} onClick={() => void removeCache()}>确认清空</button>
                    </div>
                  </div>}
                  {cacheError && <p className="study-error" role="alert">{cacheError}</p>}
                  {cacheNotice && <p className="study-feedback" role="status">{cacheNotice}</p>}
                </Group>
              </>}
            </>}

            {tab === 'diagnostics' && <>
              <Group label="运行环境">
                <dl className="study-meta-grid study-settings-meta">
                  <div><dt>课堂模式</dt><dd>{isDemo ? '示范回放' : health ? (health.fake_provider ? '模拟模型' : '实机模型') : '在线课堂'}</dd></div>
                  <div><dt>前端环境</dt><dd>{nativeWindow ? '桌面' : '浏览器'} · {import.meta.env.MODE}</dd></div>
                  {health && <>
                    <div><dt>本机服务</dt><dd>{health.status === 'ok' ? '运行正常' : health.status}</dd></div>
                    <div><dt>知识库</dt><dd>{health.kb_cards_indexed} 张已索引卡片</dd></div>
                  </>}
                </dl>
                {isDemo ? <p className="study-muted">进入在线课堂后可查看本机服务与数据目录。</p>
                  : healthError ? <p className="study-error" role="alert">{healthError}</p>
                  : !health && <p className="study-muted" role="status">正在读取本机服务状态…</p>}
              </Group>
              {health && <Group label="数据目录">
                <code className="study-settings-path">{health.data_dir}</code>
                <div className="study-inline">
                  <button type="button" className="study-btn" onClick={() => void copyDataDir()}><Clipboard aria-hidden="true" />复制数据目录路径</button>
                  {copyStatus && <span className="study-muted" role="status">{copyStatus}</span>}
                </div>
              </Group>}
              {!isDemo && localServices && <Group label="清除用户信息">
                <p className="study-muted">用于清理测试环境。不会删除模型与 API 设置、角色和语音缓存。清除后会重新出现首次问答。</p>
                <div className="study-inline">
                  <button type="button" className="study-btn study-danger" disabled={resetting} onClick={() => setResetScope('memory')}>仅清除学习画像与记忆</button>
                  <button type="button" className="study-btn study-danger" disabled={resetting} onClick={() => setResetScope('all')}>清除全部课程与记忆</button>
                </div>
                {resetScope && <div className="study-settings-note study-confirm" role="alertdialog" aria-label="确认清除">
                  <p>{resetScope === 'memory'
                    ? '将删除画像、知识掌握、误区、知识关联和学习习惯。已有课程保留。此操作无法撤销。'
                    : '将删除全部课程、课堂记录、上传资料、练习、评估报告以及所有学习记忆。此操作无法撤销。'}</p>
                  <div className="study-inline">
                    <button type="button" className="study-btn" disabled={resetting} onClick={() => setResetScope(null)}>取消</button>
                    <button type="button" className="study-btn study-danger" disabled={resetting} onClick={() => void runReset()}>{resetting ? '正在清除…' : '确认清除'}</button>
                  </div>
                </div>}
                {resetError && <p className="study-error" role="alert">{resetError}</p>}
              </Group>}
            </>}
          </fieldset>
        </section>
      </div>

      <footer className="study-settings-footer">
        {saveError && <p className="study-error" role="alert">{saveError}</p>}
        <div className="study-settings-footer-row">
          <div className="study-inline">
            <span className="study-settings-change" role="status">{changes ? changes + ' 项未保存修改' : '没有未保存修改'}</span>
            <button type="button" className="study-btn study-quiet" disabled={!hasAppearanceChanges || saving}
              onClick={resetAppearance}><RotateCcw aria-hidden="true" />重置外观默认</button>
          </div>
          <div className="study-inline">
            <button type="button" className="study-btn" disabled={saving || anyStreaming} onClick={close}>取消</button>
            <button type="submit" className="study-btn study-primary" disabled={!changes || saving || anyStreaming}>{saving ? '正在保存…' : '保存设置'}</button>
          </div>
        </div>
      </footer>
    </form>
  </Modal>
}
