import type { Attempt, Evidence, Lesson, Message, Step } from './types.ts'

// P2, as in src/harness/gates.py. Only explicit answer events are candidates.
// Normalization is used to *exclude* copies, never to create an evidence quote.
function compact(text: string) {
  return text.normalize('NFKC').toLowerCase().replace(/[\s\p{P}\p{Z}]/gu, '')
}

export function repeatsTeacher(text: string, pages: Step[]) {
  const value = compact(text)
  return pages.some(page => {
    const shown = [page.question, page.say, page.anchor?.quote, ...page.board.map(block => block.text), ...page.citations.map(c => c.quote)]
    return shown.some(part => {
      if (!part) return false
      const original = compact(part)
      return value === original || (value.length >= 8 && original.includes(value))
    })
  })
}

function questionOrClaim(text: string) {
  const value = compact(text)
  if (!value || /[?？]\s*$/.test(text)) return true
  if (/^(?:请问|能否|为什么|怎么|如何|请你?解释|能不能|可以讲|我想问|告诉我|直接给|给我答案)|(?:吗|怎么做|再讲一遍|下一题|继续吧)$/.test(value)) return true
  if (/^(why|how|what|could you|can you|please explain|tell me|show me)\b/i.test(text)) return true
  if (/^(?:我|现在|这[个道部分题])*.{0,8}(?:已经|完全|都|听|看|学)?(?:懂了|明白了|掌握了|学会了|理解了|知道了)(?:这[些个道题内容知识点]*|全部内容|不用再讲了|请?继续|谢谢)*$/.test(value)) return true
  const chinese = /^(?:嗯|啊|哦|好[的了]?|可以|行|是的?|对|没问题|太简单了|我|都|这[个道题]*|真的|完全|已经|大概|差不多|基本上?|全[部]?|听|看|懂[了啦]?|明白了?|理解了?|知道了?|学会了?|会了?|不会|不知道|不懂|掌握了?|没懂|谢谢|继续|下一个)+$/
  const english = /^(?:ok(?:ay)?|yes|sure|i|ve|it|got|understand|understood|now|thanks|next|please|totally|completely|moveon)+$/
  return chinese.test(value) || english.test(value)
}

export function isAttempt(answer: string, lesson: Lesson, sideMessages: Message[] = []) {
  if (questionOrClaim(answer)) return false
  if (repeatsTeacher(answer, lesson.steps)) return false
  const value = compact(answer)
  if (value.length >= 8 && sideMessages.some(message => compact(message.text).includes(value))) return false
  return !lesson.attempts.some(attempt => compact(attempt.text) === value)
}

export function findEvidence(lesson: Lesson, step: unknown, quote: unknown): (Evidence & { attempt: Attempt }) | undefined {
  if (typeof step !== 'number' || typeof quote !== 'string') return
  const fragment = quote.trim()
  if ([...fragment].length < 8 || questionOrClaim(fragment)) return
  const attempt = lesson.attempts.find(item => item.step === step && item.text.includes(fragment))
  if (!attempt || attempt.result === 'non_answer' || questionOrClaim(attempt.text)) return
  if (repeatsTeacher(fragment, lesson.steps.slice(0, step + 1))) return
  return { step, quote: fragment, attempt }
}

export function independentTransfer(lesson: Lesson, attempt: Attempt) {
  const page = lesson.steps[attempt.step]
  if (!page.question || lesson.stages[page.stage].kind !== 'transfer') return false
  if (page.mathHelp || attempt.hint || attempt.result !== 'correct') return false
  const before = lesson.steps.slice(0, attempt.step)
  if (repeatsTeacher(page.question, before) || repeatsTeacher(attempt.text, [...before, page])) return false
  return !lesson.attempts.some(previous => previous.step < attempt.step && compact(previous.text) === compact(attempt.text))
}
