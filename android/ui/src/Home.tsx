import {useLayoutEffect, useRef, useState} from 'react'
import {AnimatePresence, m} from 'motion/react'
import {
  ArrowRight, BookOpen, CalendarCheck, Camera, Check, ChevronRight, CirclePlay, ClipboardCheck,
  Compass, CornerUpLeft, FileSearch, FileText, Globe2, GlobeLock, Info, LibraryBig, Minus, Paperclip,
  Plus, Search, SlidersHorizontal, Trash2, Wrench, X,
} from 'lucide-react'
import {Bar, Brand, Button, Confirm, MiniZ, Modal, Row, Segmented, Toggle, date, size, useSchool} from './components.tsx'
import {dueCards, title, type Allowance, type Course, type Material} from './library.ts'
import {previewURL} from './phone.ts'
import {SPRING_SNAPPY} from './ui/Motion.tsx'
import './styles/home.css'

function FileMark({file}: {file: Material}) {
  if (file.kind === 'image') return <img className="home-file-mark" src={previewURL(file.id, 1)}
    alt="照片预览" loading="lazy" decoding="async"/>
  return <span className="home-file-mark" data-kind={file.kind}>
    <FileText size={20}/>{file.kind === 'pdf' ? 'PDF' : '文本'}
  </span>
}

export function DraftFile({range}: {range: Allowance}) {
  const app = useSchool()
  const file = app.file(range.id)
  const {attachments} = app.data.draft
  const [values, setValues] = useState({from: String(range.from), to: String(range.to)})
  function update(field: 'from' | 'to', raw: string) {
    setValues(prev => ({...prev, [field]: raw}))
    const value = Number(raw)
    if (!Number.isInteger(value) || value < 1 || value > file.pages) return
    app.editDraft({attachments: attachments.map(a => a.id === range.id ? {...a, [field]: value} : a)})
  }
  function stepper(field: 'from' | 'to', label: string) {
    const page = range[field]
    return <span className="learn-stepper">
      <Button className="icon" aria-label={label + '减一'} disabled={page <= 1} haptic="light"
        onClick={() => update(field, String(page - 1))}><Minus size={14}/></Button>
      <input type="number" aria-label={label} inputMode="numeric" required min={1} max={file.pages}
        value={values[field]} onChange={e => update(field, e.target.value)}/>
      <Button className="icon" aria-label={label + '加一'} disabled={page >= file.pages} haptic="light"
        onClick={() => update(field, String(page + 1))}><Plus size={14}/></Button>
    </span>
  }
  return <div className="learn-file">
    <div className="line">
      <Button className="bare grow" onClick={() => app.openFile(file)}>
        <FileMark file={file}/>
        <span className="grow"><b className="ellipsis">{file.title}</b>
          <small>{file.kind === 'image' ? '查看题目和补录文字' : '共 ' + file.pages + ' 页 · 查看原文'}</small></span>
      </Button>
      <Button className="icon subtle" aria-label="移出本课" onClick={() =>
        app.editDraft({attachments: attachments.filter(a => a.id !== range.id)})}><X size={18}/></Button>
    </div>
    {file.pages > 1 && <div className="learn-range">允许读取第 {stepper('from', '起始页')} 至 {stepper('to', '结束页')} 页</div>}
  </div>
}

function Progress({course, compact = false}: {course: Course; compact?: boolean}) {
  const {job, lesson, ended, cursor} = course
  if (job) return <span className="pill warning">未完成 · 等待继续</span>
  if (!lesson) return <span className="pill neutral">等待备课</span>
  if (ended) return lesson.report ? <span className="pill success">已评课</span>
    : <span className="pill neutral">已下课 · 未评课</span>
  const stage = lesson.stages[lesson.steps[cursor]?.stage ?? lesson.stage]
  const label = {example: '示范', practice: '练习', transfer: '迁移'}[stage.kind]
  return <span className="pill">{compact ? label : '进行中 · ' + stage.title} · 第 {cursor + 1} 步</span>
}

function Shortcuts({last, count}: {last?: Course; count: number}) {
  const app = useSchool()
  if (!last && !count) return null
  return <div className="learn-shortcuts">
    {last && <Button className="glass learn-resume" onClick={() => app.openCourse(last)}>
      <span className="grow">
        <span className="learn-progress">继续上课<Progress course={last} compact/></span>
        <b className="ellipsis">{title(last)}</b>
      </span>
      <CirclePlay size={25}/>
    </Button>}
    {count > 0 && <Button className="glass learn-due" onClick={() => app.push({name: 'review'})}>
      <span><CalendarCheck size={16}/>今日复习</span><b>{count} 张到期</b><ChevronRight size={17}/>
    </Button>}
  </div>
}

const durations = [15, 20, 25, 30].map(value => ({value, label: value + ' 分'}))
const scenarios = [
  ['general', '通识探索', Compass], ['exam', '学科考试', ClipboardCheck],
  ['paper', '论文深读', FileSearch], ['skill', '技能实操', Wrench],
] as const

function LessonOptions({close}: {close: () => void}) {
  const app = useSchool()
  const {input} = app.data.draft
  function edit(patch: Partial<typeof input>) {
    app.editDraft({input: {...input, ...patch}})
  }
  return <Modal title="开课选项" close={close}>
    <div className="stack tight">
      <h4>计划时长</h4>
      <Segmented id="learn-duration" label="计划时长" value={input.minutes ?? 20}
        options={durations} onChange={minutes => edit({minutes})}/>
    </div>
    <div role="group" aria-label="学习场景">
      <div className="line">
        <h4 className="grow">学习场景</h4>
        <Button className="small learn-auto" aria-pressed={!input.scenario} haptic="light"
          onClick={() => edit({scenario: undefined})}>{!input.scenario && <Check size={15}/>}按材料判断</Button>
      </div>
      <div className="learn-scenarios">
        {scenarios.map(([value, label, Icon]) =>
          <Button key={value} aria-pressed={input.scenario === value} haptic="light" onClick={() => edit({scenario: value})}>
            <Icon size={19}/>{label}
          </Button>)}
      </div>
    </div>
    <label>我的基础
      <input value={input.background ?? ''} placeholder="可选，例如只学过高中数学"
        onChange={e => edit({background: e.target.value})}/>
    </label>
    <label>这节课的目标
      <input value={input.goal ?? ''} placeholder="可选，例如能独立做一道同类题"
        onChange={e => edit({goal: e.target.value})}/>
    </label>
    <Row name="临时课" desc="保留本机课程，不读写长期画像和复习计划。">
      <Toggle label="临时课" value={!!input.temporary} onChange={temporary => edit({temporary})}/>
    </Row>
  </Modal>
}

function Connection() {
  const app = useSchool()
  const {config} = app.state
  const {online, attachments} = app.data.draft
  const [details, setDetails] = useState(false)
  const [toggled, setToggled] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (details) panel.current?.scrollIntoView({block: 'nearest'})
  }, [details])
  return <div className="learn-connection" ref={panel}>
    <div className="line">
      <Button className="small learn-online" role="switch" aria-label="允许本课联网查资料" aria-checked={online}
        haptic="light" onClick={() => {app.editDraft({online: !online}); setToggled(true)}}>
        {online ? <Globe2 size={17}/> : <GlobeLock size={17}/>}联网查资料<span>{online ? '开' : '关'}</span>
      </Button>
      <Button className="small learn-details" aria-expanded={details} haptic="light"
        onClick={() => setDetails(!details)}>连接详情<Info size={16}/></Button>
    </div>
    {details ? <m.div className="glass learn-disclosure selectable" initial={{opacity: 0, y: -4}}
      animate={{opacity: 1, y: 0}} transition={SPRING_SNAPPY}>
      {app.connected && config ? <>
        <dl>
          <dt>发往</dt><dd>{config.baseUrl}</dd>
          <dt>备课</dt><dd>{config.strong || config.model}</dd>
          <dt>讲解</dt><dd>{config.model}</dd>
        </dl>
        <p>模型服务可能计费。{attachments.length > 0 && '材料仅选取授权页内的相关文字。'}</p>
      </> : <p>尚未连接模型，开课前需先测试并启用。</p>}
      <p>{online ? '检索词可能包含题目内容，会发给第三方搜索服务。私密材料建议关闭联网。'
        : '不向搜索服务发送内容。模型仍会收到课堂所需的文字。'}</p>
    </m.div> : (toggled || attachments.length > 0) && <small role="status">
      {online ? '检索词可能包含题目内容，私密材料请关闭联网。' : '已关闭检索，模型仍会收到课堂所需的文字。'}
    </small>}
  </div>
}

export function Learn() {
  const app = useSchool()
  const {draft, courses} = app.data
  const {input, attachments} = draft
  const editable = useRef<HTMLTextAreaElement>(null)
  const compose = useRef<HTMLDivElement>(null)
  const last = courses.filter(c => !c.ended || c.job).sort((a,b) => b.updated - a.updated)[0]
  const recent = courses.find(c => c.ended && c.lesson)
  const [options, setOptions] = useState(false)
  const busy = !!app.state.busy

  function start() {
    if (!app.connected) { app.push({name: 'model'}); return }
    if (!input.topic.trim() && !attachments.length) { editable.current?.focus(); return }
    for (const field of compose.current!.querySelectorAll<HTMLInputElement>('input[type="number"]')) {
      if (!field.validity.valid) {
        field.focus()
        app.notice('请填入文件范围内的完整页码。')
        return
      }
    }
    void app.classroom.start()
  }
  return <section className="screen">
    <main className="scroll pad learn-page">
      <header className="line">
        <Brand/>
        <Button className="glass small learn-model" onClick={() => app.push({name: 'model'})}>
          <i className={app.connected ? 'status-dot connected' : 'status-dot'}/>
          <span className="ellipsis">{app.connected ? app.state.config?.model : '配置模型'}</span>
          <ChevronRight size={15}/>
        </Button>
      </header>
      <Shortcuts last={last} count={dueCards(app.data).length}/>
      <div className="learn-stage">
        <div>
          {draft.parentId && <span className="pill"><CornerUpLeft size={14}/>接着上节课</span>}
          <h1>今天想<br/>弄懂什么？</h1>
        </div>
        <div className="learn-z"><MiniZ mood="curious"/></div>
      </div>
      <div className="paper learn-compose" ref={compose}>
        <textarea ref={editable} rows={3} aria-label="今天想弄懂什么" value={input.topic}
          placeholder="例如，剩余价值率和利润率的分母为什么不同？"
          onChange={e => app.editDraft({input: {...input, topic: e.target.value}})}/>
        {attachments.map(a => <DraftFile key={a.id} range={a}/>)}
        <div className="learn-tools">
          <Button className="small" disabled={busy} onClick={() => app.importFile(true)}><Camera size={17}/>拍题</Button>
          <Button className="small" disabled={busy} onClick={() => app.importFile(false)}><Paperclip size={17}/>材料</Button>
          <Button className="small" haptic="light" aria-haspopup="dialog" aria-expanded={options} onClick={() => setOptions(true)}>
            <SlidersHorizontal size={16}/>{input.minutes ?? 20} 分钟 · 选项
          </Button>
        </div>
      </div>
      <Connection/>
      <Button className="primary wide" haptic="medium" disabled={busy} onClick={start}>
        {app.connected ? (input.temporary ? '开始临时课' : '开始上课') : '连接模型后开课'}<ArrowRight size={19}/>
      </Button>
      {recent && !last && <Row name="回顾上节课" desc={title(recent)} icon={<BookOpen/>} onClick={() => app.openCourse(recent)}/>}
    </main>
    {options && <LessonOptions close={() => setOptions(false)}/>}
  </section>
}

export function Library() {
  const app = useSchool()
  const [section, select] = useState<'courses' | 'files'>('courses')
  const [query, filter] = useState('')
  const [remove, ask] = useState<Course | Material>()
  const search = useRef<HTMLInputElement>(null)
  const files = section === 'files'
  const matching = (value: string) => value.toLowerCase().includes(query.trim().toLowerCase())
  const courses = app.data.courses.filter(c => matching(title(c) + c.input.topic)).sort((a,b) => b.updated - a.updated)
  const materials = app.state.materials.filter(m => matching(m.title))
  const busy = !!app.state.busy
  const placeholder = files ? '搜索文件名' : '搜索课名或问题'
  return <section className="screen">
    <Bar title="课库" back={false}>
      <AnimatePresence>
        {files && <Button className="small glass library-import" disabled={busy} onClick={() => app.importFile(false, false)}
          initial={{opacity: 0, y: 4}} animate={{opacity: 1, y: 0}} exit={{opacity: 0, y: 4}}>
          <Paperclip size={16}/>导入
        </Button>}
      </AnimatePresence>
    </Bar>
    <main className="scroll pad stack library-page">
      <Segmented id="library-seg" label="课库分类" value={section} onChange={select} options={[
        {value: 'courses', label: '课程 · ' + app.data.courses.length},
        {value: 'files', label: '材料 · ' + app.state.materials.length},
      ]}/>
      <div className="input-icon left library-search">
        <Search size={18}/>
        <input ref={search} type="search" value={query} onChange={e => filter(e.target.value)}
          aria-label={placeholder} placeholder={placeholder}/>
        {query && <Button className="icon" aria-label="清空搜索" onClick={() => {
          filter('')
          search.current?.focus()
        }}><X size={17}/></Button>}
      </div>
      {!files && courses.map(c => {
        const parent = app.data.courses.find(p => p.id === c.parentId)
        return <article className="card compact library-entry" key={c.id}>
          <div className="line">
            <Button className="bare grow library-course" onClick={() => app.openCourse(c)}>
              <span className="line"><small>{date(c.updated)}</small>{c.input.temporary && <span className="pill neutral">临时课</span>}</span>
              <b>{title(c)}</b>
              <Progress course={c}/>
            </Button>
            <Button className="icon subtle" aria-label="删除课程" disabled={busy} onClick={() => ask(c)}><Trash2 size={18}/></Button>
          </div>
          {parent && <Button className="link library-parent" onClick={() => app.openCourse(parent)}>
            <CornerUpLeft size={15}/><span className="ellipsis">上节 · {title(parent)}</span><ChevronRight size={15}/>
          </Button>}
        </article>
      })}
      {files && materials.map(file => <article className="card compact library-entry" key={file.id}>
        <Button className="bare library-material" onClick={() => app.openFile(file)}>
          <FileMark file={file}/>
          <span className="grow"><b>{file.title}</b><small>{file.pages} 页 · {size(file.size)}</small></span>
          <ChevronRight size={17} className="subtle"/>
        </Button>
        <div className="line">
          <Button className="icon subtle" aria-label="删除材料" disabled={busy} onClick={() => ask(file)}><Trash2 size={18}/></Button>
          <Button className="small" onClick={() => {app.attach(file); app.tab('learn')}}><Plus size={16}/>加入本课</Button>
        </div>
      </article>)}
      {(files ? !materials.length : !courses.length) && <div className="empty"><LibraryBig size={36}/>
        <h3>{query ? '没有匹配的记录' : files ? '还没有材料' : '第一节课从一个问题开始'}</h3>
        {!query && <Button className="small" onClick={() => app.tab('learn')}>去学习 <ArrowRight size={16}/></Button>}
      </div>}
    </main>
    {remove && <Confirm title={'kind' in remove ? '删除材料？' : '删除课程？'} label="永久删除" close={() => ask(undefined)} danger
      onConfirm={() => {if ('kind' in remove) void app.removeFile(remove.id); else app.removeCourse(remove.id); ask(undefined)}}>
      {'kind' in remove ? '删除本机课库中的副本和补录文字。' : '将同时移除这节课的作答、旁聊、画像证据和复习卡。原始材料会保留。'}
    </Confirm>}
  </section>
}
