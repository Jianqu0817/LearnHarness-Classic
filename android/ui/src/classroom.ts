import {applyReport, assess, chat, plan, teach, type Context, type Message, type Page} from './engine/index.ts'
import {keyFor, personaText, starter, type Course, type Draft, type Job, type Thread} from './library.ts'
import type {ModelRequest, SearchHit} from './ports.ts'
import type {School} from './school.ts'

const labels: Record<Job['kind'], string> = {
  prepare: '备课', next: '生成讲解', hint: '准备提示', answer: '核对作答', chat: '回答追问', assess: '独立评课',
}
export function jobLabel(job: Job) { return labels[job.kind] }

function partialText(request: ModelRequest, buffer: string) {
  // A partial tool call is display-only. Never commit a page or judgment from streaming JSON.
  if (!request.tool) return buffer.replace(/<(think|internal)>[\s\S]*?(?:<\/\1>|$)/gi, '').trim()
  const pieces: string[] = []
  const fields = /"(title|objective|say|text|question|summary|friction|reason|nextTopic)"\s*:\s*"((?:\\.|[^"\\])*)/g
  for (const match of buffer.matchAll(fields)) {
    try { pieces.push(JSON.parse('"' + match[2] + '"')) } catch { /* unfinished escape */ }
  }
  // Display-only preview cap in characters; not the model's history budget.
  return pieces.join('\n').slice(-6000)
}

export class Classroom {
  private app: School
  private cache = new Map<string, string>()
  constructor(app: School) { this.app = app }
  clearPages() { this.cache.clear() }

  // Only on-device text is indexed. references() sends short matching passages, not whole PDFs.
  async pageText(id: string, page: number) {
    const key = keyFor(id, page)
    if (this.cache.has(key)) return this.cache.get(key)!
    const result = await this.app.phone('material.read', {id, page})
    if (this.cache.size >= 250) this.cache.delete(this.cache.keys().next().value!)
    this.cache.set(key, result.text)
    return result.text
  }
  private async pages(c: Course, origin?: Thread['origin']) {
    const pages: Page[] = []
    for (const {id, from, to} of c.attachments) {
      if (origin && origin.id !== id) continue
      const file = this.app.file(id)
      let readable = false
      for (let page = from; page <= to; page++) {
        if (origin && page !== origin.page) continue
        this.app.active()
        const key = keyFor(id, page)
        if (!this.cache.has(key) && to > from) this.app.progress('本机读取材料 · 第 ' + page + ' / ' + to + ' 页')
        const note = this.app.data.notes[key]?.trim()
        const text = note || (file.kind === 'image' ? '' : await this.pageText(id, page))
        if (!text.trim()) continue
        readable = true
        pages.push({id, title: file.title + (note ? '（补录文字）' : ''), page, text})
      }
      if (!readable) throw Error('《' + file.title + '》所选范围没有可读文字。请在材料页读图或手动补写，再继续。')
    }
    if (origin && !pages.length) throw Error('摘录超出了本课允许的页码。')
    return pages
  }

  openSide(c: Course, selection?: string, origin?: Thread['origin']) {
    if (!c.lesson?.steps[c.cursor]) return
    let thread = c.threads.find(t => t.step === c.cursor && t.selection === selection &&
      t.origin?.id === origin?.id && t.origin?.page === origin?.page)
    if (!thread) {
      thread = {id: crypto.randomUUID(), step: c.cursor, draft: '', messages: [], selection, origin}
      this.app.amend(c.id, {threads: [...c.threads, thread]})
    }
    this.app.push({name: 'side', courseId: c.id, threadId: thread.id})
  }
  followup(c: Course, topic: string, origin?: Thread['origin']): Draft {
    const draft = starter()
    draft.parentId = c.id
    draft.input = {topic, temporary: c.input.temporary, minutes: c.input.minutes, scenario: c.input.scenario}
    draft.online = c.online
    draft.attachments = origin ? [{id: origin.id, from: origin.page, to: origin.page}] : c.attachments
    return draft
  }
  setOnline(c: Course, online: boolean) {
    this.app.amend(c.id, {online})
    if (!online) void this.app.phone('cancel.search', null)
  }
  private async lookup(id: string, query: string, select = false) {
    this.app.active()
    if (!this.app.course(id).online) return []
    const {hits, warning} = await this.app.phone('search', {query}).catch(error => {
      this.app.amend(id, {searchInfo:'本次检索未完成，以下为历史来源。', searchResult:{query,urls:[]}})
      throw error
    })
    this.app.active()
    const current = this.app.course(id)
    if (!current.online) return []
    const links = new Set(hits.map(h => h.url))
    const sources = hits.concat(current.sources.filter(s => !links.has(s.url)))
    const info = hits.length ? '找到 ' + hits.length + ' 条公开资料' : '没有找到可引用的结果'
    this.app.amend(id, {sources, searchInfo: info + (warning ? ' · ' + warning : ''),
      searchResult:{query,urls:[...links]},
      selectedUrls: select || current.job?.kind === 'prepare' ? hits.slice(0, 4).map(h => h.url) : current.selectedUrls})
    return hits
  }
  search(c: Course, query: string) {
    if (!c.online || !query.trim()) return
    return this.app.run('检索网页和论文…', async () => { await this.lookup(c.id, query.trim(), true) }, true, c.id)
  }
  selectHit(c: Course, hit: SearchHit) {
    const selected = c.selectedUrls
    if (!selected.includes(hit.url) && selected.length >= 4) {
      this.app.notice('最多用四条来源，请先取消一条。')
      return
    }
    const selectedUrls = selected.includes(hit.url) ? selected.filter(u => u !== hit.url) : [...selected, hit.url]
    this.app.amend(c.id, {selectedUrls, lesson: c.lesson && {
      ...c.lesson, sources: c.sources.filter(source => selectedUrls.includes(source.url)),
    }})
  }

  start() {
    const app = this.app
    if (app.state.busy || !app.requireModel()) return
    const draft = app.data.draft
    const input = {...draft.input}
    for (const {id, from, to} of draft.attachments) {
      const file = app.file(id)
      if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || to < from || to > file.pages) {
        return app.fail(Error('请检查材料的起止页码。'))
      }
      if (file.kind === 'image' && !app.data.notes[keyFor(id, 1)]?.trim()) {
        app.openFile(file)
        return app.notice('开课前请先读图或手动补写题目。')
      }
      if (file.kind === 'pdf') input.scenario ??= 'paper'
      if (file.kind === 'image') input.scenario ??= 'exam'
    }
    if (!input.topic.trim()) {
      if (!draft.attachments.length) return app.fail(Error('先写下想学的内容，或添加一份材料。'))
      input.topic = input.scenario === 'exam' ? '请带我读懂题意，学会独立解同类题。' : '请带我学懂所选材料最重要的一个难点。'
    }
    const course: Course = {
      ...draft, input, id: crypto.randomUUID(), updated: Date.now(), cursor: 0, answer: '', ended: false,
      threads: [], sources: [], selectedUrls: [],
    }
    app.change({courses: [course, ...app.data.courses], draft: starter()})
    app.push({name: 'classroom', courseId: course.id})
    return this.perform(course.id, {kind: 'prepare'})
  }

  turn(c: Course, cursor: number) {
    if (!c.lesson?.steps[cursor]) return
    this.app.amend(c.id, {cursor})
    void this.app.phone('quiet', null)
    this.app.checkpoint()
  }
  markMathHelp(id: string) {
    const {ended, lesson} = this.app.course(id)
    if (ended || lesson?.phase !== 'answer') return
    const last = lesson.steps.length - 1
    if (lesson.steps[last].mathHelp) return
    const steps = lesson.steps.slice()
    steps[last] = {...steps[last], mathHelp: true}
    this.app.amend(id, {lesson: {...lesson, steps}})
    this.app.checkpoint()
  }
  async skip(c: Course) {
    if (!c.lesson || this.app.state.busy || c.lesson.phase !== 'answer') return
    const lesson = await teach(c.lesson, {type: 'skip'}, this.context(c))
    this.app.amend(c.id, {lesson, job: undefined, answer: ''})
    this.app.checkpoint()
  }
  finish(c: Course, mode: 'auto' | 'manual', remember: boolean) {
    const app = this.app
    if (app.state.busy || !c.lesson?.steps.length) return
    if (remember) app.settings({grading: mode})
    app.amend(c.id, {ended: true, job: undefined})
    app.navigate([{name: 'learn'}, {name: 'summary', courseId: c.id}])
    app.checkpoint()
    if (mode === 'auto' && app.connected) return this.perform(c.id, {kind: 'assess'})
  }

  private context(c: Course): Context {
    const app = this.app
    const id = c.id
    const selected = c.sources.filter(s => c.selectedUrls.includes(s.url))
    return {
      profile: c.input.temporary ? undefined : app.data.profile,
      sideMessages: c.threads.flatMap(t => t.messages),
      persona: personaText(app.data.prefs.persona), search: c.online, hits: selected.length ? selected : undefined,
      ports: {
        contextTokens: app.data.prefs.contextTokens,
        onCompact: () => app.notice('已按窗口精简本次请求，课堂原记录不变。'),
        complete: async request => {
          app.active()
          let buffer = ''
          let last = 0
          let lastValue = ''
          const record = () => {
            const job = app.course(id).job
            const partial = partialText(request, buffer)
            if (!job || !partial || partial === lastValue) return
            lastValue = partial
            app.amend(id, {job: {...job, partial}})
            app.checkpoint()
          }
          try {
            return await app.phone('model.complete', request, part => {
              if (buffer.length < (request.maxTokens ?? 4096) * 10) buffer += part
              if (Date.now() - last >= 600) { last = Date.now(); record() }
            })
          } finally { if (buffer) record() }
        },
        search: async query => {
          try { return await this.lookup(id, query) }
          catch (error) {
            if (!app.course(id).online) return []
            throw error
          }
        },
      },
      onStatus: label => {
        app.progress(label)
        if (/检索失败|未发送|没有检索到/.test(label)) app.amend(id, {searchInfo: label})
      },
    }
  }

  perform(id: string, job: Job) {
    const app = this.app
    if (app.state.busy || !app.requireModel()) return
    if (job.kind === 'answer' && !job.text?.trim()) return
    return app.run(jobLabel(job) + '…', async () => {
      try {
        await this.process(id, {...job, error: undefined, partial: undefined})
      } catch (error) {
        const interrupted = app.course(id).job
        if (interrupted) app.amend(id, {job: {...interrupted, error: error instanceof Error ? error.message : '请求中断'}})
        throw error
      }
    }, true, id)
  }

  private async process(id: string, job: Job): Promise<void> {
    const app = this.app
    // A journal entry must reach disk before every billable request. Boot never replays it.
    app.amend(id, {job})
    await app.flush()
    app.active()
    const course = app.course(id)
    const lesson = course.lesson
    const ctx = this.context(course)
    if (job.kind === 'assess') {
      if (!lesson) throw Error('请先完成课堂。')
      const rated = await assess(lesson, {ports: ctx.ports})
      const profile = applyReport(app.data.profile, rated)
      app.amend(id, {lesson: rated, ended: true, job: undefined})
      app.change({profile})
      return
    }
    const thread = course.threads.find(t => t.id === job.threadId)
    ctx.pages = await this.pages(course, thread?.origin)
    ctx.selectedPage = thread?.origin
    app.active()
    app.progress(jobLabel(job) + '…')
    if (job.kind === 'prepare') {
      if (lesson) throw Error('本课已有课纲。')
      if (!course.input.temporary) {
        ctx.parentId = course.parentId
        ctx.history = app.data.courses.flatMap(c => c.lesson?.report && !c.input.temporary ? [c.lesson] : [])
      }
      const planned = await plan(course.input, ctx)
      app.amend(id, {lesson: {...planned, id}, job: undefined})
      // If interrupted after planning, retry only the first teaching batch.
      await this.process(id, {kind: 'next'})
      return
    }
    if (!lesson) throw Error('请先完成备课。')
    if (job.kind === 'chat') {
      if (!thread || !job.text?.trim()) throw Error('找不到追问的内容。')
      const messages: Message[] = [...thread.messages, {role: 'user', text: job.text}]
      const reply = await chat(messages, ctx, lesson, thread.step, thread.selection)
      app.amendThread(id, thread.id, {messages: [...messages, {role: 'assistant', text: reply}], draft: ''})
      app.amend(id, {job: undefined})
      return
    }
    if (course.ended) throw Error('本课已经结束。')
    const action = job.kind === 'answer' ? {type: job.kind, text: job.text ?? ''} : {type: job.kind}
    const next = await teach(lesson, action, ctx)
    app.amend(id, {
      lesson: next, cursor: lesson.steps.length, job: undefined, answer: job.kind === 'answer' ? '' : course.answer,
    })
  }
}
