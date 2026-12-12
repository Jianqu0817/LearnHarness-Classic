import './webview.ts'
import './theme.css'
import {useEffect, useLayoutEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {AnimatePresence, m} from 'motion/react'
import {GraduationCap, LibraryBig, UserRound, X} from 'lucide-react'
import {School} from './school.ts'
import {connectPhone, systemDark, triggerHaptic} from './phone.ts'
import {SchoolContext, useSchool, Button, BusyPill, Confirm, size} from './components.tsx'
import {AmbientBg} from './ui/AmbientBg.tsx'
import {LayoutMotion, MotionRoot, SPRING_SNAPPY, SPRING_SMOOTH, useQuietMotion} from './ui/Motion.tsx'
import {Learn, Library} from './Home.tsx'
import {ModelSetup} from './ModelSetup.tsx'
import {Backup, Persona, Settings} from './Settings.tsx'
import {Classroom, Side, Timeline} from './Classroom.tsx'
import {Profile, Review, Sources, Summary} from './Learning.tsx'
import {Reader} from './Reader.tsx'

const canMix = CSS.supports('color', 'color-mix(in srgb, red 50%, blue)')
const canBlur = CSS.supports('backdrop-filter', 'blur(1px)') || CSS.supports('-webkit-backdrop-filter', 'blur(1px)')
const chromium = /(?:Chrome|Chromium)\/(\d+)/.exec(navigator.userAgent)
const legacy = chromium ? Number(chromium[1]) < 100 : !canMix && !canBlur
const classes = document.documentElement.classList
classes.toggle('no-blur', !canBlur)
classes.toggle('no-color-mix', !canMix)
classes.toggle('legacy-webview', legacy)

function Screen() {
  const app = useSchool()
  const course = app.current
  switch (app.route.name) {
    case 'learn': return <Learn/>
    case 'library': return <Library/>
    case 'settings': return <Settings/>
    case 'model': return <ModelSetup/>
    case 'persona': return <Persona/>
    case 'review': return <Review/>
    case 'profile': return <Profile/>
    case 'backup': return <Backup/>
    case 'reader': return <Reader file={app.file(app.route.materialId!)}/>
    case 'classroom': return <Classroom course={course!}/>
    case 'timeline': return <Timeline course={course!}/>
    case 'summary': return <Summary course={course!}/>
    case 'side': return <Side course={course!}/>
    case 'sources': return <Sources course={course!}/>
  }
}
const tabs = [['learn', '学习', GraduationCap], ['library', '课库', LibraryBig], ['settings', '我的', UserRound]] as const

function TabBar() {
  const app = useSchool()
  return <LayoutMotion>
    <nav aria-label="主导航" className="tabs glass">
      {tabs.map(([key, label, Icon]) => {
        const active = key === app.route.name
        return <Button key={key} haptic="light" onClick={() => app.tab(key)} aria-current={active ? 'page' : undefined}>
          {active && <m.span layoutId="tab-pill" transition={SPRING_SNAPPY} className="tab-pill" aria-hidden="true"/>}
          <m.span className="tab-icon" initial={false} animate={{scale: active ? 1.06 : 1}} transition={SPRING_SNAPPY}>
            <Icon size={20}/>
          </m.span>
          <span className="tab-text">{label}</span>
        </Button>
      })}
    </nav>
  </LayoutMotion>
}

function Busy() {
  const app = useSchool()
  const [lift, setLift] = useState<number>()
  useLayoutEffect(() => {
    const footer = document.querySelector<HTMLElement>('.route footer')
    if (!footer) { setLift(undefined); return }
    const observer = new ResizeObserver(() => setLift(footer.offsetHeight + 20))
    observer.observe(footer)
    return () => observer.disconnect()
  }, [app.route.name, app.state.keyboard])
  return <div className="float-center busy-wrap" style={lift ? {bottom: 'calc(' + lift + 'px + var(--safe-bottom))'} : undefined}>
    <BusyPill/>
  </div>
}

function Toast({message, error}: {message: string; error: boolean}) {
  const app = useSchool()
  const start = useRef(0)
  const hide = () => app.update({error: undefined, notice: undefined})
  useEffect(() => { if (error) triggerHaptic(app, 'warning') }, [app, error])
  return <div className="float-center toast-wrap">
    <m.div className={'toast glass' + (error ? ' error' : '')} role={error ? 'alert' : 'status'}
      initial={{opacity: 0, y: -20, scale: .94}} animate={{opacity: 1, y: 0, scale: 1}}
      exit={{opacity: 0, y: -24, scale: .94}} transition={SPRING_SMOOTH}
      onTouchStart={e => {start.current = e.touches[0].clientY}}
      onTouchEnd={e => {
        const copy = e.currentTarget.querySelector('.toast-copy')!
        if (start.current - e.changedTouches[0].clientY > 26 && copy.scrollHeight <= copy.clientHeight) hide()
      }}>
      <i className="status-dot" aria-hidden="true"/><div className="toast-copy">{message}</div>
      <Button className="icon" aria-label="关闭通知" onClick={hide}><X size={17}/></Button>
    </m.div>
  </div>
}

// Only animate the incoming route. An outgoing classroom must not subscribe to the
// next course's live store or hold on to XiaoZ's single GPU session during navigation.
function Page() {
  const app = useSchool()
  const route = app.route
  const still = useQuietMotion()
  const depth = app.state.routes.length
  const lastDepth = useRef(depth)
  const pop = depth < lastDepth.current
  useLayoutEffect(() => {lastDepth.current = depth}, [depth])
  const slide = route.name === 'side' ? {y: 65} : depth === 1 && !pop ? {y: 8} : {x: pop ? -18 : 18}
  return <m.div key={[route.name,route.courseId,route.materialId,route.threadId].join('/')}
    className="route" initial={still ? false : {...slide, opacity: .45}} animate={{x: 0, y: 0, opacity: 1}}
    transition={SPRING_SMOOTH}>
    <Screen/>
  </m.div>
}

// Only acknowledge newly returned evidence, never replay feedback on a history
// visit, on restore, or when a learner marks their own review card.
function useResultFeedback(app: School) {
  useEffect(() => {
    let before = app.state
    return app.subscribe(() => {
      const prior = before
      before = app.state
      const id = prior.busy?.courseId
      if (!id || before.data.courses === prior.data.courses) return
      const old = prior.data.courses.find(c => c.id === id)
      if (!old?.job) return
      const current = before.data.courses.find(c => c.id === id)
      if (!current?.lesson || current.job) return
      const {attempts, report} = current.lesson
      const newAnswer = old.job.kind === 'answer' && attempts.length > (old.lesson?.attempts.length ?? 0)
      if ((newAnswer && attempts[attempts.length - 1].result === 'correct')
        || (old.job.kind === 'assess' && report?.status === 'mastered')) triggerHaptic(app, 'success')
    })
  }, [app])
}

function App() {
  const app = useSchool()
  useResultFeedback(app)
  const {busy, error, notice, fatal, booted, restore, keyboard, animationWarning} = app.state
  const {palette, dark, motion, themeMode} = app.data.prefs
  const mode = animationWarning?.mode ?? motion
  useEffect(() => {
    // Android often resumes before the document becomes visible again.
    // XiaoZ observes document.visibilitychange separately; never latch the two signals together.
    window.onPhoneVisibility = (paused, keyboard) => app.visibility(paused, keyboard)
    window.onPhoneBack = () => {
      const dialog = document.querySelector('dialog[open]')
      if (dialog) {dialog.dispatchEvent(new Event('cancel', {cancelable:true})); return true}
      return app.back()
    }
    const changed = () => { if (document.hidden) app.checkpoint() }
    const checkpoint = () => app.checkpoint()
    document.addEventListener('visibilitychange', changed)
    window.addEventListener('pagehide', checkpoint)
    void app.boot()
    return () => {
      document.removeEventListener('visibilitychange', changed)
      window.removeEventListener('pagehide', checkpoint)
      delete window.onPhoneVisibility
      delete window.onPhoneBack
    }
  }, [app])
  useEffect(() => {
    if (!legacy || !booted) return
    void app.phone('theme', {legacyHint: true}).then(show => {
      if (show) app.notice('当前系统 WebView 版本较旧，建议在应用商店更新 Android System WebView 以获得完整通透视效。')
    })
  }, [app, booted])
  useEffect(() => {
    if (!booted || themeMode !== 'system') return
    const media = matchMedia('(prefers-color-scheme: dark)')
    const sync = () => {
      const night = systemDark()
      if (app.data.prefs.dark !== night) app.settings({dark: night})
    }
    window.onPhoneSystemTheme = sync
    media.addListener(sync)
    sync()
    return () => { media.removeListener(sync); delete window.onPhoneSystemTheme }
  }, [app, booted, themeMode, dark])
  if (fatal || !booted) return <div className="startup" role="status">
    <span className="app-mark" aria-hidden="true">L</span>
    {fatal ? <><h2>暂时无法打开课库</h2><p>{fatal}</p><button onClick={() => app.boot()}>重新读取</button></> : '正在打开本机课库…'}
  </div>
  const showTabs = tabs.some(([name]) => name === app.route.name) && !keyboard
  const course = app.current
  const mood = app.route.name === 'classroom' && course ? course.lesson?.steps[course.cursor]?.mood : undefined
  const message = error || notice
  return <MotionRoot still={mode === 'static'}>
    <div className={'phone' + (dark ? ' dark' : '') + (showTabs ? ' has-tabs' : '')}
      data-palette={palette} data-screen={app.route.name} data-motion={mode} data-keyboard={keyboard}>
      <AmbientBg mood={mood}/>
      <Page/>
      {showTabs && <TabBar/>}
      <AnimatePresence>
        {busy && (!mood || keyboard) && <Busy key="busy"/>}
        {message && <Toast key={message} message={message} error={!!error}/>}
      </AnimatePresence>
      {restore && <Confirm title="替换这台手机的课库？" label="确认替换" danger close={() => app.restore(false)}
        onConfirm={() => app.restore(true)}>
        <p>备份包含 {restore.data!.courses.length} 节课、{restore.count} 份材料（{size(restore.bytes)}）。</p>
        <p>本机现有的 {app.data.courses.length} 节课、{app.state.materials.length} 份材料、画像与偏好将被替换，不能撤销。请先备份需要保留的内容。</p>
        <p className="sub">不会导入密钥。恢复后可离线阅读，调用模型前请重新测试。</p>
      </Confirm>}
    </div>
  </MotionRoot>
}

async function main() {
  const phone = import.meta.env.DEV && !window.LearnHarness ? (await import('../dev/preview.ts')).preview : await connectPhone()
  const app = new School(phone)
  createRoot(document.getElementById('root')!).render(<SchoolContext.Provider value={app}><App/></SchoolContext.Provider>)
}

void main().catch(error => {
  const root = document.getElementById('root')!
  root.className = 'startup'
  root.textContent = error instanceof Error ? error.message : '加载失败，请重新打开应用。'
})
