import {useContext, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode} from 'react'
import {Maximize2, X} from 'lucide-react'
import {BoardReadingContext} from './MarkdownDocBlock'

/** Lift one static vector figure into the browser's top layer, leaving the board in place. */
export function BoardFigureZoom({label, children, renderPreview}: {
  label: string; children: ReactNode; renderPreview: () => ReactNode
}) {
  const id = useId()
  const inline = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const [aspect, setAspect] = useState<number | null>(null)
  const {onReadingChange} = useContext(BoardReadingContext)
  const open = aspect !== null

  useLayoutEffect(() => {
    if (open && !dialog.current?.open) dialog.current?.showModal()
  }, [open])
  useEffect(() => {
    if (!open || !onReadingChange) return
    onReadingChange(true)
    return () => onReadingChange(false)
  }, [open, onReadingChange])

  function expand() {
    const viewBox = inline.current?.querySelector('svg')?.viewBox.baseVal
    if (!viewBox?.width || !viewBox.height) return
    setAspect(viewBox.width / viewBox.height)
  }

  return <div className="board-figure-zoom">
    <div className="board-figure-zoom__tools">
      <button type="button" ref={trigger} className="board-figure-zoom__button" aria-haspopup="dialog" aria-controls={id}
        aria-label={`放大图：${label}`} title="放大图" onClick={expand}><Maximize2 aria-hidden="true"/>放大图</button>
    </div>
    <div className="board-figure-zoom__inline" ref={inline}>{children}</div>
    <dialog id={id} ref={dialog} className="board-figure-zoom__dialog" aria-label={`放大图：${label}`}
      onClick={event => {if (event.currentTarget === event.target) event.currentTarget.close()}}
      onClose={() => {setAspect(null); trigger.current?.focus({preventScroll:true})}}>
      {open && <>
        <div className="board-figure-zoom__art" style={{'--figure-aspect':aspect} as CSSProperties}>{renderPreview()}</div>
        <button type="button" autoFocus className="board-figure-zoom__close" aria-label="关闭放大图"
          title="关闭放大图（Esc）" onClick={() => dialog.current?.close()}><X aria-hidden="true"/></button>
      </>}
    </dialog>
  </div>
}
