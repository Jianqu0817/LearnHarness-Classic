import {useCallback, useLayoutEffect, useRef, type PropsWithChildren, type RefObject} from 'react'
import {animate, AnimatePresence, m, useMotionValue} from 'motion/react'
import {useSchool} from '../components.tsx'
import type {Course} from '../library.ts'
import {triggerHaptic} from '../phone.ts'
import {SPRING_SNAPPY, useQuietMotion} from './Motion.tsx'

const pages = {
  enter: (direction: number) => ({x: 18 * direction, opacity: 0}),
  visible: {x: 0, opacity: 1},
  leave: (direction: number) => ({x: -18 * direction, opacity: 0}),
}

function hasSelection() {
  return document.getSelection()?.isCollapsed === false
}

function ownsGesture(target: Element) {
  if (target.closest('button, a, summary, textarea, input, pre, table, .katex-display, .interrupted')) return true
  const inline = target.closest('.katex')
  return !!inline && inline.scrollWidth > inline.clientWidth + 1
}

// No "next" model action in this path. At either end, resist the gesture without
// dispatching anything except local feedback. Long presses belong to text selection.
export function StepDeck({course, board, focused, children}: PropsWithChildren<{
  course: Course; board: RefObject<HTMLElement | null>; focused: boolean
}>) {
  const app = useSchool()
  const {cursor} = course
  const step = course.lesson!.steps[cursor]
  const brief = !focused && !step.question && !step.citations.length && !step.anchor
    && !course.job && step.board.length === 1 && step.board[0].kind === 'text' && step.board[0].text.length < 100
  const last = useRef(cursor)
  const direction = cursor >= last.current ? 1 : -1
  const drag = useRef<{x: number; y: number; start: number; cursor: number} | null>(null)
  const x = useMotionValue(0)
  const still = useQuietMotion()
  const bindBoard = useCallback((node: HTMLElement | null) => {
    if (!node) return
    board.current = node
    // A departing card unmounts after its successor has already claimed the ref.
    return () => { if (board.current === node) board.current = null }
  }, [board])

  function start(target: EventTarget, x: number, y: number) {
    drag.current = null
    if (focused || app.state.busy || hasSelection() || !(target instanceof Element) || ownsGesture(target)) return
    drag.current = {x, y, start: performance.now(), cursor}
  }
  function move(left: number, top: number) {
    const origin = drag.current
    if (!origin) return
    const dy = Math.abs(top - origin.y)
    if (dy > 10 && dy > Math.abs(left - origin.x)) drag.current = null
  }
  function release(left: number, top: number) {
    const origin = drag.current
    drag.current = null
    if (!origin || origin.cursor !== cursor || focused || app.state.busy || hasSelection()) return
    const dx = left - origin.x
    const dy = top - origin.y
    if (Math.abs(dx) < 40 || Math.abs(dx) < Math.abs(dy) * 1.5 || performance.now() - origin.start > 680) return
    const next = cursor + (dx < 0 ? 1 : -1)
    if (course.lesson?.steps[next]) {
      triggerHaptic(app)
      app.classroom.turn(course, next)
    } else {
      triggerHaptic(app, 'warning')
      if (!still) {
        x.set(dx < 0 ? -12 : 12)
        animate(x, 0, SPRING_SNAPPY)
      }
    }
  }

  useLayoutEffect(() => {
    last.current = cursor
    const scroll = board.current!
    scroll.scrollTop = 0
    const bounds = scroll.parentElement!
    const edges = () => {
      bounds.classList.toggle('above', scroll.scrollTop > 3)
      bounds.classList.toggle('below', scroll.scrollHeight - scroll.scrollTop > scroll.clientHeight + 3)
    }
    edges()
    const observer = new ResizeObserver(edges)
    observer.observe(scroll)
    observer.observe(scroll.firstElementChild!)
    scroll.addEventListener('scroll', edges, {passive: true})
    return () => {
      observer.disconnect()
      scroll.removeEventListener('scroll', edges)
    }
  }, [board, cursor, focused])

  return <m.div className="board-space" style={{x}}
    onTouchStart={e => {
      if (e.touches.length === 1) start(e.target, e.touches[0].clientX, e.touches[0].clientY)
      else drag.current = null
    }}
    onTouchMove={e => move(e.touches[0].clientX, e.touches[0].clientY)}
    onTouchEnd={e => release(e.changedTouches[0].clientX, e.changedTouches[0].clientY)}
    onTouchCancel={() => {drag.current = null}}
    onPointerDown={e => {if (e.pointerType === 'mouse' && !e.button) start(e.target, e.clientX, e.clientY)}}
    onPointerUp={e => {if (e.pointerType === 'mouse') release(e.clientX, e.clientY)}}>
    <AnimatePresence mode="popLayout" initial={false} custom={direction}>
      <m.div className={'paper board-sheet' + (brief ? ' brief' : '')} key={cursor} custom={direction} variants={pages}
        initial="enter" animate="visible" exit="leave" transition={{duration: .22, ease: [.2,.7,.2,1]}}>
        <main className="board scroll selectable" ref={bindBoard}>
          <div className="board-flow">{children}</div>
        </main>
      </m.div>
    </AnimatePresence>
  </m.div>
}
