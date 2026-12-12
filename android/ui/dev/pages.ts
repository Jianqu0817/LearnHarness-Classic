import type {Material} from '../src/library.ts'

// Both the extracted text and the Vite-only /media image come from this same handout.
export const passage = '利润率把剩余价值同全部预付资本相比较。'
const pages = [
  ['一家小工厂的账本',
    '把一个生产周期简化成三笔金额。原料和设备预付 80 元，工资预付 20 元，生产结束后产生 20 元剩余价值。',
    '有人说这里的比率是 100%，另一个人却说只有 20%。他们读的是同一本账，两种说法可以同时成立吗？'],
  ['分母决定比较的对象',
    '剩余价值率把剩余价值同可变资本相比较。在这个例子里，可变资本是预付的工资。',
    passage + '也就是说，除了工资，还要把设备与原料的预付额算进去。',
    '两种比率的分子都是 20 元。换了分母，百分数变了，账本上的金额却一分也没变。'],
  ['只改一笔数字',
    '如果原料和设备的预付额从 80 元增至 180 元，工资和剩余价值都保持原数，两种比率各会怎样变化？',
    '先圈出发生变化的那笔金额，再看它会出现在哪一个分母里。最后用算式检验你的猜想。'],
]

export const handout: Material = {
  id: '89dad5fd-19b1-4c26-9040-cad49433cb3d', title: '两种比率 · 随堂讲义.pdf',
  kind: 'pdf', pages: pages.length, size: 82560,
}

export function pageText(id: string, page: number) {
  if (id === handout.id) return pages[page - 1]?.join('\n\n')
}

export function previewPage(id: string, page: number) {
  if (id !== handout.id || !pages[page - 1]) return
  const [heading, ...paragraphs] = pages[page - 1]
  let y = 226
  const body = paragraphs.map(paragraph => {
    y += 32
    return paragraph.match(/.{1,20}[，。？！、]?/gu)!.map(line => {
      y += 49
      return `<text x="72" y="${y}">${line}</text>`
    }).join('')
  }).join('')
  return `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="1060" viewBox="0 0 800 1060">
    <rect width="800" height="1060" fill="#fffefa"/>
    <g font-family="sans-serif" fill="#245b74" font-size="24">
      <text x="72" y="89">随堂讲义　/　政治经济学</text>
      <path d="M72 120H728M72 948H728" stroke="#a7bcc6" stroke-width="2"/>
      <text x="72" y="1008">LearnHarness　·　示例材料</text>
      <text x="728" y="1008" text-anchor="end">${page} / ${pages.length}</text>
    </g>
    <g font-family="serif" fill="#182c3b" font-size="30">
      <text x="72" y="204" font-weight="bold" font-size="46">${heading}</text>
      ${body}
    </g>
  </svg>`
}
