import {Copy, ExternalLink, MessageSquareText} from 'lucide-react'
import {useEffect, useRef, useState, type RefObject} from 'react'
import {createPortal} from 'react-dom'
import type {Source} from './protocol'
import {nativeWindow, type SourceDoc} from './connection'
import {PdfVisionPane, type PdfRegionQuestion} from '../components/classroom/PdfVisionPane'

const tierLabels: Record<string, string> = {tier1:'Tier 1 · 用户资料', tier2:'Tier 2 · 教法知识库', tier3:'Tier 3 · 公网资料'}

export function SelectionAskButton({root, onAsk}: {
  root: RefObject<HTMLElement | null>; onAsk: (quote: string) => void
}) {
  const [selected, setSelected] = useState<{quote: string; x: number; y: number} | null>(null)
  useEffect(() => {
    function moveToSelection() {
      const selection = window.getSelection()
      const container = root.current
      const quote = selection?.toString().trim()
      if (!container || !selection?.anchorNode || !selection.focusNode || !selection.rangeCount || !quote ||
          !container.contains(selection.anchorNode) || !container.contains(selection.focusNode)) {
        setSelected(null)
        return
      }
      const range = selection.getRangeAt(0)
      const box = range.getBoundingClientRect()
      const viewport = container.closest('.drawer-content, .studio-scroll')?.getBoundingClientRect()
      if (!box.width || box.bottom <= (viewport?.top ?? 0) ||
          box.top >= (viewport?.bottom ?? window.innerHeight)) {
        setSelected(null)
        return
      }
      setSelected({
        quote,
        x: Math.max(58, Math.min(window.innerWidth - 58, (box.left + box.right) / 2)),
        y: box.top >= (viewport?.top ?? 0) + 45 ? box.top - 40 : Math.min(window.innerHeight - 40, box.bottom + 6),
      })
    }

    document.addEventListener('selectionchange', moveToSelection)
    window.addEventListener('scroll', moveToSelection, true)
    window.addEventListener('resize', moveToSelection)
    return () => {
      document.removeEventListener('selectionchange', moveToSelection)
      window.removeEventListener('scroll', moveToSelection, true)
      window.removeEventListener('resize', moveToSelection)
    }
  }, [root])

  if (!selected) return null
  return createPortal(<button type="button" className="primary"
    style={{ position: 'fixed', zIndex: 35, top: selected.y, left: selected.x, transform: 'translateX(-50%)', boxShadow: 'var(--shadow-paper)' }}
    onPointerDown={event => event.preventDefault()}
    onClick={() => {
      onAsk(selected.quote)
      window.getSelection()?.removeAllRanges()
      setSelected(null)
    }}><MessageSquareText aria-hidden="true"/>问小Z</button>, document.body)
}

export function SourceReader({current, sources, docs, visible, onAsk, onAskRegion}: {
  current: Source | null; sources: Source[]; docs: SourceDoc[]; visible: boolean
  onAsk: (quote: string) => void
  onAskRegion: (region: PdfRegionQuestion, pageText: string) => void
}) {
  const [selectedId, setSelectedId] = useState('')
  const [copyState, setCopyState] = useState('')
  const [textDocId, setTextDocId] = useState('')
  const scroller = useRef<HTMLDivElement>(null)
  const entries = new Map(docs.map(doc => [doc.doc_id, doc.title]))
  for (const source of sources) if (!entries.has(source.doc_id)) entries.set(source.doc_id, source.title || '课堂引用')
  const docId = selectedId && entries.has(selectedId) ? selectedId : (current?.doc_id || entries.keys().next().value)
  const activeDoc = docs.find(doc => doc.doc_id === docId)
  const citations = sources.filter(source => source.doc_id === docId)
  const chunks = [...(activeDoc?.chunks ?? [])]
  for (const source of citations) {
    if (!chunks.some(chunk => chunk.anchor_id === source.anchor_id)) {
      chunks.push({anchor_id: source.anchor_id, page: source.page ?? 0, text: source.quote})
    }
  }
  const tier = activeDoc?.tier ?? citations[0]?.tier
  const url = activeDoc?.source_url ?? citations[0]?.source_url
  const isPdf = activeDoc?.source_path?.toLowerCase().endsWith('.pdf') === true
  const showPdf = isPdf && textDocId !== docId
  const citedPage = current?.doc_id === docId
    ? current?.page ?? chunks.find(chunk => chunk.anchor_id === current?.anchor_id)?.page
    : undefined
  useEffect(() => { if (current) setSelectedId(current.doc_id) }, [current])
  useEffect(() => { setCopyState('') }, [url])
  useEffect(() => {
    if (visible) scroller.current?.querySelector('[aria-current="true"]')?.scrollIntoView({block:'nearest'})
  }, [docId, current?.anchor_id, showPdf, visible])

  if (!docId) return <p className="empty">这节课还没有引用。老师引用资料后，可以在这里跳到对应段落。</p>

  return <section className="source-reader" aria-label="原文资料">
    {entries.size > 1 && <select aria-label="选择课程资料" value={docId} onChange={event => setSelectedId(event.target.value)}>
      {[...entries].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
    </select>}
    <header className="source-heading">
      {tier && <span className="badge">{tierLabels[tier] ?? tier}</span>}
      {!showPdf && <h3>{entries.get(docId)}</h3>}
      {url && /^https?:\/\//i.test(url) && (nativeWindow ? <>
        <button className="button" onClick={() => {
          void navigator.clipboard.writeText(url).then(() => setCopyState('已复制来源链接'))
            .catch(() => setCopyState(url))
        }}><Copy/>复制来源链接</button>
        {copyState && <small role="status">{copyState}</small>}
      </> : <a href={url} target="_blank" rel="noreferrer">查看来源 <ExternalLink/></a>)}
    </header>
    {isPdf && chunks.length > 0 && <div className="inline-actions" aria-label="PDF 阅读方式" role="group">
      <button type="button" className="button" aria-pressed={showPdf} onClick={() => setTextDocId('')}>PDF 页面</button>
      <button type="button" className="button" aria-pressed={!showPdf} onClick={() => setTextDocId(docId)}>原文摘录</button>
    </div>}
    {showPdf ? <PdfVisionPane key={docId + ':' + (citedPage ?? 1)} docId={docId} initialPage={citedPage}
      onAskRegion={region => {
        const pageText = chunks.filter(chunk => chunk.page === region.page).map(chunk => chunk.text).join('\n').slice(0, 600)
        onAskRegion(region, pageText)
      }}/> : <>
      <div className="source-scroll" ref={scroller}>
        {chunks.map(chunk => <article key={chunk.anchor_id} aria-current={chunk.anchor_id === current?.anchor_id}
          className="excerpt">
          <div className="excerpt-label"><small>{chunk.page ? '第 ' + chunk.page + ' 页' : '课堂引用'}</small>
            <button className="icon-btn" title="追问这段原文" aria-label="追问这段原文" onClick={event => {
              const selection = window.getSelection()
              onAsk(selection?.anchorNode && event.currentTarget.closest('article')?.contains(selection.anchorNode)
                ? selection.toString().trim() || chunk.text : chunk.text)
            }}><MessageSquareText/></button></div>
          <p>{chunk.text}</p>
        </article>)}
      </div>
      <SelectionAskButton root={scroller} onAsk={onAsk}/>
    </>}
  </section>
}
