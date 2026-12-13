import assert from 'node:assert/strict'
import test from 'node:test'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import Markdown from 'react-markdown'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import {literalPercentages} from '../src/math.ts'
import {calculate} from '../src/engine/calculator.ts'

test('本机数学只允许短算式和受限符号操作', () => {
  assert.equal(calculate('sqrt(16) + sin(pi/2)', 'value'), '5')
  assert.equal(calculate('2*x+x', 'simplify'), '3 * x')
  assert.equal(calculate('x^2', 'derivative'), '2 * x')
  assert.throws(() => calculate('evaluate(9)', 'value'))
  assert.throws(() => calculate('1+'.repeat(20) + '1', 'value'))
})

test('the rendered percentage and following numbers survive KaTeX in both display and inline math', () => {
  const text = '$$\n利润率=m/(c+v)=20/100=20%\n$$\n\n$33% + 4\\% = 37%$\n\n\`10% off\`'
  const html = renderToStaticMarkup(createElement(Markdown, {
    remarkPlugins:[remarkMath], rehypePlugins:[literalPercentages,[rehypeKatex, {strict:false}]],
  },text))
  const visible = html.replace(/<math[\s\S]*?<\/math>/g,'').replace(/<[^>]*>/g,'').replace(/\s+/g,'')
  assert.match(visible,/20%/)
  assert.match(visible,/33%\+4%=37%/)
  assert.match(visible,/10%off/)
  assert.doesNotMatch(html,/katex-error/)
})
