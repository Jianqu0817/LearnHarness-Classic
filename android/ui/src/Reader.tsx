import {useEffect, useLayoutEffect, useRef, useState} from 'react'
import {
  ArrowLeft, ArrowRight, BookOpen, Check, ChevronDown, ChevronLeft, ChevronRight, FileText,
  Highlighter, Image as ImageIcon, LockKeyhole, MessageCircleQuestion, Minus, PencilLine, Plus, ScanText,
} from 'lucide-react'
import {Bar, Button, Confirm, Segmented, useExcerpt, useSchool} from './components.tsx'
import {keyFor, type Material, type Position} from './library.ts'
import {previewURL} from './phone.ts'
import './styles/reader.css'

const views = [
  {value: 'text', label: <><FileText size={16}/>看文字</>},
  {value: 'image', label: <><ImageIcon size={16}/>看原页</>},
] as const

function Highlight({text, quote}: {text: string; quote?: string}) {
  const at = quote ? text.indexOf(quote) : -1
  if (!quote || at < 0) return <>{text}</>
  return <>{text.slice(0, at)}<mark>{quote}</mark>{text.slice(at + quote.length)}</>
}

function ImageTool({file, page, preview, note, partial}: {
  file: Material; page: number; preview: boolean; note: string; partial?: string
}) {
  const app = useSchool()
  const {config, busy} = app.state
  const [replace, setReplace] = useState(false)
  const key = keyFor(file.id, page)
  const model = config?.vision || config?.model || '视觉模型'
  return <section className="reader-vision glass stack tight">
    {preview && <>
      <Button disabled={!!busy} onClick={() => {
        if (note || partial) setReplace(true)
        else void app.recognize(file, page)
      }}><ScanText size={19}/>用视觉模型读图</Button>
      <details>
        <summary><span className="ellipsis">发送本页至 {model}</span> · 可能计费 <ChevronDown size={15}/></summary>
        <p className="sub">本页图片将发往 {config?.baseUrl || '你配置的服务'}，使用 {model} 识别。也可以直接在本机补录。</p>
      </details>
    </>}
    {partial !== undefined && <div className="reader-draft stack tight">
      <b>{busy ? '识图中' : '识图未完成'} · 尚未用作材料</b>
      {partial && <p className="pre">{partial}</p>}
      {!busy && <div className="line">
        <Button className="small light" onClick={() => app.discardImageDraft(key)}>丢弃片段</Button>
        {partial && <Button className="small" onClick={() => {
          app.note(file.id, page, [note, partial].filter(Boolean).join('\n'))
          app.discardImageDraft(key)
        }}>添加到补写区</Button>}
      </div>}
    </div>}
    {replace && <Confirm danger title={note ? '替换补录文字？' : '重新读图？'} label="读图" close={() => setReplace(false)}
      onConfirm={() => {setReplace(false); void app.recognize(file, page)}}>
      {partial && '重新读图会丢弃未完成的片段。'}{note && '识别完成后会替换本页的补录文字。'}
    </Confirm>}
  </section>
}

export function Reader({file}: {file: Material}) {
  const app = useSchool()
  const course = app.current
  const {page, view, zoom} = app.position(file)
  const range = (course ?? app.data.draft).attachments.find(item => item.id === file.id)
  const allowed = range ? page >= range.from && page <= range.to : !course
  const canAsk = allowed && !!course?.lesson?.steps.length
  const busy = !!app.state.busy
  const isPhoto = file.kind === 'image'
  const seeImage = isPhoto || view === 'image'
  const key = keyFor(file.id, page)
  const note = app.data.notes[key] ?? ''
  const partial = app.data.imageDrafts?.[key]
  const scroll = useRef<HTMLElement>(null)
  const picture = useRef<HTMLDivElement>(null)
  const source = useRef<HTMLDivElement>(null)
  const editor = useRef<HTMLTextAreaElement>(null)
  const selection = useExcerpt(source, key + view)
  const [loaded, setLoaded] = useState<{key: string; text: string; error?: string}>()
  const [number, setNumber] = useState(String(page))
  const [badImage, setBadImage] = useState('')
  const [citationPage] = useState(page)
  const quote = citationPage === page ? app.route.quote : undefined
  const pageReady = loaded?.key === key
  const text = pageReady ? loaded.text : ''
  const hasNote = !!note.trim()
  const noteQuote = quote && note.includes(quote) ? quote : undefined
  const originalQuote = !noteQuote && quote && text.includes(quote) ? quote : undefined
  const showImageTool = seeImage && badImage !== key

  useEffect(() => {
    let live = true
    setNumber(String(page))
    if (isPhoto) setLoaded({key, text: ''})
    else app.classroom.pageText(file.id, page).then(
      text => { if (live) setLoaded({key, text}) },
      error => { if (live) setLoaded({key, text: '', error: error.message}) },
    )
    return () => { live = false }
  }, [app, file.id, isPhoto, page, key])

  // A new citation starts at offset 0. On return from a side thread keep the reader's own position.
  function restorePosition() {
    const main = scroll.current
    if (!main) return
    const last = app.position(file)
    picture.current?.scrollTo(last.imageLeft ?? 0, last.imageTop ?? 0)
    const mark = main.querySelector('mark')
    main.scrollTop = last.offset
    if (!mark || last.offset) return
    const rect = mark.getBoundingClientRect()
    const top = rect.top - main.getBoundingClientRect().top
    if (top + rect.height > main.clientHeight - 32) {
      main.scrollTop = top - Math.max(0, (main.clientHeight - rect.height) / 2)
    }
  }
  useLayoutEffect(() => {
    if (pageReady && !showImageTool) restorePosition()
  }, [key, pageReady, view, showImageTool])

  function switchView(next: Position['view']) {
    if (next !== view) app.move(file, {view: next, offset: 0})
  }
  function turn(next: number) {
    if (busy) return
    if (!Number.isInteger(next) || next < 1 || next > file.pages) {
      setNumber(String(page))
      app.notice('页码范围是 1–' + file.pages)
      return
    }
    if (next !== page) app.move(file, {page: next, offset: 0, imageTop: 0, imageLeft: 0})
  }
  function readerAction() {
    if (!course || !canAsk) {
      return <Button className="grow" haptic="light" onClick={() => app.back()}><ArrowLeft size={17}/>返回</Button>
    }
    if (seeImage && !isPhoto && !hasNote) {
      return <Button className="grow" haptic="light" onClick={() => switchView('text')}><FileText size={17}/>切到文字摘录</Button>
    }
    if (!hasNote && (isPhoto || (pageReady && !text.trim()))) {
      return <Button className="grow" disabled={busy} haptic="light" onClick={() => editor.current?.focus()}><PencilLine size={17}/>补录后摘录</Button>
    }
    return <Button className={'grow ' + (selection ? 'primary reader-picked' : 'secondary')} haptic="medium"
      onPointerDown={e => e.preventDefault()} onClick={() => {
        if (!selection) app.notice('长按选择一段原文，再点「摘录追问」。')
        else app.classroom.openSide(course, selection, {id: file.id, page})
      }}><MessageCircleQuestion size={18}/>摘录追问</Button>
  }

  return <section className="screen reader">
    <Bar title={file.title}>
      {!course && <Button className="small" haptic="light" onClick={() => {
        app.attach(file)
        app.tab('learn')
      }}>{range ? '回到开课' : '加入本课'}<ArrowRight size={15}/></Button>}
    </Bar>
    <div className="reader-controls glass">
      {file.kind === 'pdf' ?
        <Segmented id="reader-seg" label="阅读模式" value={view} options={views} onChange={switchView}/> :
        <span className="reader-type">{isPhoto ? <><ImageIcon size={18}/>照片预览</> : <><FileText size={18}/>本机文本</>}</span>}
      <div className="reader-zoom">
        <Button className="icon" aria-label="缩小" disabled={zoom <= 1} haptic="light"
          onClick={() => app.move(file, {zoom: Math.max(1, zoom - .25)})}><Minus size={18}/></Button>
        <output>{Math.round(zoom * 100)}%</output>
        <Button className="icon" aria-label="放大" disabled={zoom >= 3} haptic="light"
          onClick={() => app.move(file, {zoom: Math.min(3, zoom + .25)})}><Plus size={18}/></Button>
      </div>
    </div>
    {!allowed && <span className="reader-limit pill warning" role="status"><LockKeyhole size={14}/>不在本课授权范围</span>}
    <main className="scroll reader-pages" ref={scroll} key={key + view} onScroll={e => {
      if (pageReady || seeImage) app.move(file, {offset: e.currentTarget.scrollTop})
    }}>
      {seeImage && (badImage === key ? <p className="card sub">本机无法预览这一页。</p> :
        <div className="image-frame paper" ref={picture} onScroll={e => app.move(file, {
          imageLeft: e.currentTarget.scrollLeft, imageTop: e.currentTarget.scrollTop,
        })}>
          <img className="full-page" alt={file.title + ' 第 ' + page + ' 页'} style={{width: zoom * 100 + '%'}}
            src={previewURL(file.id, page)} onLoad={restorePosition} onError={() => setBadImage(key)}/>
        </div>)}
      {!seeImage && !pageReady && <p className="card sub" role="status">正在本机提取文字…</p>}
      {!seeImage && pageReady && !text.trim() && <div className="paper empty">
        <ScanText size={32}/><h3>{loaded.error || '本页没有可提取的文字'}</h3>
        {file.kind === 'pdf' && <Button className="small" haptic="light" onClick={() => switchView('image')}>查看原页</Button>}
      </div>}
      <div ref={source} className="reader-sources">
        {!seeImage && !!text.trim() && <article className="reader-page paper">
          <div className="reader-folio">
            <BookOpen size={16}/>第 {page} 页<i/>
            {originalQuote ?
              <span className="pill warning"><Highlighter size={14}/>课堂引文</span> :
              canAsk && <span>长按文字摘录</span>}
          </div>
          <div className="original selectable" style={{fontSize: zoom + 'rem'}} data-heading={/^[^\r\n]{1,18}\r?\n\r?\n/.test(text)}>
            <Highlight text={text} quote={originalQuote}/>
          </div>
        </article>}
        {hasNote && <article className="reader-page paper">
          <div className="reader-folio"><PencilLine size={16}/>本机补录<i/><span className="pill">本页优先使用</span></div>
          <div className="original selectable" style={{fontSize: zoom + 'rem'}}><Highlight text={note} quote={noteQuote}/></div>
        </article>}
      </div>
      {allowed && <>
        {(showImageTool || partial !== undefined) && <ImageTool file={file} page={page} preview={showImageTool}
          note={note} partial={partial}/>}
        <section className="reader-editor card stack tight">
          <div className="line">
            <h4 className="grow"><PencilLine size={17}/>本机补录文字</h4>
            <span className="pill"><Check size={14}/>本页优先使用</span>
          </div>
          <textarea rows={4} ref={editor} aria-label="补写或修正本页文字" value={note} placeholder="粘贴或手动输入本页内容，修正错字或公式。"
            disabled={busy} onChange={e => app.note(file.id, page, e.target.value)}/>
          {note && <Button className="primary" haptic="light" onClick={() => app.back()}>保存并返回 <ArrowRight size={17}/></Button>}
        </section>
      </>}
    </main>
    <footer className="dock reader-nav">
      {file.pages > 1 && <div className="reader-pager">
        <Button className="icon" aria-label="上一页" disabled={page === 1 || busy} haptic="light" onClick={() => turn(page - 1)}><ChevronLeft size={20}/></Button>
        <form noValidate onSubmit={e => {
          e.preventDefault()
          turn(Number(number))
          ;(document.activeElement as HTMLElement)?.blur()
        }}>
          <input aria-label="页码" type="number" inputMode="numeric" enterKeyHint="go" min={1} max={file.pages}
            value={number} disabled={busy} onChange={e => setNumber(e.target.value)} onFocus={e => e.target.select()}
            onBlur={() => setNumber(String(app.position(file).page))}/>
          <span>/ {file.pages}</span>
        </form>
        <Button className="icon" aria-label="下一页" disabled={page === file.pages || busy} haptic="light"
          onClick={() => turn(page + 1)}><ChevronRight size={20}/></Button>
      </div>}
      {readerAction()}
    </footer>
  </section>
}
