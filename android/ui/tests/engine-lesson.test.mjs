import { test } from 'node:test'
import assert from 'node:assert/strict'
import {contextCeiling, tokenBudget} from '../src/engine/model.ts'
import {
  plan, teach, assess, emptyProfile, applyReport, review, chat, describeImage,
} from '../src/engine/index.ts'

const topic = '用等差数列计算总量'
const goals = {
  title: '从台阶到座位', objective: '能从首尾项和项数计算总量。',
  example: { title: '配对', goal: '发现首尾和相同', check: '能解释配对', card: 'MS_024' },
  practice: { title: '求和', goal: '用配对法求和', check: '算对总数', card: 'MS_030' },
  transfer: { title: '座位', goal: '从情境中找规律', check: '说明为什么可配对', card: 'MS_063' },
}
const transfer = '礼堂总共十排座位，首排 12 个，之后每排多 2 个，共有多少？说明理由。'
const solution = '最后一排有30个，首尾相加每对42个，共5对，所以有210个。'
const citation = { ref: 1, quote: '配对后每一组的和相等' }
function batch(question, title = '配对思路', citations = []) {
  return {
    pages: [{
      title, say: '先看首尾两项。', mood: 'point_board',
      board: [{ kind: 'formula', text: String.raw`\frac{n(a_1+a_n)}{2}` }], citations,
    }],
    question,
  }
}
const correct = { ...batch('', '结果验证'), result: 'correct' }
const evaluation = {
  summary: '你找出了配对规律。下一次试试项数为奇数时的情况。',
  decision: 'independent_transfer', support: 'none', reason: '能解释首尾项关系。', step: 4, quote: solution,
  solo: '关联', icap: '生成', friction: '', nextTopic: '奇数项的配对方法',
  insight: { step: 4, quote: solution, note: '先求末项，再确定每对的和。' },
  review: { front: '首项为 1、公差 2，共 5 项，如何求和？', back: '末项 9，平均数 5，和为 25。' },
}

function simulate(...outputs) {
  const requests = []
  const searches = []
  const ports = {
    async complete(request) {
      requests.push(request)
      const output = outputs.shift()
      assert.ok(output, 'unexpected extra request')
      return request.tool ? { text: '', call: { name: request.tool.name, args: output } } : { text: output }
    },
    async search(query) {
      searches.push(query)
      return [{ title: '新例子', url: 'https://example.org', excerpt: '计算示范', kind: 'snippet' }]
    },
  }
  return { requests, searches, ports, profile: emptyProfile() }
}

test('按可用窗口精简远端资料，保留原始记录；评课超限时不裁证据、不发请求', async () => {
  assert.equal(contextCeiling, 500_000)
  const ctx = simulate(goals, goals)
  const excerpt = '此前无关。'.repeat(320) + '等差数列按首尾配对。' + '后续推导。'.repeat(120)
  ctx.hits = Array.from({length: 4}, (_, i) => ({title: '来源', url: 'https://example.org/' + i, excerpt, kind: 'full'}))
  const long = await plan({topic}, ctx)
  assert.equal(long.sources[0].excerpt, excerpt)
  assert.match(ctx.requests[0].messages[0].text, /按首尾配对/)
  ctx.ports.contextTokens = tokenBudget(ctx.requests[0]) - 1000
  let compacted = false
  ctx.ports.onCompact = () => { compacted = true }
  await plan({topic}, ctx)
  assert.ok(compacted)
  assert.equal(JSON.parse(ctx.requests[1].messages[0].text).references.length, 1)
  assert.ok(tokenBudget(ctx.requests[1]) <= ctx.ports.contextTokens)
  const {lesson} = await toTransfer()
  ctx.ports.contextTokens = 2100
  await assert.rejects(assess(lesson, ctx), /完整评课证据/)
  assert.equal(ctx.requests.length, 2)
})

test('旧课可按阶段概念召回，临时课不读取；使用计算辅助不能变成独立迁移', async () => {
  const {lesson, ctx} = await toTransfer()
  assert.equal(JSON.parse(ctx.requests.at(-1).messages[0].text).teachingNotes[0].step, 0)
  const submitted = await teach(lesson, {type:'answer', text:solution}, simulate(correct))
  const rated = await assess(submitted, simulate(evaluation))
  const next = simulate(goals, goals)
  next.profile = applyReport(emptyProfile(), rated)
  next.history = [rated]
  await plan({topic:'为什么首尾和相同？'}, next)
  assert.equal(JSON.parse(next.requests[0].messages[0].text).memory.recent[0].evidence.quote, solution)
  await plan({topic:'为什么首尾和相同？', temporary:true}, next)
  assert.equal(JSON.parse(next.requests[1].messages[0].text).memory, undefined)
  lesson.steps.at(-1).mathHelp = true
  const assisted = await teach(lesson, {type:'answer', text:solution}, simulate({...correct, question:'不同条件的新题'}))
  assert.equal(assisted.phase, 'answer')
  assert.equal((await assess(assisted, simulate(evaluation))).report.status, 'tentative')
})

async function toTransfer(options = {}, input = {}) {
  const ctx = simulate(
    goals, batch('首尾两项为什么能配成一组？'), correct,
    batch('从1加到10，怎样算？'), correct, batch(transfer),
  )
  Object.assign(ctx, options)
  let lesson = await plan({ topic, ...input }, ctx)
  assert.equal(lesson.phase, 'next')
  for (const text of ['前面每次增加的量正好抵消后面减少的量。', '首尾和是11，配成五对，和为55。']) {
    lesson = await teach(lesson, { type: 'next' }, ctx)
    assert.equal(lesson.phase, 'answer')
    lesson = await teach(lesson, { type: 'answer', text }, ctx)
    assert.equal(lesson.phase, 'next')
  }
  return { lesson: await teach(lesson, { type: 'next' }, ctx), ctx }
}

test('三段短课：序列化续课、独立迁移、隔离评估，按 1/3/7/21 天复习', async () => {
  const { lesson, ctx } = await toTransfer({ persona: '用橘子举例' })
  assert.equal(ctx.requests[0].tool.name, 'design_lesson')
  assert.deepEqual(ctx.searches, [])
  assert.match(ctx.requests[1].messages[0].text, /用橘子举例/)
  assert.match(ctx.requests[1].system, /小步呈现与步内即时练习/)
  assert.doesNotMatch(ctx.requests[1].system, /ICAP 四档判定标尺/)
  const resumed = JSON.parse(JSON.stringify(lesson))
  const post = simulate(correct, evaluation)
  post.persona = '新口吻：像电台主持人'
  const finished = await teach(resumed, { type: 'answer', text: solution }, post)
  assert.equal(post.requests.length, 1)
  assert.match(post.requests[0].messages[0].text, /新口吻/)
  assert.doesNotMatch(post.requests[0].messages[0].text, /用橘子举例/)
  assert.equal(finished.phase, 'assess')
  assert.deepEqual(resumed, lesson)
  const result = await assess(finished, post)
  assert.equal(result.phase, 'done')
  assert.equal(result.report.status, 'mastered')
  assert.deepEqual(result.report.evidence, { step: 4, quote: solution })
  const assessor = post.requests.at(-1)
  assert.equal(assessor.slot, 'strong')
  assert.equal(assessor.messages.length, 1)
  assert.doesNotMatch(JSON.stringify(assessor.messages), /新口吻|用橘子举例|correct|MS_024|design_lesson|teach_pages/)
  const profile = applyReport(ctx.profile, result, 0)
  assert.equal(profile.insights[0].quote, solution)
  assert.equal(applyReport(profile, result), profile)
  const day = 86400000
  let card = profile.reviews[0]
  assert.equal(card.due, day)
  for (const days of [3, 7, 21, 21]) {
    card = review(card, true, 0)
    assert.equal(card.due, days * day)
  }
  assert.equal(review(card, false, 0).due, day)
})

test('真实评课缺少复习字段时保留独立结论，回顾已核实的原题；无证据只能回看板书', async () => {
  const {lesson} = await toTransfer()
  const ctx = simulate({...evaluation,review:undefined}, {...evaluation,review:undefined})
  const submitted = await teach(lesson,{type:'answer',text:solution},simulate(correct))
  const passed = await assess(submitted,ctx)
  assert.equal(passed.report.status, 'mastered')
  assert.deepEqual(passed.report.review,{origin:'answer',front:transfer,back:solution})
  const blank = await assess(lesson, ctx)
  assert.equal(blank.report.status,'tentative')
  assert.equal(blank.report.review.origin,'board')
  assert.equal(ctx.requests.length,2)
})

test('原题、提问、自报理解都不能放行；老师不能绕过状态机，略过不记分', async () => {
  let { lesson } = await toTransfer()
  for (const text of [transfer, '这个问题应该怎么做呢？', '我已经完全听懂了', '我真的已经掌握了这些知识点', 'I got it, thanks!']) {
    const ctx = simulate({ ...batch('请换一个数再试。'), result: 'correct' })
    lesson = await teach(lesson, { type: 'answer', text }, ctx)
    assert.equal(lesson.phase, 'answer')
    assert.equal(lesson.attempts.at(-1).result, 'non_answer')
    assert.equal(lesson.hint, 0)
  }
  await assert.rejects(teach(lesson, { type: 'next' }, simulate()), /课堂进度/)
  lesson = await teach(lesson, { type: 'skip' }, simulate())
  const result = await assess(lesson, simulate({ ...evaluation, quote: transfer }))
  assert.equal(result.report.status, 'tentative')
  assert.equal(result.report.evidence, undefined)
})

test('声称懂了再答对一次，教师不能把翻过的两道题说成两次成功', async () => {
  const feedback = {...batch('', '为什么这算真懂'), result:'correct'}
  feedback.pages[0].say = '两道变式题的数字不同，你都能稳定对准分母，说明这不是背答案。'
  const ctx = simulate(goals,batch('第一次提问'),batch('换一道题'),feedback)
  let lesson = await plan({topic:'计算比率'},ctx)
  for (const action of [{type:'next'}, {type:'answer',text:'懂了'}, {type:'answer',text:'分母只算支付工资的那一部分。'}]) {
    lesson = await teach(lesson,action,ctx)
  }
  assert.equal(lesson.steps.at(-1).say, '本课已作答 1 次，答对 1 次。')
  assert.doesNotMatch(lesson.steps.at(-1).title, /真懂/)
  assert.equal(lesson.attempts[0].result, 'non_answer')
})

test('四级提示保留支援记录；提示后复述、伪造引文和旧题不能变成独立迁移', async () => {
  let { lesson } = await toTransfer()
  const direct = await teach(lesson, { type: 'answer', text: solution }, simulate(correct))
  const invalid = await assess(direct, simulate({ ...evaluation, quote: solution + '伪造' }))
  assert.equal(invalid.report.status, 'tentative')
  assert.equal(invalid.report.evidence, undefined)
  const old = await assess(direct, simulate({ ...evaluation, step: 2, quote: direct.attempts[1].text }))
  assert.equal(old.report.status, 'tentative')
  for (let i = 1; i <= 4; i++) {
    lesson = await teach(lesson, { type: 'hint' }, simulate(batch('试试配成几组？')))
    assert.equal(lesson.hint, i)
    assert.equal(lesson.stage, 2)
  }
  const independent = '工厂第一天生产20件，每天比前一天少2件。6天一共生产多少件？为什么？'
  lesson = await teach(lesson, { type: 'answer', text: solution }, simulate({ ...correct, question: independent }))
  assert.equal(lesson.phase, 'answer')
  assert.equal(lesson.hint, 0)
  assert.equal(lesson.steps.at(-2).question, undefined)
  assert.match(lesson.steps.at(-2).say, /提示后答对/)
  assert.equal(lesson.steps.at(-1).question, independent)
  assert.deepEqual(lesson.steps.at(-1).board, [{ kind: 'text', text: '独立检验' }])
  const freshStep = lesson.steps.length - 1
  const report = await assess(lesson, simulate({ ...evaluation, step: 8 }))
  assert.equal(report.report.status, 'tentative')
  const own = '第六天只做10件，每对合计30件，三对共90件。'
  lesson = await teach(lesson, { type: 'answer', text: own }, simulate(correct))
  const verified = await assess(lesson, simulate({ ...evaluation, step: freshStep, quote: own }))
  assert.equal(verified.report.status, 'mastered')
})

test('考试同类变式和迁移不携原题，真实作答与提示逐条计数，换题不展示答案页', async () => {
  const original = '题设：原剧场每排多2个座位。'
  const variant = '有20排，每排比前一排多3个，排数与增加次数分别是多少？'
  const answer = '20排，从第一排开始只需增加19次。'
  const newTask = '存钱16周，每周比上周多存3元。指出项数和公差并解释。'
  const spoiler = batch(newTask, '提前揭晓')
  spoiler.pages[0].board = [{kind:'text',text:'项数等于16，公差等于3'}]
  spoiler.pages[0].say = '只看周数就知道答案。'
  const ctx = simulate(goals, batch('原剧场中什么量是已知的？'), batch(variant), batch(variant), correct, spoiler)
  ctx.pages = [{id:'photo',page:1,title:'剧场原题',text:original}]
  let lesson = await plan({ topic: original, scenario: 'exam' }, ctx)
  for (const action of [{type:'next'}, {type:'skip'}, {type:'next'}, {type:'hint'}, {type:'answer',text:answer}, {type:'next'}]) {
    lesson = await teach(lesson, action, ctx)
  }
  assert.equal(ctx.requests.length, 6)
  for (const request of ctx.requests.slice(2)) {
    assert.doesNotMatch(request.messages[0].text, /原剧场/)
    assert.deepEqual(JSON.parse(request.messages[0].text).references, [])
  }
  const feedback = JSON.parse(ctx.requests.at(-2).messages[0].text)
  assert.equal(feedback.question, variant)
  assert.equal(feedback.progressBeforeTurn.currentHintLevel, 1)
  const next = JSON.parse(ctx.requests.at(-1).messages[0].text)
  assert.deepEqual(next.progressBeforeTurn, {
    attempts: [{step:2, task:'practice', result:'correct', hintsBeforeAnswer:1}],
    submitted:1, correct:1, assisted:1, currentHintLevel:0,
  })
  assert.deepEqual(ctx.requests.at(-1).tool.schema.required, ['question'])
  assert.equal(lesson.steps.at(-1).question, newTask)
  assert.doesNotMatch(JSON.stringify(lesson.steps), /提前揭晓|项数等于16|只看周数/)
})

test('旧课实际展示的线索必须传给独立评估；已揭晓或无法确认时不得标掌握', async () => {
  const { lesson } = await toTransfer()
  const old = structuredClone(lesson)
  old.steps.at(-1).say = '每两排配对，正好五组。'
  old.steps.at(-1).board = [{kind:'text',text:'首尾和已经算出是42'}]
  const submitted = await teach(old, {type:'answer',text:solution}, simulate(correct))
  const ctx = simulate({...evaluation, support:'answer_shown'}, {...evaluation, support:undefined})
  const result = await assess(submitted, ctx)
  assert.equal(result.report.status, 'tentative')
  assert.match(result.report.reason, /给出/)
  const prior = JSON.parse(ctx.requests[0].messages[0].text).observations[evaluation.step]
  assert.equal(prior.say, old.steps.at(-1).say)
  assert.equal(prior.shown[0], old.steps.at(-1).board[0].text)
  assert.equal((await assess(submitted, ctx)).report.status, 'tentative')
})

test('PDF 软换行还原成原文连续区间，数字不同仍拒绝', async () => {
  const raw = 'the gradient is\nextremely  small when x = 13.'
  const cited = quote => batch('哪些条件使梯度变小？', '对照', [{ref:1,quote}])
  const ctx = simulate(goals, cited('is extremely small when x = 13'), cited('is extremely small when x = 12'))
  ctx.pages = [{id:'pdf', page:4, title:'论文', text:raw}]
  const draft = await plan({topic:'梯度'},ctx)
  const lesson = await teach(draft,{type:'next'},ctx)
  assert.equal(lesson.steps[0].citations[0].quote, 'is\nextremely  small when x = 13')
  await assert.rejects(teach(draft,{type:'next'},ctx), /引文/)
})

test('论文后续练习和反馈仍可以逐字引用所选材料', async () => {
  const quote = '所有条件下只改变样本量。'
  const cites = [{ ref: 1, quote }]
  const ctx = simulate(goals, batch('作者如何控制其他变量？'), batch('从何处可知只改变一个变量？', '对照', cites),
    { ...batch('', '核对证据', cites), result: 'correct' })
  ctx.pages = [{ id: 'article', page: 6, title: '实验设计', text: quote }]
  let lesson = await plan({ topic: '比较实验设计', scenario: 'paper' }, ctx)
  for (const action of [{ type: 'next' }, { type: 'skip' }, { type: 'next' },
    { type: 'answer', text: '每个条件下仅样本规模不同，其他因素保持不变。' }]) {
    lesson = await teach(lesson, action, ctx)
  }
  assert.deepEqual(lesson.steps.slice(-2).map(page => page.citations[0].page), [6, 6])
  assert.equal(lesson.steps.at(-1).citations[0].quote, quote)
})

test('只召回相关的有出处表现和到期复习，跨主题仅复用通用偏好', async () => {
  const ctx = simulate(goals)
  const related = { topic: '等差数列入门', lessonId: 'math', status: 'mastered', evidence: { step: 2, quote: solution } }
  const other = { topic: '摄影入门', lessonId: 'photo', status: 'mastered', evidence: { step: 6, quote: '光圈越大景深越浅。' } }
  ctx.profile = {
    knowledge: [related, other],
    reviews: [related, other].map(({ topic, lessonId }) => ({ topic, lessonId, due: 0 })),
    insights: [
      { ...other.evidence, lessonId: 'photo', note: '习惯先调光圈。' },
      { step: 3, quote: '学摄影时我更喜欢短句讲解。', lessonId: 'photo', scope: 'preference', note: '偏好短句讲解。' },
    ],
  }
  await plan({ topic: '等差数列求和入门' }, ctx)
  const { memory } = JSON.parse(ctx.requests[0].messages[0].text)
  assert.deepEqual(memory.recent, [related])
  assert.deepEqual(memory.due, [{ topic: related.topic, lessonId: 'math' }])
  assert.match(memory.insights[0].note, /短句/)
  assert.doesNotMatch(JSON.stringify(memory), /光圈|摄影/)
})

test('临时课不读写画像；旁聊只读当前页和选择，不作为课堂回答', async () => {
  const profile = { ...emptyProfile(), insights: [{ note: '不可传出的旧记忆' }] }
  const { lesson, ctx } = await toTransfer({ profile }, { temporary: true })
  assert.doesNotMatch(JSON.stringify(ctx.requests), /不可传出的旧记忆/)
  const side = simulate('把两个位置相反的项放在一起。')
  const before = JSON.stringify(lesson)
  await chat([{ role: 'user', text: '这里具体指什么？' }], side, lesson, 0, '选中的词')
  assert.match(side.requests[0].messages[0].text, /选中的词/)
  assert.doesNotMatch(side.requests[0].messages[0].text, /礼堂/)
  assert.equal(JSON.stringify(lesson), before)
  const pasted = await teach(lesson, { type: 'answer', text: solution }, {
    ...simulate(batch('请换个例子自己试一试。')),
    sideMessages: [{ role: 'assistant', text: '例如：' + solution }],
  })
  assert.equal(pasted.attempts.at(-1).result, 'non_answer')
  const finished = await teach(lesson, { type: 'answer', text: solution }, simulate(correct))
  const result = await assess(finished, simulate(evaluation))
  assert.equal(result.report.insight, undefined)
  assert.equal(applyReport(profile, result), profile)
})

test('检索遵守开关；资料优先、页码与引文由本地绑定', async () => {
  const ctx = simulate(goals, batch('找出配对方法。', '成组', [citation]))
  ctx.pages = Array.from({ length: 10 }, (_, i) => ({
    id: 'book', title: '数列讲义', page: i + 1, text: i === 8 ? '配对后每一组的和相等。' : '无关内容',
  }))
  const input = { topic: '查找最新例题，参考第 9 页' }
  const lesson = await plan(input, ctx)
  assert.deepEqual(ctx.searches, [input.topic])
  const start = await teach(lesson, { type: 'next' }, ctx)
  const source = start.steps[0].citations[0]
  assert.equal(source.page, 9)
  assert.equal(source.id, 'book')
  assert.equal(start.steps[0].anchor, undefined)
  const invalid = simulate(batch('找出配对方法。', '成组', [{ ref: 1, quote: '书中没有这句话' }]))
  await assert.rejects(teach(lesson, { type: 'next' }, { ...invalid, pages: ctx.pages }), /原文不符/)
  const disabled = simulate(goals, goals)
  await plan(input, { ...disabled, search: false })
  await plan({ topic: '不要联网，只看资料里的最新例题' }, disabled)
  assert.deepEqual(disabled.searches, [])
})

test('GLM 省略空引文时只挂本机原文；无问题或空缺板书仍拒绝，空观察不产生证据', async () => {
  const question = '从第一排走到第十二排，一共经过几次增加？'
  const pages = ['排数', '增加次数', '相邻两排', '数间隔'].map(title => ({
    title, say: '看一看相邻两排之间的间隔。', mood: 'explaining',
    board: [{ kind: 'text', text: title + '（ref1）' }],
  }))
  const ctx = simulate(
    { ...goals, title: '剧场座位【ref1】' },
    { pages, question },
    { pages },
    { pages: [{ ...pages[0], board: [] }], question },
    { decision: 'insufficient', summary: '还需一次独立练习。', reason: '尚未作答。', icap: '被动',
      solo: '证据不足', nextTopic: '数间隔', review: evaluation.review },
  )
  const text = '前文。'.repeat(200) + '剧场有12排，第一排18个座位，往后每排增加2个。' + '后文。'.repeat(200)
  ctx.pages = [
    { id: 'chapter', title: '数列', page: 1, text: '与当前题目无关' },
    { id: 'chapter', title: '数列', page: 2, text },
  ]
  const topic = '我总把排数和增加的次数弄混。请用照片里的剧场题教我等差数列求和。'
  const planned = await plan({ topic }, ctx)
  const taught = await teach(planned, { type: 'next' }, ctx)
  assert.equal(taught.steps.length, 4)
  assert.equal(taught.steps.at(-1).question, question)
  assert.ok(taught.steps.every(page => !page.citations.length))
  assert.equal(taught.steps.filter(page => page.anchor).length, 1)
  const anchor = taught.steps[0].anchor
  assert.equal(anchor.page, 2)
  assert.ok(text.includes(anchor.quote) && anchor.quote.includes('剧场有12排'))
  assert.doesNotMatch(JSON.stringify(taught), /ref1/)
  assert.equal(JSON.parse(ctx.requests[1].messages[0].text).topic, topic)
  await assert.rejects(teach(planned, { type: 'next' }, ctx), /练习题/)
  await assert.rejects(teach(planned, { type: 'next' }, ctx), /板书/)
  const { report } = await assess(taught, ctx)
  assert.equal(report.status, 'tentative')
  assert.equal(report.friction, '')
  assert.equal(report.insight, undefined)
  assert.equal(report.evidence, undefined)
})

test('拍题只发图片 ID 和固定转录指令，保留题面、公式、单位和模糊处', async () => {
  const transcript = '1. 剧场第一排有 12 个座位，之后每排增加 2 个。第 $n$ 排有多少个座位？\n图 1：排距（cm）【无法辨认】'
  const ctx = simulate(transcript)
  const result = await describeImage('photo:1', ctx.ports)
  assert.equal(result, transcript)
  assert.equal(ctx.requests.length, 1)
  const request = ctx.requests[0]
  assert.equal(request.slot, 'vision')
  assert.deepEqual(request.messages, [{ role: 'user', text: '只输出这张图片的原文转录。', image: 'photo:1' }])
  assert.match(request.system, /忠实转录/)
  assert.match(request.system, /不添加.*解题步骤/)
  assert.match(request.system, /无法辨认/)
})

test('缺失工具调用时明确失败，不静默重发', async () => {
  let calls = 0
  const ports = { complete: async () => { calls++; return { text: '普通文本' } } }
  await assert.rejects(plan({ topic }, { ports }), /design_lesson/)
  assert.equal(calls, 1)
})

test('显式来源可离线使用，选中页和段落优先；网络错误不阻止上课，取消不会再调用模型', async () => {
  const hit = { title: '参考文章', excerpt: '首尾配对', url: 'https://example.org', kind: 'abstract' }
  const ctx = simulate(goals, '这里的项数是偶数。[1]')
  ctx.hits = [hit]
  const lesson = await plan({ topic: '查找最新例题' }, ctx)
  assert.deepEqual(lesson.sources, [hit])
  ctx.search = false
  ctx.pages = [1, 2, 3, 4, 5].map(page => ({
    id: 'book', title: '例题', page, text: '同一主题'.repeat(500) + '末尾的选中段落',
  }))
  ctx.selectedPage = { id: 'book', page: 5 }
  const reply = await chat([{ role: 'user', text: '这里怎么理解？' }], ctx, lesson, 0, '末尾的选中段落')
  assert.deepEqual(ctx.searches, [])
  assert.match(reply, /第 5 页/)
  const { references } = JSON.parse(ctx.requests[1].messages[0].text)
  assert.equal(references.filter(item => item.page).length, 1)
  assert.match(references[0].text, /末尾的选中段落/)
  const failure = simulate(goals)
  const status = []
  failure.onStatus = text => status.push(text)
  failure.ports.search = async () => { throw Error('timeout') }
  const offline = await plan({ topic: '查找最新例题' }, failure)
  assert.deepEqual(offline.sources, [])
  assert.match(status.join(' '), /检索失败/)
  failure.ports.search = async () => { throw Error('已取消。') }
  await assert.rejects(plan({ topic: '查找最新例题' }, failure), /已取消/)
  assert.equal(failure.requests.length, 1)
})
