import type {Material, StudyData} from './library.ts'
import type {ModelRequest, ModelReply, SearchHit} from './ports.ts'
import type {School} from './school.ts'

export type Connection = {
  protocol: 'openai' | 'anthropic'
  baseUrl: string
  model: string
  vision: string
  strong: string
  cheap: string
  searchUrl: string
}
export type Config = Connection & {
  ready: boolean
  hasKey: boolean
  hasSearchKey: boolean
  latencyMs?: number
}
export type Credentials = Connection & {
  apiKey?: string
  searchKey?: string
  deleteApiKey?: boolean
  deleteSearchKey?: boolean
}
export type Snapshot = {data: StudyData | null; materials: Material[]}
export type Backup = Snapshot & {count: number; bytes: number; version: number}
export type HapticStyle = 'light' | 'medium' | 'success' | 'warning'

type Operations = {
  'config.get': [null, Config]
  'config.clear': [null, Config]
  'config.test': [Credentials, Config]
  'model.complete': [ModelRequest, ModelReply]
  search: [{query: string}, {hits: SearchHit[]; warning?: string}]
  cancel: [null, true]
  'cancel.search': [null, true]
  'library.load': [null, Snapshot]
  'library.save': [{data: StudyData}, true]
  'material.import': [null, Material | null]
  'material.capture': [null, Material | null]
  'material.read': [{id: string; page: number}, {text: string}]
  'material.remove': [{id: string}, true]
  'backup.export': [null, true | null]
  'backup.inspect': [null, Backup | null]
  'backup.restore': [null, Snapshot]
  'backup.cancel': [null, true]
  theme: [{dark: boolean} | {legacyHint: true}, boolean]
  haptic: [{style: HapticStyle}, true]
  open: [{url: string}, true]
  speak: [{text: string}, true]
  quiet: [null, true]
}
export type Phone = <K extends keyof Operations>(
  op: K, args: Operations[K][0], delta?: (part: string) => void,
) => Promise<Operations[K][1]>

declare global {
  interface Window {
    LearnHarness?: {
      postMessage: (message: string) => void
      onmessage: ((event: MessageEvent<string>) => void) | null
    }
    onPhoneVisibility?: (paused: boolean, keyboard: boolean) => void
    phoneSystemDark?: boolean
    onPhoneSystemTheme?: () => void
    onPhoneBack?: () => boolean
  }
}

export async function triggerHaptic(app: School, style: HapticStyle = 'light') {
  if (app.state.paused || app.data.prefs.motion === 'static' || app.state.animationWarning?.mode === 'static'
      || globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
  try { await app.phone('haptic', {style}) } catch { /* Feedback must not interrupt a lesson. */ }
}

export function systemDark() {
  return window.phoneSystemDark ?? window.matchMedia('(prefers-color-scheme: dark)').matches
}

export async function connectPhone(): Promise<Phone> {
  if (!window.LearnHarness && location.origin === 'https://appassets.androidplatform.net') {
    window.LearnHarness = await new Promise<MessagePort>((resolve, reject) => {
      function connect(event: MessageEvent) {
        if (event.data !== 'LearnHarness:ready' || event.ports.length !== 1 || event.source) return
        clearTimeout(expiry)
        removeEventListener('message', connect)
        resolve(event.ports[0])
      }
      const expiry = setTimeout(() => reject(Error('未能连接本机课库。请更新 Android System WebView 后重试。')), 12000)
      addEventListener('message', connect)
    })
  }
  const channel = window.LearnHarness
  if (!channel) throw Error('未连接到 Android，请更新系统 WebView 或重新启动应用。')
  type Response = {id: string; error?: string; delta?: string; result?: unknown}
  const replies = new Map<string, (reply: Response) => void>()
  let sequence = 0
  channel.onmessage = event => {
    const reply: Response = JSON.parse(event.data)
    replies.get(reply.id)?.(reply)
  }
  return (op, input, delta) => new Promise((resolve, reject) => {
    const id = String(++sequence)
    replies.set(id, reply => {
      if (reply.delta !== undefined) { delta?.(reply.delta); return }
      replies.delete(id)
      if (reply.error) reject(Error(reply.error))
      else resolve(reply.result as never)
    })
    channel.postMessage(JSON.stringify({id, op, args: input ?? {}}))
  })
}

export function previewURL(id: string, page: number) {
  return '/media/' + encodeURIComponent(id) + '/' + page
}
