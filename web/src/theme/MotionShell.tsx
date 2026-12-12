import {useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode} from 'react'
import {domAnimation, LazyMotion, m, MotionConfig} from 'motion/react'

export const SPRING_TAB = {type:'spring', stiffness:520, damping:38, mass:0.7} as const
export const SPRING_PANEL = {type:'spring', stiffness:380, damping:34, mass:0.85} as const

const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
function watchMotionPreference(notify: () => void) {
  reduced.addEventListener('change', notify)
  return () => reduced.removeEventListener('change', notify)
}

export function MotionShell({children}: {children: ReactNode}) {
  const skip = useSyncExternalStore(watchMotionPreference, () => reduced.matches)
  return <LazyMotion features={domAnimation} strict>
    <MotionConfig reducedMotion="user" skipAnimations={skip} transition={SPRING_PANEL}>
      {children}
    </MotionConfig>
  </LazyMotion>
}

// domAnimation omits layout projection. Measure only the two buttons on selection
// changes, so the pill can spring between them without a layout or drag bundle.
const previousButton = new WeakMap<Element, HTMLElement>()

export function SelectionPill({layoutId}: {layoutId: string}) {
  const pill = useRef<HTMLSpanElement>(null)
  const [travel, setTravel] = useState<{x: number[]; y: number[]; scaleX: number[]}>()

  useLayoutEffect(() => {
    const button = pill.current!.parentElement!
    const group = button.parentElement!
    const previous = previousButton.get(group)
    previousButton.set(group, button)
    if (!previous || previous === button || reduced.matches) return
    const from = previous.getBoundingClientRect()
    const to = button.getBoundingClientRect()
    if (!from.width || !to.width) return
    setTravel({
      x: [from.left - to.left + (from.width - to.width) / 2, 0],
      y: [from.top - to.top + (from.height - to.height) / 2, 0],
      scaleX: [from.width / to.width, 1],
    })
  }, [layoutId])

  return <m.span ref={pill} className="selection-pill" aria-hidden="true" layoutId={layoutId}
    animate={travel} transition={SPRING_TAB}/>
}
