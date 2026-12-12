import {createContext, memo, useContext, useEffect, useRef, useState, useSyncExternalStore,
  type PropsWithChildren, type ReactNode, type RefObject} from 'react'
import {m, type HTMLMotionProps} from 'motion/react'
import {ArrowLeft, ArrowUpRight, Check, ChevronDown, ChevronRight, Copy, FileCode2} from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import 'katex/dist/katex.min.css'
import {normalizeMathDelimiters} from '../../../web/src/components/markdownMath.ts'
import type {School} from './school.ts'
import type {Step} from './engine/index.ts'
import {XiaoZ} from './avatar/XiaoZ.tsx'
import {literalPercentages} from './math.ts'
import {triggerHaptic, type HapticStyle} from './phone.ts'
import {LayoutMotion, SPRING_SNAPPY, useQuietMotion} from './ui/Motion.tsx'
import {Sheet} from './ui/Sheet.tsx'

export const SchoolContext = createContext<School | null>(null)
export function useSchool() {
  const app = useContext(SchoolContext)!
  useSyncExternalStore(app.subscribe, app.snapshot)
  return app
}

export function Brand() {
  return <span className="brand"><span className="mark" aria-hidden="true">L</span>LearnHarness</span>
}

export function BusyPill() {
  const app = useSchool()
  const {busy} = app.state
  if (!busy) return null
  return <m.div className="busy glass" role="status" initial={{opacity: 0, y: 7}} animate={{opacity: 1, y: 0}}
    exit={{opacity: 0, y: 5}} transition={SPRING_SNAPPY}>
    <i className="busy-light" aria-hidden="true"/><span>{busy.label}</span>
    {busy.cancellable && <Button className="small" onClick={() => app.cancel()}>停止</Button>}
  </m.div>
}

export function Button({haptic, onClick, className, ...rest}: HTMLMotionProps<'button'> & {haptic?: HapticStyle}) {
  const app = useContext(SchoolContext)!
  const icon = className?.split(' ').includes('icon')
  return <m.button type="button" className={className} data-press="" whileTap={{scale: icon ? .90 : .97}}
    transition={SPRING_SNAPPY} onClick={event => {
      if (haptic) triggerHaptic(app, haptic)
      onClick?.(event)
    }} {...rest}/>
}

export function Segmented<T extends string | number>({id, label, value, options, onChange, disabled}: {
  id: string; label: string; value: T; options: ReadonlyArray<{value: T; label: ReactNode; disabled?: boolean}>
  onChange: (next: T) => void; disabled?: boolean
}) {
  return <LayoutMotion>
    <div className="seg" role="group" aria-label={label}>
      {options.map(option => <Button key={option.value} aria-pressed={option.value === value}
        disabled={disabled || option.disabled} haptic="light" onClick={() => onChange(option.value)}>
        {option.value === value && <m.span aria-hidden="true" className="seg-pill" layoutId={id} transition={SPRING_SNAPPY}/>}
        <span className="seg-label">{option.label}</span>
      </Button>)}
    </div>
  </LayoutMotion>
}

export function Fold({title, children, open = false}: PropsWithChildren<{title: ReactNode; open?: boolean}>) {
  const [expanded, set] = useState(open)
  return <div className="fold">
    <Button className="fold-title" aria-expanded={expanded} haptic="light" onClick={() => set(!expanded)}>
      <span className="grow">{title}</span><ChevronDown size={17}/>
    </Button>
    <m.div className="fold-body" initial={false} inert={!expanded}
      animate={{height: expanded ? 'auto' : 0, opacity: expanded ? 1 : 0}} transition={{duration: .2}}>
      <div className="stack tight">{children}</div>
    </m.div>
  </div>
}

export function Bar({title, children, back = true}: PropsWithChildren<{title: string; back?: boolean}>) {
  const app = useSchool()
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    const bar = ref.current!
    const screen = bar.closest('.screen')
    function onScroll(event: Event) {
      const main = event.target
      if (main instanceof HTMLElement && main.matches('main.scroll')) {
        bar.classList.toggle('scrolled', main.scrollTop > 4)
      }
    }
    screen?.addEventListener('scroll', onScroll, true)
    return () => screen?.removeEventListener('scroll', onScroll, true)
  }, [])
  return <header className="bar" ref={ref}>
    {back && <Button className="icon bar-back" haptic="light" aria-label="返回" onClick={() => app.back()}><ArrowLeft size={20}/></Button>}
    <strong>{title}</strong>
    {children}
  </header>
}

export function Row({icon, name, desc, onClick, children, disabled}: PropsWithChildren<{
  icon?: ReactNode; name: ReactNode; desc?: ReactNode; onClick?: () => void; disabled?: boolean
}>) {
  const contents = <>{icon && <span className="row-icon">{icon}</span>}<span className="grow"><b>{name}</b>{desc && <small>{desc}</small>}</span>
    {children ?? (onClick && <ChevronRight className="subtle"/>)}</>
  return onClick ? <Button className="row" disabled={disabled} onClick={onClick}>{contents}</Button>
    : <div className="row">{contents}</div>
}

export function Toggle({label, value, onChange, disabled}: {
  label: string; value: boolean; onChange: (v: boolean) => void; disabled?: boolean
}) {
  return <Button className="toggle" role="switch" aria-checked={value} disabled={disabled} haptic="light"
    aria-label={label} onClick={() => onChange(!value)}>
    <m.span initial={false} animate={{x: value ? 18 : 0}} transition={SPRING_SNAPPY}>
      {value && <Check size={13}/>}
    </m.span>
  </Button>
}

export {Sheet as Modal}

export function Confirm({title, label, children, onConfirm, close, danger}: PropsWithChildren<{
  title: string; label: string; onConfirm: () => void; close: () => void; danger?: boolean
}>) {
  const app = useSchool()
  useEffect(() => { if (danger) triggerHaptic(app, 'warning') }, [app, danger])
  return <Sheet title={title} close={close} danger={danger}>{children}
    <div className="line confirm-actions"><Button onClick={close}>取消</Button>
      <Button className={danger ? 'danger' : 'primary'} onClick={onConfirm}>{label}</Button></div>
  </Sheet>
}

export function MiniZ({mood, talk}: {mood?: Step['mood']; talk?: boolean}) {
  const app = useSchool()
  const fault = app.state.animationWarning
  const mode = useQuietMotion() ? 'static' : fault?.mode ?? app.data.prefs.motion
  return <span className="xiaoz-scene" data-mood={mood ?? 'neutral'} data-speaking={!!talk}>
    <span className="xiaoz-aura" aria-hidden="true"/>
    <span className="xiaoz-stage">
      <XiaoZ mode={mode} mood={mood} paused={app.state.keyboard || app.state.paused} speaking={talk}
        onDegrade={(reason,slow) => app.update({animationWarning:{
          reason,mode: slow && mode === 'full' ? 'saver' : 'static',
        }})}/>
    </span>
    {fault && <span className="still">{mode === 'saver' ? '省电' : '静态'}</span>}
  </span>
}

export function External({url, children}: PropsWithChildren<{url: string}>) {
  const app = useSchool()
  if (!/^https?:\/\//.test(url)) return <>{children}</>
  return <a href={url} onClick={e => {
    e.preventDefault()
    void app.phone('open', {url}).catch(error => app.fail(error))
  }}>{children} <ArrowUpRight size={14}/></a>
}

export function CodeBlock({text, language}: {text: string; language?: string}) {
  const app = useSchool()
  const [copied, set] = useState(false)
  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => set(false), 1800)
    return () => clearTimeout(timer)
  }, [copied])
  return <div className="code-block">
    <div className="code-bar line"><FileCode2 size={15}/><span className="grow">{language || '代码'}</span>
      {navigator.clipboard?.writeText && <Button className="small" aria-label={copied ? '已复制' : '复制代码'}
        onClick={() => navigator.clipboard.writeText(text).then(() => set(true), () => app.notice('请长按代码选择并复制。'))}>
        {copied ? <Check size={15}/> : <Copy size={15}/>}{copied ? '已复制' : '复制'}
      </Button>}
    </div>
    <pre><code>{text}</code></pre>
  </div>
}

export const Rich = memo(function Rich({text}: {text: string}) {
  return <div className="rich"><Markdown remarkPlugins={[remarkMath, remarkGfm]}
    rehypePlugins={[literalPercentages, [rehypeKatex, {trust: false, strict: false, maxExpand: 500, maxSize: 20}]]}
    skipHtml components={{
      img: ({alt}) => <span>{alt || '外部图片未加载'}</span>,
      a: ({href, children}) => <External url={href ?? ''}>{children}</External>,
      pre: ({node, children}) => {
        const code = node?.children[0]
        if (code?.type !== 'element' || code.children[0]?.type !== 'text') return <pre>{children}</pre>
        const language = String(code.properties.className ?? '').match(/language-([\w+#.-]+)/)?.[1]
        return <CodeBlock text={code.children[0].value.replace(/\n$/, '')} language={language}/>
      },
    }}>{normalizeMathDelimiters(text)}</Markdown></div>
})

export function size(bytes: number) {
  return bytes < 1048576 ? Math.max(1, Math.ceil(bytes / 1024)) + ' KB' : (bytes / 1048576).toFixed(1) + ' MB'
}
export function date(time: number) {
  const d = new Date(time)
  return d.getFullYear() + '.' + (d.getMonth()+1) + '.' + d.getDate()
}

// Keep the excerpt while tapping a toolbar button, but never quote text from another pane.
export function useExcerpt(ref: RefObject<HTMLElement | null>, key: string) {
  const [selection, set] = useState('')
  useEffect(() => {
    set('')
    const read = () => {
      const s = getSelection()
      if (s && !s.isCollapsed && ref.current?.contains(s.anchorNode) && ref.current.contains(s.focusNode)) {
        set(s.toString().trim().slice(0, 2400))
      } else set('')
    }
    document.addEventListener('selectionchange', read)
    return () => document.removeEventListener('selectionchange', read)
  }, [ref, key])
  return selection
}
