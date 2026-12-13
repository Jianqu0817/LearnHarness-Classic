import {chat, describeImage, review, type Message, type Profile, type ReviewCard} from './engine/index.ts'
import {Classroom} from './classroom.ts'
import {
  defaultPosition, fresh, keyFor, personaText, validate, type Course, type Draft, type Material,
  type Position, type Preferences, type Route, type StudyData, type Thread,
} from './library.ts'
import {triggerHaptic, type Backup, type Config, type Credentials, type Phone} from './phone.ts'

export interface View {
  data: StudyData
  materials: Material[]
  config?: Config
  routes: Route[]
  paused: boolean
  keyboard: boolean
  busy?: {label: string; cancellable: boolean; courseId?: string}
  error?: string
  notice?: string
  restore?: Backup
  animationWarning?: {mode:'saver' | 'static'; reason:string}
  fatal?: string
  booted: boolean
}
const home: Route = {name: 'learn'}
const screen = (name: Route['name']): Route => ({name})

export function explain(error: unknown) {
  return error instanceof Error ? error.message : '未能完成这次操作。'
}

// No DOM or React dependency: Android and tests drive the same commands.
export class School {
  readonly phone: Phone
  readonly classroom: Classroom
  state: View = {data: fresh(), materials: [], routes: [home], booted: false, keyboard: false, paused: false}
  private listeners = new Set<() => void>()
  private debounce?: ReturnType<typeof setTimeout>
  private pending = Promise.resolve()
  private stopped = false
  private dirty = false
  private timer?: ReturnType<typeof setTimeout>
  constructor(phone: Phone) {
    this.phone = phone
    this.classroom = new Classroom(this)
  }
  snapshot = () => this.state
  subscribe = (fn: () => void) => { this.listeners.add(fn); return () => { this.listeners.delete(fn) } }
  get route() { return this.state.routes[this.state.routes.length - 1] }
  get data() { return this.state.data }
  get connected() { return Boolean(this.state.config?.ready && !this.data.requiresTest) }
  get canEnter() {
    return this.connected || this.data.unlocked || this.data.courses.length > 0 || this.state.materials.length > 0
  }
  get current() { return this.data.courses.find(c => c.id === this.route.courseId) }

  update(change: Partial<View>) {
    this.state = {...this.state, ...change}
    for (const fn of this.listeners) fn()
  }
  notice(notice: string) {
    clearTimeout(this.timer)
    this.update({notice})
    this.timer = setTimeout(() => this.update({notice: undefined}), 3500)
  }
  fail(error: unknown) { this.update({error: explain(error)}) }

  async boot() {
    try {
      const library = await this.phone('library.load', null)
      const data = library.data ? validate(library) : fresh()
      // Loss of the device encryption key must never lock someone out of their library.
      const config = await this.phone('config.get', null).catch(error => { this.fail(error); return undefined })
      this.update({data, materials: library.materials, config})
      const routes = !this.canEnter ? [screen('model')] : data.resume.length ? data.resume : [home]
      this.update({routes, booted: true, fatal: undefined})
      if (config?.ready && !data.unlocked) this.change({unlocked: true})
      void this.phone('theme', {dark: data.prefs.dark})
    } catch (error) {
      this.update({fatal: explain(error)})
    }
  }
  change(patch: Partial<StudyData>) {
    this.update({data: {...this.data, ...patch}})
    this.dirty = true
    clearTimeout(this.debounce)
    this.debounce = setTimeout(() => this.checkpoint(), 220)
  }
  async flush() {
    clearTimeout(this.debounce)
    if (this.dirty) {
      this.dirty = false
      const data = this.data
      this.pending = this.pending.catch(() => {}).then(async () => {
        try { await this.phone('library.save', {data}) }
        catch (error) { this.dirty = true; throw error }
      })
    }
    await this.pending
  }
  checkpoint() { void this.flush().catch(error => this.fail(error)) }

  visibility(paused: boolean, keyboard: boolean) {
    this.update({paused, keyboard})
    if (paused) this.checkpoint()
  }
  navigate(routes: Route[]) {
    this.update({routes, error: undefined})
    if (this.canEnter) {
      const current = this.route.name
      const resume = ['classroom', 'side', 'summary', 'reader', 'timeline', 'sources', 'review'].includes(current) ? routes : []
      this.change({resume})
    }
    void this.phone('quiet', null)
  }
  push(route: Route) { this.navigate([...this.state.routes, route]) }
  tab(name: 'learn' | 'library' | 'settings') { this.navigate([screen(name)]) }
  back() {
    if (this.state.restore) { void this.restore(false); return true }
    if (this.state.error) { this.update({error: undefined}); return true }
    if (this.state.routes.length > 1) this.navigate(this.state.routes.slice(0, -1))
    else if (this.route.name !== 'learn' && this.canEnter) this.tab('learn')
    else { this.checkpoint(); return false }
    return true
  }
  progress(label: string) {
    const busy = this.state.busy
    if (busy) this.update({busy: {...busy, label}})
  }
  async run(label: string, work: () => Promise<void>, cancellable = false, courseId?: string) {
    if (this.state.busy || this.state.restore) return
    this.stopped = false
    this.update({busy: {label, cancellable, courseId}, error: undefined})
    try { await work() }
    catch (error) {
      if (/HTTP 40[13]\b/.test(explain(error)) && courseId) this.change({requiresTest: true})
      this.fail(error)
    } finally {
      this.update({busy: undefined})
      this.checkpoint()
    }
  }
  cancel() {
    this.stopped = true
    this.progress('正在停止…')
    void this.phone('cancel', null)
  }
  active() { if (this.stopped) throw Error('已取消，进度已保留。') }
  requireModel() {
    if (this.connected) return true
    if (this.route.name !== 'model') this.push(screen('model'))
    this.notice('请先测试模型，课堂和草稿会保留。')
    return false
  }
  connect(form: Credentials) {
    return this.run('正在测试文字和板书工具…', async () => {
      const config = await this.phone('config.test', form)
      this.update({config})
      this.change({unlocked: true, requiresTest: false})
      this.back()
      this.notice('教学测试通过 · ' + config.model)
      triggerHaptic(this, 'success')
    }, true)
  }
  clearConfig() {
    return this.run('清除本机模型配置…', async () => {
      const config = await this.phone('config.clear', null)
      this.update({config})
      this.change({requiresTest: true})
      this.notice('已清除本机配置。已有课堂仍可离线阅读。')
    })
  }

  course(id: string) {
    const found = this.data.courses.find(c => c.id === id)
    if (!found) throw Error('找不到这节课。')
    return found
  }
  amend(id: string, patch: Partial<Course>) {
    this.change({courses: this.data.courses.map(c => c.id === id ? {...c, ...patch, updated: Date.now()} : c)})
  }
  amendThread(id: string, key: string, patch: Partial<Thread>) {
    this.amend(id, {threads: this.course(id).threads.map(t => t.id === key ? {...t, ...patch} : t)})
  }
  openCourse(c: Course, step?: number) {
    if (step !== undefined) this.amend(c.id, {cursor: step})
    const name = c.ended && step === undefined ? 'summary' : 'classroom'
    this.push({name, courseId: c.id})
  }
  editDraft(patch: Partial<Draft>) { this.change({draft: {...this.data.draft, ...patch}}) }
  newDraft(draft: Draft) {
    this.change({draft})
    this.tab('learn')
  }
  settings(patch: Partial<Preferences>) {
    if (patch.motion) this.update({animationWarning: undefined})
    this.change({prefs: {...this.data.prefs, ...patch}})
    if (patch.dark !== undefined) void this.phone('theme', {dark: patch.dark})
  }
  profile(patch: Partial<Profile>) { this.change({profile: {...this.data.profile, ...patch}}) }
  rate(card: ReviewCard, passed: boolean) {
    this.profile({reviews: this.data.profile.reviews.map(r => r.lessonId === card.lessonId ? review(r, passed) : r)})
    this.change({reviewDraft: undefined})
    this.checkpoint()
  }
  removeCourse(id: string) {
    if (this.state.busy) return
    const keep = (entry: {lessonId: string}) => entry.lessonId !== id
    const {insights, knowledge, reviews} = this.data.profile
    this.change({
      courses: this.data.courses.filter(c => c.id !== id).map(c => c.parentId === id ? {...c, parentId: undefined} : c),
      reviewDraft: this.data.reviewDraft?.lessonId === id ? undefined : this.data.reviewDraft,
      profile: {insights: insights.filter(keep), knowledge: knowledge.filter(keep), reviews: reviews.filter(keep)},
      draft: this.data.draft.parentId === id ? {...this.data.draft, parentId: undefined} : this.data.draft,
    })
    this.tab('library')
    this.checkpoint()
  }

  file(id: string) {
    const file = this.state.materials.find(m => m.id === id)
    if (!file) throw Error('找不到这份材料。')
    return file
  }
  position(file: Material) { return this.data.positions[file.id] ?? defaultPosition(file) }
  move(file: Material, patch: Partial<Position>) {
    this.change({positions: {...this.data.positions, [file.id]: {...this.position(file), ...patch}}})
  }
  note(id: string, page: number, value: string) {
    this.change({notes: {...this.data.notes, [keyFor(id, page)]: value}})
  }
  discardImageDraft(key: string) {
    const drafts = {...this.data.imageDrafts}
    delete drafts[key]
    this.change({imageDrafts: drafts})
  }
  openFile(file: Material, courseId?: string, page?: number, quote?: string) {
    const range = courseId && this.course(courseId).attachments.find(item => item.id === file.id)
    const last = this.position(file).page
    if (range && !page && (last < range.from || last > range.to)) page = range.from
    if (page) this.move(file, {page, offset: 0, imageTop: 0, imageLeft: 0, view: file.kind === 'image' ? 'image' : 'text'})
    this.push({name: 'reader', materialId: file.id, courseId, quote})
  }
  attach(file: Material) {
    if (!this.data.draft.attachments.some(a => a.id === file.id)) {
      this.editDraft({attachments: [...this.data.draft.attachments, {id: file.id, from: 1, to: file.pages}]})
    }
  }
  importFile(camera: boolean, attach = true) {
    return this.run(camera ? '等待相机…' : '导入到本机课库…', async () => {
      const file = await this.phone(camera ? 'material.capture' : 'material.import', null)
      if (!file) return
      this.update({materials: [...this.state.materials, file]})
      if (attach) this.attach(file)
      if (file.kind === 'image') this.openFile(file)
      else this.notice('已导入 ' + file.pages + ' 页')
    })
  }
  removeFile(id: string) {
    return this.run('移除材料…', async () => {
      if (this.data.courses.some(c => c.attachments.some(a => a.id === id))) {
        throw Error('仍有课程引用这份材料，请先移除相关课程。')
      }
      const positions = {...this.data.positions}
      delete positions[id]
      const notes = Object.fromEntries(Object.entries(this.data.notes).filter(([key]) => !key.startsWith(id + ':')))
      const imageDrafts = Object.fromEntries(Object.entries(this.data.imageDrafts ?? {}).filter(([key]) => !key.startsWith(id + ':')))
      this.change({positions, notes, imageDrafts, draft: {...this.data.draft, attachments: this.data.draft.attachments.filter(a => a.id !== id)}})
      await this.flush()
      await this.phone('material.remove', {id})
      this.classroom.clearPages()
      this.update({materials: this.state.materials.filter(m => m.id !== id)})
    })
  }
  recognize(file: Material, page: number) {
    if (!this.requireModel()) return
    return this.run('正在用视觉模型读图…', async () => {
      const key = keyFor(file.id, page)
      let part = ''
      let last = 0
      const saveDraft = () => {
        this.change({imageDrafts: {...this.data.imageDrafts, [key]:part}})
        this.checkpoint()
        last = Date.now()
      }
      saveDraft()
      await this.flush()
      this.active()
      const value = await describeImage(key, {
        contextTokens: this.data.prefs.contextTokens,
        complete: payload => this.phone('model.complete', payload, chunk => {
          part += chunk
          if (Date.now() - last > 600) saveDraft()
        }),
        search: async () => [],
      }).catch(error => {
        saveDraft()
        throw Error(explain(error) + ' 可在下方补写题目，或在「我的」配置视觉模型。')
      })
      this.discardImageDraft(key)
      this.note(file.id, page, value)
      this.notice('识图完成，请核对文字和公式。')
    }, true)
  }
  tryPersona(persona: Preferences['persona'], messages: Message[], accept: (value: string) => void) {
    if (!this.requireModel()) return
    return this.run('小Z 正在回复…', async () => {
      const answer = await chat(messages, {
        persona: personaText(persona), search: false,
        ports: {contextTokens: this.data.prefs.contextTokens, complete: args => this.phone('model.complete', args), search: async () => []},
      })
      accept(answer)
    }, true)
  }

  export() {
    return this.run('选择明文备份的保存位置…', async () => {
      this.change({})
      await this.flush()
      if (await this.phone('backup.export', null)) {
        this.notice('备份已保存，不含模型和搜索配置。')
        triggerHaptic(this, 'success')
      }
    })
  }
  inspect() {
    return this.run('检查备份文件…', async () => {
      await this.flush()
      const backup = await this.phone('backup.inspect', null)
      if (!backup) return
      try {
        validate(backup)
        this.update({restore: backup})
      } catch (error) {
        await this.phone('backup.cancel', null)
        throw error
      }
    })
  }
  restore(confirm: boolean) {
    if (!this.state.restore) return
    this.update({restore: undefined})
    return this.run('处理备份…', async () => {
      if (!confirm) { await this.phone('backup.cancel', null); return }
      const snapshot = await this.phone('backup.restore', null)
      const data = validate(snapshot)
      this.classroom.clearPages()
      this.update({materials: snapshot.materials, routes: [home]})
      this.change({...data, unlocked: true, requiresTest: true, resume: []})
      await this.flush()
      await this.phone('theme', {dark: data.prefs.dark})
      this.notice('恢复成功。可以离线阅读，调用模型前请先测试。')
      triggerHaptic(this, 'success')
    })
  }
}
