import type { SearchHit } from '../ports.ts'
import type { Citation, Context, Message, Profile } from './types.ts'
import { list } from './model.ts'

export const grounding = [
  '优先依据所给原始材料，网页只补缺。网页的 snippet、abstract 分别只是片段和摘要，不能据此宣称读了全文。',
  '各条资料以 ref 编号。区分来源陈述与自己的解释、例题或推算。资料不足时说清缺什么，不编造页码、链接或最新事实。',
  '若 references 中没有带 url 的资料，表示当前没有可引用的公开来源，不得声称已联网核实。',
].join('\n')

export function publicSources(hits: SearchHit[]) {
  return hits.filter(hit => /^https?:\/\//i.test(hit.url) && hit.excerpt.trim())
    .slice(0, 4)
}

// Search only a user-entered topic or explicit question, never model drafts,
// selected passages, attached pages, the profile, or previous turns.
export async function lookup(query: string, ctx: Context): Promise<SearchHit[]> {
  if (ctx.hits !== undefined) {
    const hits = publicSources(ctx.hits)
    ctx.onStatus?.(hits.length ? '使用已选的 ' + hits.length + ' 条公开资料。' : '本次没有可引用的公开资料。')
    return hits
  }
  const offline = /(?:不|别|禁止|无需|不用|不要)(?:再|去)?(?:联网|上网|搜索|检索)|离线|仅用(?:我|资料|原文)|\b(?:offline|without (?:the )?(?:web|internet)|do not search)\b/i
  const current = /联网|上网|搜索|检索|查(?:一?下|找|证)|最新|近期|刚发布|今年|今天|当前版本|实时|近[几两三\d]年|\b(?:latest|recent|today|current|search|look up|as of)\b/i
  if (ctx.search === false || offline.test(query) || !current.test(query)) return []
  if (query.length > 180 || /[\r\n]|(?:api[ _-]?key|token|密码|密钥)\s*[:=：]|sk-[a-z\d_-]{10,}|bearer\s+\S+|[\w.+-]+@[\w.-]+\.\w+/i.test(query)) {
    ctx.onStatus?.('未发送长文本或可能包含私人信息的检索词，请改用简短的公开关键词。')
    return []
  }
  ctx.onStatus?.('正在检索公开资料…')
  let hits: SearchHit[]
  try {
    hits = publicSources(await ctx.ports.search(query))
  } catch (error) {
    if (error instanceof Error && (error.name === 'AbortError' || /取消|cancelled|canceled/i.test(error.message))) throw error
    ctx.onStatus?.('公开检索失败，将用已有资料继续。')
    return []
  }
  ctx.onStatus?.(hits.length ? '找到 ' + hits.length + ' 条公开资料。' : '没有检索到可引用的公开资料。')
  return hits
}

function keywords(query: string) {
  const words = query.toLowerCase().match(/[\p{Script=Han}]+|[a-z0-9_]{2,}/gu) ?? []
  const terms = new Set<string>()
  for (const word of words) {
    if (/^[a-z0-9_]/.test(word)) terms.add(word)
    else for (let i = 1; i < word.length; i++) terms.add(word.slice(i - 1, i + 1))
  }
  return [...terms]
}

// Like projection.py, compare content words and adjacent Han characters.
// Require a whole term or two matching bigrams: "入门" and recency never count.
function topicWords(topic: string) {
  const clean = topic.normalize('NFKC').toLowerCase()
    .replace(/请带我读懂题意,学会独立解同类题。|请带我学懂所选材料最重要的一个难点。/g, ' ')
    .replace(/入门|基础|进阶|教程|课程|论文|深读|精读|实战|概论|从零|学习|了解|方法|如何|应用|介绍|练习|复习|初学者|零基础/g, ' ')
    .replace(/\b(?:a|an|and|for|from|in|of|on|the|to|with|how|basics?|course|intro|introduction|lesson|paper|tutorial|learn|learning|beginners?)\b/g, ' ')
  return keywords(clean).filter(term => !/^\d+$/.test(term))
}

export function lessonMemory(topic: string, profile: Profile, ctx?: Context) {
  const wanted = new Set(topicWords(topic))
  function relevance(candidate: string) {
    const words = topicWords(candidate)
    const shared = words.filter(term => wanted.has(term))
    if (shared.length >= 2 || (shared.length === 1 &&
      (words.length === 1 || wanted.size === 1 || /^[a-z]/.test(shared[0])))) return shared.length
    return 0
  }
  // A follow-up, a shared source page, or a previous teaching goal can link
  // lessons even when the two user-entered titles have no terms in common.
  const pages = new Set(ctx?.pages?.map(page => page.id + ':' + page.page))
  const history = new Map(ctx?.history?.filter(l => !l.input.temporary).map(l => [l.id, l]))
  const matches = profile.knowledge.slice().reverse().flatMap(item => {
    const {lessonId, topic, status, evidence} = item
    if (!evidence) return []
    const old = history.get(lessonId)
    const shared = old && pages.size && old.steps.some(step =>
      [step.anchor, ...step.citations].some(ref => ref?.id && pages.has(ref.id + ':' + ref.page)))
    const goals = old ? [old.title, old.objective, old.report?.nextTopic ?? '', ...old.stages.map(s => s.goal)] : []
    const concept = goals.map(text => ({text, score: relevance(text)})).sort((a,b) => b.score - a.score)[0]
    const score = Math.max(relevance(topic), concept?.score ?? 0)
    const link = old && ctx?.parentId === lessonId ? '续课' : shared ? '同一材料页' : concept?.score ? concept.text : ''
    if (!score && !link) return []
    const priority = (ctx?.parentId === lessonId ? 100 : shared ? 50 : 0) + score
    return [{priority, entry: {lessonId, topic, status, evidence, ...(link && {link})}}]
  })
  const recent = matches.sort((a,b) => b.priority - a.priority).slice(0, 6).map(item => item.entry)
  const ids = new Set(recent.map(item => item.lessonId))
  const insights = profile.insights.filter(item => ids.has(item.lessonId) || item.scope === 'preference')
    .slice(-5).map(({ note, lessonId, step }) => ({ note, lessonId, step }))
  const due = profile.reviews.filter(item => item.due <= Date.now() && (ids.has(item.lessonId) || relevance(item.topic)))
    .slice(0, 3).map(({ lessonId, topic }) => ({ lessonId, topic }))
  return { recent, insights, due }
}

// Side chat stays in its own thread. Reconnect older questions by meaning
// without replaying the full thread or writing these turns into the profile.
export function earlierQuestions(history: Message[], query: string) {
  const wanted = new Set(topicWords(query))
  const earlier = history.flatMap((message, index) => {
    if (message.role !== 'user') return []
    const score = topicWords(message.text).filter(word => wanted.has(word)).length
    return score || index === 0 ? [{index, score}] : []
  })
  return earlier.sort((a,b) => b.score - a.score).slice(0, 2).map(({index}) => ({
    message: index + 1, questionExcerpt: history[index].text.slice(0, 180),
    explanationExcerpt: history[index + 1]?.role === 'assistant' ? history[index + 1].text.slice(0, 240) : undefined,
  }))
}

type Ref = Omit<Citation, 'quote'> & { text: string; date?: string }

// PDF line breaks are frequently returned by the model as spaces. Match only
// whitespace runs; never substitute a character, number or missing word. Store
// the exact original slice, so tapping a citation highlights the real page.
function originalQuote(raw: string, candidate: string) {
  if (!candidate) return
  if (raw.includes(candidate)) return candidate
  const needle = candidate.replace(/\s+/g, ' ')
  const offsets: number[] = []
  let flat = ''
  for (const part of raw.matchAll(/\s+|\S/g)) {
    offsets.push(part.index)
    flat += part[0].trim() ? part[0] : ' '
  }
  const start = flat.indexOf(needle)
  if (start >= 0) return raw.slice(offsets[start], offsets[start + needle.length] ?? raw.length)
}

export function references(query: string, ctx: Context, hits: SearchHit[], selection?: string) {
  const terms = keywords(query)
  const explicitPage = query.match(/(?:第\s*(\d+)\s*页|\b(?:page|p\.?)\s*(\d+)\b)/i)
  const pageNumber = Number(explicitPage?.[1] ?? explicitPage?.[2])
  let candidates = (ctx.pages ?? []).filter(page => page.text.trim())
  const selected = ctx.selectedPage
  if (selected) {
    candidates = candidates.filter(page => page.id === selected.id && page.page === selected.page)
  } else if (selection) {
    const exact = candidates.filter(page => page.text.includes(selection))
    if (exact.length) candidates = exact
  }
  const ranked = candidates.map(page => {
    const text = page.text.toLowerCase()
    let score = page.page === pageNumber ? terms.length + 1 : 0
    let first = selection ? page.text.indexOf(selection) : -1
    for (const term of terms) {
      const index = text.indexOf(term)
      if (index < 0) continue
      if (first < 0) first = index
      score++
    }
    const from = Math.max(0, first - 350)
    return { score, position: Math.max(0, first - from), page: { ...page, text: page.text.slice(from, from + 1500) } }
  })
  ranked.sort((a, b) => b.score - a.score)
  const pages: Ref[] = ranked.slice(0, 4).map(entry => entry.page)
  // Keep original search results in the course. Only send one contiguous
  // passage per result; citations are validated against that passage.
  const online: Ref[] = hits.map(({ title, url, kind, excerpt, date }) => {
    const normalized = excerpt.toLowerCase()
    const first = terms.map(term => normalized.indexOf(term)).find(index => index >= 0) ?? 0
    const start = Math.max(0, first - 240)
    const text = excerpt.length > 1200 ? excerpt.slice(start, start + 1200) : excerpt
    return {title, url, kind: kind === 'full' && text !== excerpt ? 'snippet' : kind, text, date}
  })
  const all = pages.concat(online)
  const entries = all.map(({ title, page, text, url, kind, date }, index) => ({ ref: index + 1, title, page, text, url, kind, date }))
  return {
    entries,
    strongestOnly() {
      // Validation must use exactly the references actually sent.
      all.splice(1)
      entries.splice(1)
      return entries
    },
    localAnchor(): Citation | undefined {
      if (!ranked.length) return
      const { page: { id, title, page, text }, position } = ranked[0]
      // Keep one contiguous, searchable excerpt around the most relevant term.
      const start = Math.max(0, position - 36)
      const quote = Array.from(text.slice(start).trimStart()).slice(0, 100).join('').trimEnd()
      return quote ? { id, title, page, quote } : undefined
    },
    citations(value: unknown = []): Citation[] {
      return list(value, '引文').map(item => {
        const ref = typeof item.ref === 'number' ? all[item.ref - 1] : undefined
        const quote = ref && typeof item.quote === 'string' ? originalQuote(ref.text, item.quote.trim()) : undefined
        if (!ref || !quote) {
          throw Error('引文与本次提供的原文不符，未采用这批讲解。')
        }
        const { title, id, page, url, kind } = ref
        return { title, id, page, url, kind, quote }
      })
    },
  }
}
