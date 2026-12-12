import {applyReport, type Lesson} from '../src/engine/index.ts'
import {defaultPosition, fresh, type Course, type Route} from '../src/library.ts'
import type {SearchHit} from '../src/ports.ts'
import {handout, passage} from './pages.ts'

export const questions = [
  '两种比率的分子相同。为什么利润率的分母要加上设备与原料？',
  '原料和设备预付 60 元，工资预付 40 元，剩余价值 20 元。两个比率各是多少？',
  '如果预付资本 150 元，工资占三分之一，剩余价值 30 元，两种比率分别是多少？请说明理由。',
]
const sources: SearchHit[] = [
  {kind: 'snippet', title: '两种比率的分母', url: 'https://notes.example.invalid/ratios', date: '2026-03-12',
    excerpt: '计算剩余价值率时，只把可变资本放在分母。'},
  {kind: 'abstract', title: '从账本理解资本构成', url: 'https://papers.example.invalid/capital',
    excerpt: '用两家工厂的简化账本，对比相同剩余价值率下资本构成差异对利润率的影响。'},
]
const origin = {id: handout.id, page: 2}

function classroom(): Course & {lesson: Lesson} {
  const id = crypto.randomUUID()
  const input = {topic: '剩余价值率与利润率', minutes: 20}
  return {
    id, input, cursor: 4, answer: '', updated: Date.now(), ended: false, online: true,
    attachments: [{id: handout.id, from: 1, to: 2}],
    sources, selectedUrls: [sources[0].url], searchInfo: '离线示例 · 未联网检索',
    searchResult: {query: input.topic, urls: sources.map(hit => hit.url)},
    threads: [{
      id: crypto.randomUUID(), step: 1, selection: passage, origin, draft: '',
      messages: [
        {role: 'user', text: '分母变大，剩余价值也跟着变了吗？'},
        {role: 'assistant', text: '没有。账本里还是那 20 元，换的是比较的基准。拿同一段路去比两条不同长度的跑道，占比就不同。'},
      ],
    }],
    lesson: {
      id, input, title: '同一笔剩余价值，两种比率', objective: '用同一组数字区分剩余价值率和利润率。',
      stages: [
        {kind: 'example', title: '看分母', goal: '读懂两种比率', check: '说清分别与什么比较', cards: ['MS_024']},
        {kind: 'practice', title: '算一次', goal: '从账本中找出三个量', check: '分别算出两个百分数', cards: ['MS_030']},
        {kind: 'transfer', title: '换一组数字', goal: '根据工资占比还原账本', check: '独立列式并解释', cards: ['MS_063']},
      ],
      sources: [sources[0]], phase: 'answer', stage: 1, hint: 0,
      steps: [
        {stage: 0, title: '同一本账，两个答案？', mood: 'curious', say: '同样是 20 元，怎么就算出了两个百分数？',
          board: [{kind: 'text', text: '两个人读着同一本账，一个算出 **100%**，另一个算出 **20%**。'}], citations: []},
        {stage: 0, title: '把两个分母摆在一起', mood: 'point_board',
          say: '先把手指放在两个分式的分子上。它们都是那 20 元，没有变化。再往下看，左边只算工资，右边还算上了原料和设备。比较对象一换，同一笔剩余价值占的比例就变了。我们用几行代码核对一下。',
          board: [
            {kind: 'example', text: '一家小工厂预付原料和设备 80 元、工资 20 元，产生剩余价值 20 元。'},
            {kind: 'text', text: '记原料和设备预付额为 $c$，可变资本为 $v$，剩余价值为 $m$。'},
            {kind: 'formula', text: "m'=\\frac{m}{v}=\\frac{20}{20}=100\\% \\qquad p'=\\frac{m}{c+v}=\\frac{20}{80+20}=20\\% \\qquad \\frac{p'}{m'}=\\frac{v}{c+v}=\\frac{1}{5}"},
            {kind: 'code', text: 'c, v, m = 80, 20, 20\nprint(f"剩余价值率：{m / v:.0%}，利润率：{m / (c + v):.0%}")'},
          ],
          anchor: {...origin, title: handout.title, quote: passage},
          citations: [
            {id: handout.id, page: 1, title: handout.title, quote: '原料和设备预付 80 元，工资预付 20 元，生产结束后产生 20 元剩余价值。'},
            {url: sources[0].url, title: sources[0].title, kind: sources[0].kind, quote: sources[0].excerpt},
          ]},
        {stage: 0, title: '分母里还缺什么？', mood: 'explaining', say: '先不算数，用自己的话解释一次。',
          board: [{kind: 'text', text: '工资是预付资本的一部分。'}], citations: [], question: questions[0]},
        {stage: 0, title: '再看一眼账本', mood: 'empathetic', say: '先别动分子，只看预付的两笔钱。',
          board: [{kind: 'text', text: '利润率比较的是**全部**预付资本。'}], citations: [], question: '为什么这两笔钱都要放进分母？'},
        {stage: 1, title: '换你来算', mood: 'encouraging', say: '这次换了工资和原料的金额。先写下两个分母，再做除法。',
          board: [{kind: 'text', text: '请分别列出**剩余价值率**与**利润率**的算式。'}], citations: [], question: questions[1]},
      ],
      attempts: [
        {step: 2, hint: 0, result: 'retry', text: '因为它们也要加进剩余价值。'},
        {step: 3, hint: 1, result: 'correct', text: '设备、原料和工资都是预付的钱，算利润率要用这两笔钱的总和作分母。'},
      ],
    },
  }
}

// A first try and a follow-up. Keep the evidence in the actual attempts, not just the report.
function history(passed: boolean): Course & {lesson: Lesson} {
  const id = crypto.randomUUID()
  const input = {topic: passed ? '涨跌幅与基数' : '百分数里的基准量'}
  const answer = '涨到 120 元后，降价的基数是 120 元，所以降幅是 20 ÷ 120，约为 16.7%。'
  const preference = '我喜欢先画出变化前后的数，再写算式。'
  const question = '一件商品从 100 元涨价 20% 后，要降价百分之几才能回到原价？请说明理由。'
  const updated = Date.now() - (passed ? 2 : 3) * 86_400_000
  const lesson: Lesson = {
    id, input, title: input.topic, objective: '根据比较对象选定基数，解释百分数的含义。',
    phase: 'done', stage: passed ? 2 : 0, hint: 0, sources: [],
    stages: [
      {kind: 'example', title: '找基数', goal: '找出比较对象', check: '指出基数', cards: ['MS_024']},
      {kind: 'practice', title: '求增幅', goal: '计算变化比例', check: '列式求出增幅', cards: ['MS_030']},
      {kind: 'transfer', title: '回到原价', goal: '处理连续涨跌', check: '解释基数变化', cards: ['MS_063']},
    ],
    steps: [
      {stage: 0, title: '先看起点', mood: 'explaining', say: '从 40 元涨到 50 元，要和起初的 40 元比。',
        board: [{kind: 'text', text: '增幅 = 增加量 ÷ 原来的量。'}], citations: [], question: '从 40 元涨到 50 元，增幅是多少？'},
    ],
    attempts: [{step: 0, hint: 0, result: 'retry', text: '增加了 10 元，用 10 除以 50，涨了 20%。'}],
    report: {
      status: 'tentative', summary: '算对了增加量，还要区分原价和现价。', reason: '计算增幅时用了变化后的价格。',
      evidence: {step: 0, quote: '用 10 除以 50，涨了 20%。'}, solo: '单点', icap: '主动',
      friction: '先确定从哪一个数开始变化。', nextTopic: '涨跌幅与基数',
      review: {origin: 'board', front: '回忆一下，求增幅时应该用哪个量作分母？', back: '增幅 = 增加量 ÷ 原来的量。'},
    },
  }
  if (passed) {
    lesson.steps.push(
      {stage: 1, title: '再换一组数', mood: 'curious', say: '这次起点变了。',
        board: [{kind: 'text', text: '原价 80 元，现价 100 元。'}], citations: [], question: '从 80 元涨到 100 元，涨幅是多少？'},
      {stage: 2, title: '换个情境', mood: 'neutral', say: '这次由你来试。',
        board: [{kind: 'text', text: '独立检验'}], citations: [], question},
    )
    lesson.attempts = [
      {step: 0, hint: 0, result: 'correct', text: '以 40 元为基数，10 ÷ 40 = 25%。'},
      {step: 1, hint: 0, result: 'correct', text: preference + '增加 20 元，20 ÷ 80 = 25%。'},
      {step: 2, hint: 0, result: 'correct', text: answer},
    ]
    lesson.report = {
      status: 'mastered', summary: '你能根据价格的变化重新选定基数，也能解释为什么同额涨跌的百分比不同。',
      reason: '在新情境中独立算出了回到原价所需的降幅。', evidence: {step: 2, quote: answer},
      insight: {step: 1, quote: preference, scope: 'preference', note: '先画出变化前后的数，再列式。'},
      solo: '关联', icap: '生成', friction: '', nextTopic: '剩余价值率与利润率',
      review: {origin: 'answer', front: question, back: answer},
    }
  }
  return {id, input, lesson, updated, ended: true, online: false, cursor: lesson.steps.length - 1,
    attachments: [], sources: [], selectedUrls: [], answer: '', threads: []}
}

export function scene(demo: string | null, params: URLSearchParams) {
  const data = fresh()
  const palette = params.get('palette')
  const motion = params.get('motion')
  if (palette === '雾蓝' || palette === '松石' || palette === '琥珀' || palette === '鸢尾' || palette === '蔷薇') data.prefs.palette = palette
  if (motion === 'full' || motion === 'saver' || motion === 'static') data.prefs.motion = motion
  if (params.has('dark')) {
    data.prefs.dark = params.get('dark') === '1'
    data.prefs.themeMode = data.prefs.dark ? 'dark' : 'light'
  }
  if (!demo || demo === 'model') return {data, materials: []}

  const first = history(false)
  const completed = history(true)
  const active = classroom()
  const {lesson} = active
  completed.parentId = first.id
  active.parentId = completed.id
  data.courses = [active, completed, first]
  for (const course of [completed, first]) data.profile = applyReport(data.profile, course.lesson, course.updated)
  data.positions[handout.id] = {...defaultPosition(handout), page: origin.page}
  const step = Number(params.get('step')) - 1
  if (lesson.steps[step]) active.cursor = step
  else if (demo === 'classroom') active.cursor = 0
  else if (demo === 'reader' || demo === 'side') active.cursor = active.threads[0].step
  if (demo === 'side') active.threads[0].step = active.cursor

  const courseId = active.id
  const home: Route = {name: 'learn'}
  const inClass: Route = {name: 'classroom', courseId}
  const reader: Route = {name: 'reader', courseId, materialId: handout.id, quote: passage}
  switch (demo) {
    case 'library': case 'settings': data.resume = [{name: demo}]; break
    case 'profile': case 'persona': case 'backup': data.resume = [{name: 'settings'}, {name: demo}]; break
    case 'config': data.resume = [{name: 'settings'}, {name: 'model'}]; break
    case 'review': data.resume = [home, {name: demo}]; break
    case 'reader': data.resume = [home, inClass, reader]; break
    case 'side': data.resume = [home, inClass, reader, {name: demo, courseId, threadId: active.threads[0].id}]; break
    case 'sources': case 'timeline': data.resume = [home, inClass, {name: demo, courseId}]; break
    case 'summary': case 'tentative':
      data.resume = [home, {name: 'summary', courseId: demo === 'summary' ? completed.id : first.id}]
      break
    case 'ungraded':
      active.ended = true
      data.resume = [home, {name: 'summary', courseId}]
      break
    case 'prepare': case 'partial': case 'next':
      lesson.phase = 'next'
      lesson.stage = 0
      if (demo === 'prepare') {
        lesson.steps = []
        lesson.attempts = []
        active.threads = []
        active.cursor = 0
      } else {
        lesson.steps.pop()
        active.cursor = lesson.steps.length - 1
        if (demo === 'partial') active.job = {kind: 'next', error: '示例连接已中断。', partial: '算一次\n先写下题目给了哪些量，再比较两个分母。'}
      }
      data.resume = [home, inClass]
      break
    case 'classroom': data.resume = [home, inClass]; break
  }
  return {data, materials: [handout]}
}
