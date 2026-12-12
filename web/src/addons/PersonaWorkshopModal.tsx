import { Check, ChevronRight, Copy, FileArchive, ImagePlus, Plus, Trash2, Upload, Volume2, X } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { request, testTts } from '../app/connection'
import { Modal } from '../app/dialog'
import { audioEngine } from '../multimodal/audioEngine'
import './persona-workshop.css'

const workshop = '/api/personas/workshop'
const expressions = {
  neutral: '待机', explaining: '讲解', point_board: '指板', curious: '追问', encouraging: '认可', empathetic: '体谅',
} as const
type Expression = keyof typeof expressions
const expressionKeys = Object.keys(expressions) as Expression[]
const rigLabels = { sprite: '差分立绘', layered_2d: '分层立绘', live2d: 'Live2D', inochi2d: 'Inochi2D', langcore: 'LangCore Live2D' } as const
const imageAccept = '.png,.webp,image/png,image/webp'

type Voice = { style_prompt: string; catchphrase: string; forbidden_words: string[]; minimax_voice_id: string }
type Character = {
  id: string; name: string; description: string; rig_type: keyof typeof rigLabels; source: 'user' | 'builtin';
  deletable: boolean; portrait_url: string; sprites: Record<string, string>; voice: Voice;
}
type Draft = { name: string; description: string; appearance: string; style: string; catchphrase: string; forbidden: string; voice: string }
type ModelPreview = Pick<Character, 'name' | 'description' | 'voice' | 'rig_type'> & { portrait: string | null }
type ModelUpload = { kind: 'archive' | 'inp'; file: File; portrait?: File }
type Catalog = { personas: Character[]; prompt_template: string }
type ImageFile = { file: File; url: string }
type ImageFiles = Partial<Record<Expression, ImageFile>>

const emptyDraft: Draft = { name: '', description: '', appearance: '', style: '', catchphrase: '', forbidden: '', voice: '' }
const errorText = (error: unknown) => error instanceof Error ? error.message : '操作失败，请重试。'
const isRaster = (file: File) => /\.(png|webp)$/i.test(file.name)
const isZip = (file: File) => /\.zip$/i.test(file.name)
const isInp = (file: File) => /\.inp$/i.test(file.name)
const fileSize = (bytes: number) => bytes < 1024 * 1024
  ? `${Math.ceil(bytes / 1024)} KiB` : `${(bytes / 1024 / 1024).toFixed(1)} MiB`

function appendModel(form: FormData, model: ModelUpload) {
  form.set(model.kind === 'archive' ? 'archive' : 'model', model.file)
  if (model.portrait) form.set('portrait', model.portrait)
}

interface Props {
  onClose: () => void
  onCatalogChanged: () => void | Promise<void>
  onUsePersona?: (personaId: string) => void | Promise<void>
}

export function PersonaWorkshopModal({ onClose, onCatalogChanged, onUsePersona }: Props) {
  const [tab, setTab] = useState<'catalog' | 'create'>('catalog')
  const [catalog, setCatalog] = useState<Catalog>()
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [selectedId, setSelectedId] = useState('zhipu_xiaoz')
  const [draft, setDraft] = useState(emptyDraft)
  const [kind, setKind] = useState<'sprite' | ModelUpload['kind']>('sprite')
  const [imageFiles, setImageFiles] = useState<ImageFiles>({})
  const [modelUpload, setModelUpload] = useState<ModelUpload>()
  const [modelPreview, setModelPreview] = useState<ModelPreview>()
  const [dragging, setDragging] = useState(false)
  const [operation, setOperation] = useState<'preview' | 'import' | 'delete' | 'use'>()
  const [previewingVoice, setPreviewingVoice] = useState(false)
  const [copied, setCopied] = useState(false)
  const [showPrompt, setShowPrompt] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const upload = useRef<HTMLInputElement>(null)
  const portraitUpload = useRef<HTMLInputElement>(null)
  const images = useRef<ImageFiles>({})
  const voiceActive = useRef(false)
  const previewRequest = useRef<AbortController | null>(null)

  const selected = catalog?.personas.find(persona => persona.id === selectedId) ?? catalog?.personas[0]
  const activeModel = modelUpload?.kind === kind ? modelUpload : undefined
  const preview = activeModel ? modelPreview : undefined
  const pictureCount = Object.keys(imageFiles).length
  const displayName = draft.name.trim() || '我的教师'
  const prompt = catalog?.prompt_template
    .replace('{{name}}', () => displayName)
    .replace('{{appearance}}', () => draft.appearance.trim() || '日系轻量插画、低饱和配色；请保持统一的发型、服装与配饰。') ?? ''

  async function loadCatalog(signal?: AbortSignal) {
    setLoadError('')
    setLoading(true)
    try {
      const response = await request<Catalog>(workshop, { signal, cache: 'no-store' })
      if (!signal?.aborted) setCatalog(response)
    } catch (reason) {
      if (!signal?.aborted) setLoadError(errorText(reason))
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }

  useEffect(() => {
    const controller = new AbortController()
    void loadCatalog(controller.signal)
    return () => {
      controller.abort()
      previewRequest.current?.abort()
      for (const entry of Object.values(images.current)) URL.revokeObjectURL(entry.url)
      if (voiceActive.current) audioEngine.stop()
    }
  }, [])

  function edit(field: keyof Draft, value: string) {
    setDraft(current => ({ ...current, [field]: value }))
    setCopied(false)
  }

  function changeTab(next: typeof tab) {
    setTab(next)
    setConfirmDelete(false)
    setNotice('')
    setError('')
  }

  function setPictures(next: ImageFiles) {
    for (const key of expressionKeys) {
      const previous = images.current[key]
      if (previous && previous !== next[key]) URL.revokeObjectURL(previous.url)
    }
    images.current = next
    setImageFiles(next)
  }

  async function inspectModel(model: ModelUpload) {
    setKind(model.kind)
    setModelUpload(model)
    setModelPreview(undefined)
    setError('')
    setNotice('')
    const controller = new AbortController()
    previewRequest.current?.abort()
    previewRequest.current = controller
    setOperation('preview')
    const form = new FormData()
    appendModel(form, model)
    try {
      const preview = await request<ModelPreview>(workshop + '/preview', {
        method: 'POST', body: form, signal: controller.signal,
      })
      if (!controller.signal.aborted) setModelPreview(preview)
    } catch (reason) {
      if (!controller.signal.aborted) setError(errorText(reason))
    } finally {
      if (!controller.signal.aborted) setOperation(undefined)
    }
  }

  function acceptFiles(files: File[]) {
    if (!files.length) return
    if (files.length === 1 && isZip(files[0])) {
      void inspectModel({ kind: 'archive', file: files[0] })
      return
    }
    const inp = files.find(isInp)
    if (inp && (files.length === 1 || (files.length === 2 && files.some(isRaster)))) {
      void inspectModel({ kind: 'inp', file: inp, portrait: files.find(isRaster) })
      return
    }
    if (kind === 'inp' && activeModel && files.length === 1 && isRaster(files[0])) {
      void inspectModel({ ...activeModel, portrait: files[0] })
      return
    }
    if (files.some(file => !isRaster(file)) || files.length > expressionKeys.length) {
      setError('请放入 PNG / WebP 差分图、一份 .inp 模型（可带一张静态图）或一份角色 ZIP。')
      return
    }
    setKind('sprite')
    setError('')
    const next = { ...images.current }
    const unmatched: File[] = []
    const assigned = new Set<Expression>()
    for (const file of files) {
      const stem = file.name.replace(/\.[^.]+$/, '').toLowerCase().replace(/-/g, '_')
      const expression = expressionKeys.find(key => key === stem)
      if (expression && !assigned.has(expression)) {
        next[expression] = { file, url: URL.createObjectURL(file) }
        assigned.add(expression)
      } else {
        unmatched.push(file)
      }
    }
    const freeSlots = expressionKeys.filter(key => !next[key])
    if (unmatched.length > freeSlots.length) {
      setNotice('部分图片无法匹配；点击对应表情的格子替换，或先清空再拖入。')
    } else {
      setNotice(unmatched.length ? '未命名的图片按表情顺序填入，点击单格可调整。' : '')
    }
    for (const [index, file] of unmatched.slice(0, freeSlots.length).entries()) {
      next[freeSlots[index]] = { file, url: URL.createObjectURL(file) }
    }
    setPictures(next)
  }

  function setExpression(expression: Expression, file?: File) {
    if (!file) return
    if (!isRaster(file)) return setError('立绘只支持 PNG 和 WebP。')
    setError('')
    setNotice('')
    setPictures({ ...images.current, [expression]: { file, url: URL.createObjectURL(file) } })
  }

  async function copyPrompt() {
    setError('')
    try {
      await navigator.clipboard.writeText(prompt)
      setCopied(true)
    } catch {
      setShowPrompt(true)
      setNotice('请从展开的提示词中手动复制。')
    }
  }

  async function playVoice(voice: string, name: string) {
    setError('')
    setPreviewingVoice(true)
    voiceActive.current = true
    try {
      await audioEngine.playPreview(
        signal => testTts({ voice_id: voice, text: `你好，我是${name}。我们从一个小例子开始吧。` }, signal),
        0.8,
      )
    } catch (reason) {
      if (voiceActive.current) setError(errorText(reason))
    } finally {
      voiceActive.current = false
      setPreviewingVoice(false)
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (operation) return
    setOperation('import')
    setError('')
    setNotice('')
    const form = new FormData()
    const metadata = {
      name: draft.name.trim(),
      description: draft.description.trim(),
      style_prompt: draft.style.trim(),
      catchphrase: draft.catchphrase.trim(),
      forbidden_words: draft.forbidden.split(/[\n,，、]/).map(value => value.trim()).filter(Boolean),
      minimax_voice_id: draft.voice.trim(),
    }
    const overrides = Object.fromEntries(Object.entries(metadata).filter(([, value]) => value.length > 0))
    form.set('metadata', JSON.stringify(overrides))
    if (activeModel) {
      appendModel(form, activeModel)
    } else {
      for (const [key, item] of Object.entries(images.current)) form.set(key, item.file)
    }
    try {
      const { persona } = await request<{ persona: Character }>(workshop + '/import', { method: 'POST', body: form })
      setCatalog(current => current && ({ ...current, personas: [...current.personas, persona] }))
      setSelectedId(persona.id)
      setTab('catalog')
      setNotice(`「${persona.name}」已添加到角色库。`)
      setDraft(emptyDraft)
      setCopied(false)
      setModelUpload(undefined)
      setModelPreview(undefined)
      setPictures({})
      setKind('sprite')
      await onCatalogChanged()
      if (!catalog) await loadCatalog()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setOperation(undefined)
    }
  }

  async function remove(persona: Character) {
    setOperation('delete')
    setError('')
    setNotice('')
    try {
      await request(workshop + '/' + encodeURIComponent(persona.id), { method: 'DELETE' })
      setCatalog(current => current && ({ ...current, personas: current.personas.filter(item => item.id !== persona.id) }))
      setConfirmDelete(false)
      setNotice(`已删除「${persona.name}」。`)
      await onCatalogChanged()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setOperation(undefined)
    }
  }

  async function usePersona(personaId: string) {
    setOperation('use')
    setError('')
    try {
      await onUsePersona?.(personaId)
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setOperation(undefined)
    }
  }

  function close() {
    if (operation === 'import' || operation === 'delete' || operation === 'use') return
    onClose()
  }

  return <Modal label="角色工坊" onClose={close}>
    <section className="persona-workshop" aria-busy={Boolean(operation)}>
      <header className="persona-workshop__heading">
        <div>
          <h2>角色工坊</h2>
          <p>挑一位老师，或把你设计的角色带进课堂。</p>
        </div>
        <button type="button" className="persona-workshop__icon" aria-label="关闭角色工坊"
          disabled={operation === 'import' || operation === 'delete' || operation === 'use'} onClick={close}><X size={20} /></button>
      </header>
      <nav className="persona-workshop__tabs" aria-label="角色工坊页面">
        <button type="button" aria-pressed={tab === 'catalog'} disabled={Boolean(operation)} onClick={() => changeTab('catalog')}>角色库</button>
        <button type="button" aria-pressed={tab === 'create'} disabled={Boolean(operation)} onClick={() => changeTab('create')}><Plus size={16} /> 创建角色</button>
      </nav>
      {notice && <p className="persona-workshop__notice" role="status">{notice}</p>}
      {error && <p className="persona-workshop__error" role="alert">{error}</p>}
      {tab === 'catalog' ? <div className="persona-workshop__library">
        {loading && <p className="persona-workshop__state" role="status">正在读取角色库…</p>}
        {loadError && <div className="persona-workshop__state">
          <p className="persona-workshop__error" role="alert">{loadError}</p>
          <button type="button" onClick={() => void loadCatalog()}>重新加载</button>
        </div>}
        {catalog && <>
          <div className="persona-workshop__roster" aria-label="选择角色">
            {catalog.personas.map(persona => <button type="button" key={persona.id} aria-pressed={selected?.id === persona.id}
              disabled={Boolean(operation)} onClick={() => { setSelectedId(persona.id); setConfirmDelete(false); setError(''); setNotice('') }}>
              <img src={persona.portrait_url} alt="" />
              <span><strong>{persona.name}</strong><small>{persona.deletable ? '我的角色' : '内置角色'}</small></span>
              <ChevronRight size={16} />
            </button>)}
          </div>
          {selected && <article className="persona-workshop__profile" aria-label={selected.name}>
            <div className="persona-workshop__portrait"><img src={selected.portrait_url} alt={selected.name + '的立绘'} /></div>
            <div className="persona-workshop__profile-text">
              <span className="persona-workshop__badge">{rigLabels[selected.rig_type]}</span>
              <h3>{selected.name}</h3>
              {selected.description && <p>{selected.description}</p>}
              {selected.voice.style_prompt && <p className="persona-workshop__style">{selected.voice.style_prompt}</p>}
              {(selected.voice.catchphrase || selected.voice.forbidden_words.length > 0) && <dl className="persona-workshop__speech-style">
                {selected.voice.catchphrase && <div><dt>口头禅</dt><dd>{selected.voice.catchphrase}</dd></div>}
                {selected.voice.forbidden_words.length > 0 && <div><dt>禁用词</dt><dd>{selected.voice.forbidden_words.join('、')}</dd></div>}
              </dl>}
              <div className="persona-workshop__actions">
                {onUsePersona && <button type="button" className="persona-workshop__primary" disabled={Boolean(operation)}
                  onClick={() => void usePersona(selected.id)}>设为默认老师</button>}
                {selected.voice.minimax_voice_id && <button type="button" disabled={previewingVoice}
                  onClick={() => void playVoice(selected.voice.minimax_voice_id, selected.name)}><Volume2 size={16} /> 试听</button>}
                {selected.deletable && !confirmDelete && <button type="button" className="persona-workshop__danger" disabled={Boolean(operation)}
                  onClick={() => setConfirmDelete(true)}><Trash2 size={16} /> 删除</button>}
              </div>
              {confirmDelete && <div className="persona-workshop__confirmation">
                <p>从角色库移除「{selected.name}」及其立绘文件？</p>
                <button type="button" disabled={Boolean(operation)} onClick={() => setConfirmDelete(false)}>保留</button>
                <button type="button" className="persona-workshop__danger" disabled={Boolean(operation)}
                  onClick={() => void remove(selected)}>{operation === 'delete' ? '正在删除…' : '确认删除'}</button>
              </div>}
            </div>
          </article>}
        </>}
      </div> : <form className="persona-workshop__form" onSubmit={save}>
        <fieldset disabled={Boolean(operation)}>
          <legend>角色与声音</legend>
          <label>角色名称<input required={kind === 'sprite'} value={draft.name} maxLength={60}
            placeholder={preview?.name ?? '例如：夏老师'} onChange={event => edit('name', event.target.value)} /></label>
          <label>一句话简介<input value={draft.description} maxLength={300}
            placeholder={preview?.description || '例如：喜欢从一个小例子讲起'} onChange={event => edit('description', event.target.value)} /></label>
          <label>角色设定<textarea rows={3} value={draft.style} maxLength={2500}
            placeholder={preview?.voice.style_prompt || '设定老师的性格、称呼与说话方式'} onChange={event => edit('style', event.target.value)} /></label>
          <div className="persona-workshop__paired">
            <label>口头禅<input value={draft.catchphrase} maxLength={250} placeholder={preview?.voice.catchphrase}
              onChange={event => edit('catchphrase', event.target.value)} /></label>
            <label>禁用词<input value={draft.forbidden} placeholder={preview?.voice.forbidden_words.join('、') || '用逗号分隔'}
              onChange={event => edit('forbidden', event.target.value)} /></label>
          </div>
          <label htmlFor="persona-workshop-voice">MiniMax 音色 ID（选填）</label>
          <div className="persona-workshop__voice">
            <input id="persona-workshop-voice" value={draft.voice} maxLength={150} placeholder={preview?.voice.minimax_voice_id || '留空使用默认音色'}
              onChange={event => edit('voice', event.target.value)} />
            <button type="button" disabled={!(draft.voice.trim() || preview?.voice.minimax_voice_id) || previewingVoice}
              onClick={() => void playVoice(draft.voice.trim() || preview?.voice.minimax_voice_id || '', draft.name.trim() || preview?.name || displayName)}>
              <Volume2 size={16} />{previewingVoice ? '试听中…' : '试听'}
            </button>
          </div>
          {kind === 'archive' && preview && <p className="persona-workshop__hint">留空的设定沿用角色包。</p>}
        </fieldset>
        <fieldset disabled={Boolean(operation)}>
          <legend>立绘素材</legend>
          <div className="persona-workshop__rig" aria-label="立绘格式">
            <button type="button" aria-pressed={kind === 'sprite'} onClick={() => { setKind('sprite'); setError(''); setNotice('') }}>六张差分</button>
            <button type="button" aria-pressed={kind === 'inp'} onClick={() => { setKind('inp'); setError(''); setNotice('') }}>Inochi2D .inp</button>
            <button type="button" aria-pressed={kind === 'archive'} onClick={() => { setKind('archive'); setError(''); setNotice('') }}>角色 ZIP</button>
          </div>
          <input ref={upload} className="persona-workshop__sr" type="file" tabIndex={-1} aria-hidden="true"
            accept={kind === 'archive' ? '.zip,application/zip' : kind === 'inp' ? '.inp' : imageAccept} multiple={kind === 'sprite'}
            onChange={event => { acceptFiles(Array.from(event.currentTarget.files ?? [])); event.currentTarget.value = '' }} />
          <button className="persona-workshop__drop" type="button" data-dragging={dragging}
            onClick={() => upload.current?.click()}
            onDragOver={event => { event.preventDefault(); if (!operation) setDragging(true) }}
            onDragLeave={() => setDragging(false)}
            onDrop={event => {
              event.preventDefault()
              setDragging(false)
              if (!operation) acceptFiles(Array.from(event.dataTransfer.files))
            }}>
            {kind === 'archive' ? <FileArchive size={22} /> : <Upload size={22} />}
            <strong>{operation === 'preview' ? '正在检查素材…' : activeModel?.file.name ?? {
              archive: '拖入角色 ZIP，或选择文件', inp: '拖入 .inp 模型，或选择文件', sprite: '拖入六张立绘，或选择文件',
            }[kind]}</strong>
            <small>{activeModel ? `${fileSize(activeModel.file.size)} · 点击更换` : {
              archive: 'Inochi2D / Live2D · 含 character.json 和待机图',
              inp: 'Inochi Creator 0.8 导出（INP1）', sprite: 'PNG / WebP · 按文件名匹配表情',
            }[kind]}</small>
          </button>
          {kind === 'sprite' ? <>
            <div className="persona-workshop__expressions">
              {expressionKeys.map(key => <label key={key}>
                <input className="persona-workshop__sr" type="file" accept={imageAccept}
                  aria-label={`选择${expressions[key]}立绘（${key}）`}
                  onChange={event => { setExpression(key, event.currentTarget.files?.[0]); event.currentTarget.value = '' }} />
                <span>{imageFiles[key] ? <img src={imageFiles[key]?.url} alt="" /> : <ImagePlus size={19} />}</span>
                <small>{expressions[key]}</small>
              </label>)}
            </div>
            {pictureCount > 0 && <div className="persona-workshop__asset-status"><span>{pictureCount} / 6 张已选</span>
              <button type="button" onClick={() => { setPictures({}); setNotice('') }}>清空图片</button></div>}
            <div className="persona-workshop__prompt">
              <label>画风和外观（用于生图提示词）<textarea rows={2} value={draft.appearance} maxLength={1200}
                placeholder="例如：短发、灰蓝配色、透明框眼镜、低饱和日系插画" onChange={event => edit('appearance', event.target.value)} /></label>
              <div className="persona-workshop__actions">
                <button type="button" disabled={!prompt} onClick={() => void copyPrompt()}>
                  {copied ? <Check size={16} /> : <Copy size={16} />}
                  {copied ? '提示词已复制' : '复制 ChatGPT 六差分生图提示词'}
                </button>
                {prompt && <button type="button" aria-expanded={showPrompt} onClick={() => setShowPrompt(!showPrompt)}>
                  {showPrompt ? '收起' : '查看'}
                </button>}
              </div>
              {showPrompt && <textarea className="persona-workshop__prompt-preview" rows={9} readOnly value={prompt} aria-label="生图提示词" />}
            </div>
          </> : preview && <div className="persona-workshop__model-preview">
            {preview.portrait && <img src={preview.portrait} alt="" />}
            <span><strong>{preview.name}</strong><small>{rigLabels[preview.rig_type]} · {preview.portrait ? '静态预览' : '素材已通过检查'}</small></span>
          </div>}
          {kind === 'inp' && activeModel && <>
            <input ref={portraitUpload} className="persona-workshop__sr" type="file" accept={imageAccept} tabIndex={-1} aria-hidden="true"
              onChange={event => {
                const file = event.currentTarget.files?.[0]
                if (file) void inspectModel({ ...activeModel, portrait: file })
                event.currentTarget.value = ''
              }} />
            <div className="persona-workshop__actions">
              <button type="button" onClick={() => portraitUpload.current?.click()}><ImagePlus size={16} />
                {activeModel.portrait ? '更换静态图' : '选择静态图（选填）'}</button>
              {activeModel.portrait && <button type="button" onClick={() => void inspectModel({ ...activeModel, portrait: undefined })}>移除</button>}
            </div>
            <small>{activeModel.portrait?.name ?? '静态图用于角色库，动画不可用时也会显示。'}</small>
          </>}
        </fieldset>
        <footer className="persona-workshop__footer">
          <small>角色与立绘保存在本机。</small>
          <button type="submit" className="persona-workshop__primary" disabled={Boolean(operation) || (kind === 'sprite'
            ? pictureCount !== expressionKeys.length || !draft.name.trim() : !preview)}>
            {operation === 'import' ? '正在导入…' : '导入角色'}
          </button>
        </footer>
      </form>}
    </section>
  </Modal>
}
