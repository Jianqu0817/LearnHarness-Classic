import {useLayoutEffect, useRef, useState} from 'react'
import {ArrowLeftRight, ArrowUpRight, Bookmark, Check, CircleHelp, Globe2, Lightbulb, RotateCcw} from 'lucide-react'
import type {Attempt, Citation, Step} from '../engine/index.ts'
import {Button, CodeBlock, Rich, useSchool} from '../components.tsx'

function Formula({text}: {text: string}) {
  const root = useRef<HTMLDivElement>(null)
  const [wide, setWide] = useState(false)
  const [equation, note] = text.replace(/^\$+|\$+$/g, '').split(/(?=（[^（）]*[\u4e00-\u9fff][^（）]*）$)/)
  useLayoutEffect(() => {
    const wrapper = root.current!
    const display = wrapper.querySelector<HTMLElement>('.katex-display')
    const math = display?.querySelector<HTMLElement>('.katex')
    if (!display || !math) return
    const edges = () => {
      wrapper.classList.toggle('has-right', display.scrollLeft + display.clientWidth < display.scrollWidth - 1)
      wrapper.classList.toggle('has-left', display.scrollLeft > 1)
    }
    const fit = () => {
      if (!wrapper.isConnected || !display.clientWidth) return
      display.style.fontSize = ''
      const ratio = (display.clientWidth - 5) / math.scrollWidth
      if (ratio < 1) display.style.fontSize = Math.max(.83, ratio) + 'em'
      setWide(display.scrollWidth > display.clientWidth + 1)
      edges()
    }
    const observer = new ResizeObserver(fit)
    observer.observe(wrapper)
    display.addEventListener('scroll', edges, {passive: true})
    void document.fonts.ready.then(fit)
    return () => {
      observer.disconnect()
      display.removeEventListener('scroll', edges)
    }
  }, [text])
  return <div className="block formula">
    <div className="equation" ref={root}><Rich text={'$$\n' + equation + '\n$$'}/></div>
    {wide && <span className="formula-swipe"><ArrowLeftRight size={13}/>左右滑动</span>}
    {note && <div className="formula-note"><Rich text={note}/></div>}
  </div>
}

function SourceCard({cite, courseId, anchor}: {cite: Citation; courseId: string; anchor?: boolean}) {
  const app = useSchool()
  const file = cite.id ? app.file(cite.id) : undefined
  const kind = file ? anchor ? '本课原文 · 本机定位' : file.kind === 'pdf' ? 'PDF 摘录 · 公式请核对原页' : '材料摘录'
    : cite.kind === 'abstract' ? '论文摘要' : cite.kind === 'full' ? '网页正文' : '网页片段'
  const open = () => {
    if (file) app.openFile(file, courseId, cite.page, cite.quote)
    else if (cite.url) void app.phone('open', {url: cite.url}).catch(error => app.fail(error))
  }
  return <Button className="board-ref glass" onClick={open} disabled={!file && !cite.url}>
    <span className="line">
      {file ? <Bookmark size={16}/> : <Globe2 size={16}/>}
      <span className="grow">{kind}{cite.page ? ' · 第 ' + cite.page + ' 页' : ''}</span>
      <ArrowUpRight size={17}/>
    </span>
    {cite.quote && <span className="ref-excerpt">{cite.quote}</span>}
    <span className="ref-title">{cite.title || file?.title}</span>
  </Button>
}

function Question({text}: {text: string}) {
  return <div className="question">
    <h4><CircleHelp size={18}/>试试看</h4>
    <Rich text={text}/>
  </div>
}

export function AnswerReceipt({attempt}: {attempt: Attempt}) {
  const passed = attempt.result === 'correct'
  const retry = attempt.result === 'retry'
  return <div className="answer-log">
    <div className="line">
      <b>我的回答</b>
      <span className={'pill ' + (passed ? 'success' : retry ? 'warning' : 'neutral')}>
        {passed ? <><Check size={14}/>通过</> : retry ? <><RotateCcw size={13}/>再试一次</> : '未计作答'}
      </span>
    </div>
    <p className="pre">{attempt.text}</p>
  </div>
}

export function Board({courseId, step, hideQuestion}: {courseId: string; step: Step; hideQuestion?: boolean}) {
  return <>
    <h2>{step.title}</h2>
    {step.anchor?.id && <SourceCard cite={step.anchor} courseId={courseId} anchor/>}
    {step.board.map((item, i) => {
      if (item.kind === 'formula') return <Formula key={i} text={item.text}/>
      if (item.kind === 'code') return <CodeBlock key={i} text={item.text}/>
      return <div className={'block ' + item.kind} key={i}>
        {item.kind === 'example' && <h4><Lightbulb size={16}/>例子</h4>}
        <Rich text={item.text}/>
      </div>
    })}
    {step.citations.map((cite, i) => <SourceCard key={i} cite={cite} courseId={courseId}/>)}
    {!hideQuestion && step.question && <Question text={step.question}/>}
    {step.mathHelp && <small>本题使用过本机计算工具</small>}
  </>
}
