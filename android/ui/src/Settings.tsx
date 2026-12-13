import {useLayoutEffect, useRef, useState} from 'react'
import {m} from 'motion/react'
import {BookUser, Check, Database, Download, LockKeyholeOpen, MessagesSquare, Moon, Palette,
  RotateCcw, Send, SlidersHorizontal, Smartphone, Sun, Upload, UserRoundPen} from 'lucide-react'
import {Bar, Button, Confirm, External, Fold, MiniZ, Rich, Row, Segmented, size, useSchool} from './components.tsx'
import {fresh, type Preferences} from './library.ts'
import {systemDark} from './phone.ts'
import {SPRING_SNAPPY} from './ui/Motion.tsx'
import type {Message} from './engine/index.ts'
import {contextCeiling} from './engine/model.ts'
import './styles/settings.css'

const palettes: Preferences['palette'][] = ['雾蓝', '松石', '琥珀', '鸢尾', '蔷薇']
const appearances = [
  {value: 'light', label: <><Sun size={16}/>浅色</>},
  {value: 'dark', label: <><Moon size={16}/>深色</>},
  {value: 'system', label: <><Smartphone size={16}/>跟随系统</>},
] as const
const gradingModes = [
  {value: 'ask', label: '下次再选'},
  {value: 'auto', label: '自动评课'},
  {value: 'manual', label: '手动评课'},
] as const
const animations = [
  {value: 'full', label: '流畅动态'},
  {value: 'saver', label: '省电动态'},
  {value: 'static', label: '静态'},
] as const
const tones = ['自然', '温柔', '严格', '直截了当', '爱吐槽']

function ContextWindow() {
  const app = useSchool()
  const current = app.data.prefs.contextTokens ?? contextCeiling
  const [draft, setDraft] = useState(String(current))
  const tokens = Number(draft)
  const valid = Number.isInteger(tokens) && tokens > 0 && tokens <= contextCeiling
  return <div className="stack tight">
    <label htmlFor="context-window">模型上下文窗口（token）</label>
    <div className="line">
      <input className="grow" id="context-window" inputMode="numeric" value={draft}
        onChange={event => setDraft(event.target.value)}/>
      <Button className="small" disabled={!valid || current === tokens} onClick={() => {
        app.settings({contextTokens: tokens})
        app.notice('已更新，从下一次请求起生效。')
      }}>应用</Button>
    </div>
    <p className="sub">{valid ? '按所用模型中最小的窗口填写。最多 500000，估算时已预留回复空间。'
      : '请输入 1 到 500000 之间的整数。'}</p>
  </div>
}

export function Settings() {
  const app = useSchool()
  const {prefs, profile, courses} = app.data
  const {config, materials, animationWarning} = app.state
  const appearance = prefs.themeMode ?? (prefs.dark ? 'dark' : 'light')

  return <section className="screen"><Bar title="我的" back={false}/>
    <main className="scroll pad stack settings-page">
      <nav className="glass settings-hub" aria-label="我的学习与数据">
        <Row icon={<BookUser/>} name="学习画像" onClick={() => app.push({name: 'profile'})}
          desc={profile.knowledge.length + ' 条知识记录 · ' + profile.insights.length + ' 条观察'}/>
        <Row icon={<UserRoundPen/>} name="编辑小Z" desc={prefs.persona.tone + ' · 人设与试聊'}
          onClick={() => app.push({name: 'persona'})}/>
        <Row icon={<SlidersHorizontal/>} name="模型与搜索" onClick={() => app.push({name: 'model'})}
          desc={app.connected ? <><i className="status-dot connected" aria-hidden="true"/>{config?.model}</> : '连接并测试模型'}/>
        <Row icon={<Database/>} name="备份与恢复" desc={courses.length + ' 节课 · ' + materials.length + ' 份材料'}
          onClick={() => app.push({name: 'backup'})}/>
      </nav>

      <section className="glass stack settings-panel">
        <h3><Palette size={19}/>外观与主题</h3>
        <Segmented id="settings-appearance" label="外观模式" value={appearance} options={appearances}
          onChange={mode => app.settings({themeMode: mode, dark: mode === 'system' ? systemDark() : mode === 'dark'})}/>
        <div className="settings-palettes" role="group" aria-label="主题色">
          {palettes.map(palette => {
            const selected = prefs.palette === palette
            return <Button data-palette={palette} key={palette} aria-pressed={selected}
              haptic="light" onClick={() => app.settings({palette})}>
              <span className="settings-swatch" aria-hidden="true">
                {selected && <m.span initial={{scale: .4, opacity: 0}} animate={{scale: 1, opacity: 1}}
                  transition={SPRING_SNAPPY}><Check size={19}/></m.span>}
              </span>{palette}
            </Button>
          })}
        </div>
      </section>

      <section className="glass stack settings-panel">
        <h3><SlidersHorizontal size={19}/>课堂偏好</h3>
        <ContextWindow/>
        <div className="stack tight">
          <h4>下课评估</h4>
          <Segmented id="settings-grading" label="下课评估" value={prefs.grading} options={gradingModes}
            onChange={grading => app.settings({grading})}/>
          <p className="sub">评课会额外调用模型，可能计费。</p>
        </div>
        <div className="stack tight">
          <h4>小Z 的动态形象</h4>
          <Segmented id="settings-motion" label="小Z 的动态形象" value={prefs.motion} options={animations}
            onChange={motion => app.settings({motion})}/>
          {animationWarning && <div className="line settings-recovery">
            <p className="grow">{animationWarning.reason}，本次已改用{animationWarning.mode === 'saver' ? '省电动画' : '静态形象'}。</p>
            <Button className="small" haptic="light" onClick={() => app.update({animationWarning: undefined})}>重试动态</Button>
          </div>}
        </div>
      </section>

      <div className="settings-about">
        <Fold title="LearnHarness · Android 0.1.1">
          <p className="sub">手机独立课堂 · Android 10+。动态小Z 使用 LangCore 渲染与 Nemuri 素材。</p>
          <p><External url="https://github.com/Jianqu0817/LearnHarness-Classic">在 GitHub 查看 Classic 项目</External></p>
        </Fold>
      </div>
    </main>
  </section>
}

export function Persona() {
  const app = useSchool()
  const [draft, setDraft] = useState(app.data.prefs.persona)
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [reset, setReset] = useState(false)
  const latest = useRef<HTMLDivElement>(null)
  const busy = !!app.state.busy
  const model = app.state.config?.cheap || app.state.config?.model || '经济模型'

  useLayoutEffect(() => {
    latest.current?.scrollIntoView({block: 'nearest'})
  }, [messages])

  function test() {
    const turns: Message[] = [...messages, {role: 'user', text: input}]
    void app.tryPersona(draft, turns, reply => {
      setMessages([...turns, {role: 'assistant', text: reply}])
      setInput('')
    })
  }
  function save() {
    app.settings({persona: draft})
    app.checkpoint()
    app.back()
    app.notice('已保存，从下一次回复开始生效。')
  }

  return <section className="screen">
    <Bar title="编辑小Z">
      <Button className="small primary persona-save" disabled={busy || !draft.body.trim()} onClick={save}>保存</Button>
    </Bar>
    <main className="scroll pad stack persona-page">
      <div className="portrait-large"><MiniZ talk={busy} mood="encouraging"/></div>
      <section className="glass stack settings-panel">
        <label>小Z 怎么称呼你
          <input value={draft.name} placeholder="留空则自然称呼" onChange={e => setDraft({...draft, name: e.target.value})}/>
        </label>
        <div className="stack tight">
          <h4>说话风格</h4>
          <div className="persona-tones" role="group" aria-label="说话风格">
            {tones.map(tone => <Button key={tone} haptic="light" aria-pressed={draft.tone === tone}
              onClick={() => setDraft({...draft, tone})}>{tone}</Button>)}
          </div>
        </div>
        <label>互动习惯
          <input placeholder="比如：先举例，再给定义" value={draft.habit} onChange={e => setDraft({...draft, habit: e.target.value})}/>
        </label>
      </section>
      <section className="glass stack tight settings-panel">
        <div className="line">
          <label className="grow" htmlFor="persona-body">人设正文</label>
          <Button className="small plain" onClick={() => setReset(true)}><RotateCcw size={15}/>恢复默认</Button>
        </div>
        <textarea id="persona-body" rows={6} value={draft.body} onChange={e => setDraft({...draft, body: e.target.value})}/>
        <p className="sub">保存后，所有课堂从下一次回复起使用新人设。历史记录、教学目标和评课证据不变。</p>
      </section>
      <section className="glass stack settings-panel persona-chat">
        <div className="stack tight">
          <h3><MessagesSquare size={19}/>用当前草稿试聊</h3>
          <p className="sub">发送将调用 {model}，可能计费。试聊不读写课堂和画像，离开页面后清空。</p>
        </div>
        {messages.length > 0 && <div className="stack tight" role="log" aria-label="试聊记录">
          {messages.map((message, i) => <m.div key={i} className={'message ' + message.role}
            initial={{opacity: 0, y: 8}} animate={{opacity: 1, y: 0}} transition={SPRING_SNAPPY}
            ref={i === messages.length - 1 ? latest : undefined}>
            <Rich text={message.text}/>
          </m.div>)}
        </div>}
        <div className="line">
          <textarea className="grow" aria-label="试聊内容" placeholder="试着问小Z一个问题…" rows={2}
            value={input} disabled={busy} onChange={e => setInput(e.target.value)}/>
          <Button className="primary send" aria-label="发送试聊" haptic="medium"
            disabled={busy || !input.trim()} onClick={test}><Send size={19}/></Button>
        </div>
      </section>
    </main>
    {reset && <Confirm title="恢复默认人设？" label="恢复" danger close={() => setReset(false)}
      onConfirm={() => {setDraft(fresh().prefs.persona); setReset(false)}}>会替换当前草稿，点保存后生效。</Confirm>}
  </section>
}

export function Backup() {
  const app = useSchool()
  const {materials, busy} = app.state
  const bytes = materials.reduce((sum, file) => sum + file.size, 0)
  const [amount, unit] = (bytes ? size(bytes) : '0 KB').split(' ')

  return <section className="screen"><Bar title="备份与恢复"/>
    <main className="scroll pad stack backup-page">
      <section className="card stack">
        <h3><Database size={19}/>本机学习库</h3>
        <dl className="backup-metrics">
          <div><dt>课程</dt><dd>{app.data.courses.length}</dd></div>
          <div><dt>材料</dt><dd>{materials.length}</dd></div>
          <div><dt>原件体积</dt><dd>{amount} <span>{unit}</span></dd></div>
        </dl>
        <p>备份包含课程、追问、画像、复习、偏好、小Z 人设与材料原件，不含模型和搜索配置及密钥。</p>
        <div className="info backup-warning">
          <LockKeyholeOpen size={17}/>
          <p><strong>ZIP 未加密</strong>，照片原件可能含定位信息。请在卸载或换机前导出，妥善保管。</p>
        </div>
        <Button className="primary wide" disabled={!!busy} onClick={() => app.export()}>
          <Download size={19}/>导出完整备份
        </Button>
      </section>
      <section className="glass stack settings-panel">
        <h3><Smartphone size={19}/>从旧手机恢复</h3>
        <p>只选择可信的备份。检查后由你确认是否替换整个课库，现有数据不会与备份合并。</p>
        <Button className="secondary" disabled={!!busy} onClick={() => app.inspect()}>
          <Upload size={18}/>选择 ZIP 备份
        </Button>
      </section>
    </main>
  </section>
}
