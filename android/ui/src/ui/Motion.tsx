import {createContext, useContext, useSyncExternalStore, type PropsWithChildren} from 'react'
import {domAnimation, domLayout, LazyMotion, MotionConfig} from 'motion/react'

export const SPRING_SNAPPY = {type: 'spring', stiffness: 520, damping: 36, mass: .7} as const
export const SPRING_SMOOTH = {type: 'spring', stiffness: 360, damping: 32, mass: .85} as const
export const SPRING_SHEET = {type: 'spring', stiffness: 380, damping: 34, mass: .9} as const

const reduced = matchMedia('(prefers-reduced-motion: reduce)')
const quiet = createContext(false)
const listen = (update: () => void) => {
  reduced.addListener(update)
  return () => reduced.removeListener(update)
}
export function useQuietMotion() {
  return useContext(quiet)
}

export function MotionRoot({children, still}: PropsWithChildren<{still: boolean}>) {
  const system = useSyncExternalStore(listen, () => reduced.matches)
  return <LazyMotion features={domAnimation} strict>
    <MotionConfig reducedMotion={still ? 'always' : 'user'} skipAnimations={still || system}>
      <quiet.Provider value={still || system}>{children}</quiet.Provider>
    </MotionConfig>
  </LazyMotion>
}

// domAnimation alone has neither shared layout projection nor gesture tracking.
// Only the moving controls opt into layout. Sheet/notification drag loads on first use.
export function LayoutMotion({children}: PropsWithChildren) {
  return <LazyMotion features={domLayout} strict>{children}</LazyMotion>
}

const gestures = () => import('./gestures.ts').then(module => module.features)
export function DragMotion({children}: PropsWithChildren) {
  return <LazyMotion features={gestures} strict>{children}</LazyMotion>
}
