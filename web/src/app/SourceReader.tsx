import {Copy, ExternalLink, MessageSquareText} from 'lucide-react'
import {useEffect, useLayoutEffect, useRef, useState, type RefObject} from 'react'
import {createPortal} from 'react-dom'
import type {Source} from './protocol'
import {nativeWindow, type SourceDoc} from './connection'
import {PdfVisionPane, type PdfReadingPosition, type PdfRegionQuestion} from '../components/classroom/PdfVisionPane'

const tierLabels: Record<string, string> = {tier1:'Tier 1 · 用户资料', tier2:'Tier 2 · 教法知识库', tier3:'Tier 3 · 公网资料'}
const externalLabels: Record<string, string> = {arxiv:'arXiv', openalex:'OpenAlex', web:'公网资料'}
export type SourceReading = {
  docId?: string; manual: boolean; stageOpen: boolean; textDocs: Set<string>
  pdf: Map<string, PdfReadingPosition>; excerpts: Map<string, number>
}

function sourceLabel(tier?: string, url?: string, doc?: SourceDoc) {
  if (tier === 'tier1') return tierLabels.tier1
  const kind = doc?.source_kind ?? (url?.match(/^https?:\/\/([^/]+)/i)?.[1]?.toLowerCase().replace(/^www\./, '') ?? '')
  const external = externalLabels[kind] ?? ({'arxiv.org':'arXiv', 'openalex.org':'OpenAlex', 'api.openalex.org':'OpenAlex'} as Record<string, string>)[kind]
  if (external || tier === 'tier3' || (tier === 'tier2' && /^https?:\/\//i.test(url ?? ''))) {
    const form = doc?.source_path?.toLowerCase().endsWith('.pdf') ? ' · PDF 原文'
      : doc?.source_form === 'summary' ? ' · 摘要' : doc?.source_form === 'excerpt' ? ' · 网页摘录' : ''
    return `Tier 3 · ${external ?? '公网资料'}${form}`
  }
  return tier ? tierLabels[tier] ?? tier : ''
}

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

export function SourceReader({current, sources, docs, reading, onAsk, onAskRegion}: {
  current: Source | null; sources: Source[]; docs: SourceDoc[]; reading: SourceReading
  onAsk: (quote: string) => void
  onAskRegion: (region: PdfRegionQuestion, pageText: string) => void
}) {
  const [, refresh] = useState(0)
  const [copyState, setCopyState] = useState('')
  const scroller = useRef<HTMLDivElement>(null)
  const entries = new Map(docs.map(doc => [doc.doc_id, doc.title]))
  for (const source of sources) if (!entries.has(source.doc_id)) entries.set(source.doc_id, source.title || '课堂引用')
  const docId = reading.manual && reading.docId && entries.has(reading.docId)
    ? reading.docId : (current?.doc_id || entries.keys().next().value)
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
  const showPdf = isPdf && !!docId && !reading.textDocs.has(docId)
  const citedPage = current?.doc_id === docId
    ? current?.page ?? chunks.find(chunk => chunk.anchor_id === current?.anchor_id)?.page
    : undefined
  const label = sourceLabel(tier, url, activeDoc)
  const followedAnchor = reading.manual ? undefined : current?.anchor_id
  const savedPdf = docId ? reading.pdf.get(docId) : undefined
  const position = followedAnchor && savedPdf ? {...savedPdf, page:citedPage ?? 1, top:0, left:0} : savedPdf
  useLayoutEffect(() => { reading.docId = docId }, [reading, docId])
  useEffect(() => { setCopyState('') }, [url])
  useLayoutEffect(() => {
    if (showPdf || !docId) return
    const viewport = scroller.current?.closest('.drawer-content')
    if (!viewport) return
    const saved = reading.excerpts.get(docId)
    if (followedAnchor) scroller.current?.querySelector('[aria-current="true"]')?.scrollIntoView({block:'nearest'})
    else viewport.scrollTop = saved ?? 0
    const remember = () => reading.excerpts.set(docId, viewport.scrollTop)
    viewport.addEventListener('scroll', remember, {passive:true})
    return () => viewport.removeEventListener('scroll', remember)
  }, [docId, followedAnchor, reading, showPdf])

  function chooseDoc(id: string) {
    reading.docId = id
    reading.manual = true
    refresh(value => value + 1)
  }

  function showExcerpt(enabled: boolean) {
    if (!docId) return
    if (enabled) reading.textDocs.add(docId)
    else reading.textDocs.delete(docId)
    chooseDoc(docId)
  }

  if (!docId) return <p className="empty">这节课还没有引用。老师引用资料后，可以在这里跳到对应段落。</p>

  return <section className="source-reader" aria-label="原文资料">
    <div className="source-reader__controls">
      {entries.size > 1 && <select aria-label="选择课程资料" value={docId} onChange={event => chooseDoc(event.target.value)}>
        {[...entries].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select>}
      <header className="source-heading">
        {label && <span className="badge">{label}</span>}
        {!showPdf && <h3>{entries.get(docId)}</h3>}
        {reading.manual && current && <button type="button" className="button" onClick={() => {
          reading.manual = false
          refresh(value => value + 1)
        }}>跳到老师引用</button>}
        {url && /^https?:\/\//i.test(url) && (nativeWindow ? <>
          <button className="button" onClick={() => {
            void navigator.clipboard.writeText(url).then(() => setCopyState('已复制来源链接'))
              .catch(() => setCopyState(url))
          }}><Copy/>复制来源链接</button>
          {copyState && <small role="status">{copyState}</small>}
        </> : <a href={url} target="_blank" rel="noreferrer">查看来源 <ExternalLink/></a>)}
      </header>
      {isPdf && chunks.length > 0 && <div className="inline-actions" aria-label="PDF 阅读方式" role="group">
        <button type="button" className="button" aria-pressed={showPdf} onClick={() => showExcerpt(false)}>PDF 页面</button>
        <button type="button" className="button" aria-pressed={!showPdf} onClick={() => showExcerpt(true)}>原文摘录</button>
      </div>}
    </div>
    {showPdf ? <PdfVisionPane docId={docId} initialPage={citedPage} citationKey={followedAnchor}
      position={position} onReading={(next, moved) => {
        reading.pdf.set(docId, next)
        if (moved && !reading.manual) chooseDoc(docId)
      }}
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
