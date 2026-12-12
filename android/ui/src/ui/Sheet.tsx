import {useEffect, useLayoutEffect, useRef, useState, type PropsWithChildren} from 'react'
import {m, useDragControls} from 'motion/react'
import {X} from 'lucide-react'
import {DragMotion, SPRING_SHEET, SPRING_SNAPPY, useQuietMotion} from './Motion.tsx'

export function Sheet({title, close, children, danger}: PropsWithChildren<{
  title: string; close: () => void; danger?: boolean
}>) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [leaving, setLeaving] = useState(false)
  const controls = useDragControls()
  const still = useQuietMotion()
  const dismiss = () => still ? close() : setLeaving(true)

  useLayoutEffect(() => {
    const shell = dialog.current!
    shell.showModal()
    return () => shell.close()
  }, [])

  // Also release the dialog if the WebView suspends an in-flight exit animation.
  useEffect(() => {
    if (!leaving) return
    const timeout = setTimeout(close, 300)
    return () => clearTimeout(timeout)
  }, [leaving, close])

  return <dialog className="sheet-root" ref={dialog} aria-label={title} data-closing={leaving || undefined}
    onCancel={e => {e.preventDefault(); dismiss()}} onClick={e => {if (e.target === dialog.current) dismiss()}}>
    <DragMotion>
      <m.section className="sheet-panel" drag="y" dragListener={false} dragControls={controls}
        dragConstraints={{top: 0, bottom: 0}} dragElastic={{top: .04, bottom: .9}} dragMomentum={false}
        dragTransition={{bounceStiffness: SPRING_SHEET.stiffness, bounceDamping: SPRING_SHEET.damping}}
        onDragEnd={(_, info) => {if (info.offset.y > 78 || info.velocity.y > 560 && info.offset.y > 18) dismiss()}}
        initial={still ? false : {y: '100%'}} animate={{y: leaving ? '100%' : '0%'}}
        transition={leaving ? {duration: .18, ease: 'easeIn'} : SPRING_SHEET}
        onAnimationComplete={() => {if (leaving) close()}}>
        <div className="sheet-heading" onPointerDown={e => {
          if (!(e.target as HTMLElement).closest('button')) controls.start(e)
        }}>
          <div className="sheet-handle" aria-hidden="true"/>
          <div className="line">
            <h2 className={'grow' + (danger ? ' warn' : '')}>{title}</h2>
            <m.button type="button" className="icon" aria-label="关闭" onClick={dismiss}
              whileTap={{scale: .9}} transition={SPRING_SNAPPY}><X size={19}/></m.button>
          </div>
        </div>
        <div className="sheet-content scroll stack">{children}</div>
      </m.section>
    </DragMotion>
  </dialog>
}
