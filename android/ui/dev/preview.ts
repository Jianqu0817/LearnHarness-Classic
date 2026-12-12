/** Browser-only design fixture. Vite removes this module from Android builds. */
import type {Phone, Snapshot} from '../src/phone.ts'
import type {ModelRequest} from '../src/ports.ts'
import {pageText} from './pages.ts'
import {questions, scene} from './scenes.ts'

const params = new URLSearchParams(globalThis.location?.search)
const demo = params.get('demo')
const config = {
  baseUrl: 'https://preview.invalid', protocol: 'openai', model: '本地界面预览',
  // Public flags only: exercise the reuse badge without storing or sending credentials.
  hasKey: demo === 'config', hasSearchKey: demo === 'config', latencyMs: demo === 'config' ? 318 : undefined,
  ready: demo !== 'model', vision: '', strong: '', cheap: '', searchUrl: '',
}
let snapshot: Snapshot = scene(demo, params)
const stages = ['看分母', '算一次', '换一组数字']
function board(request: ModelRequest) {
  const payload = JSON.parse(request.messages.at(-1)!.text)
  switch (request.tool?.name) {
    case 'design_lesson':
      return {
        title: '同一笔剩余价值，两种比率', objective: '用同一组数字区分剩余价值率和利润率。',
        ...Object.fromEntries(Object.keys(payload.catalog).map((kind,i) => [kind, {
          title: stages[i], goal: stages[i], check: '学会比较两个分母', card: payload.catalog[kind][0].id,
        }])),
      }
    case 'teach_pages': {
      const stage = ['example','practice','transfer'].indexOf(payload.stage.kind)
      const submitted = !!request.tool.schema && 'result' in (request.tool.schema.properties as object)
      const first = stage === 0 && payload.action === 'next'
      const retryTransfer = submitted && stage === 2 && payload.progressBeforeTurn.currentHintLevel > 0
      const page = {
        title: submitted ? '比较的对象不同' : stages[stage],
        say: submitted ? '再看一眼分母，两个指标各自在和什么比较？' : '先别急着把数代进去。想想这两个分母分别在量什么。',
        mood: submitted ? 'encouraging' : 'point_board',
        board: submitted || stage === 0 ? [
          {kind:'text',text:'**剩余价值率**只比较工资对应的可变资本。**利润率**比较全部预付资本。'},
          {kind:'formula',text:"m' = \\frac{m}{v} \\qquad p' = \\frac{m}{c+v}"},
        ] : [{kind:'text',text:'不妨先写下题目给了哪些量。'}], citations: [],
      }
      return {
        ...(submitted ? {result:'correct'} : {}), pages:first ? [{
          title:'赚到的 20 元，和谁比？', say:'假设你经营一家小工厂。两个人拿着同一本账，却算出两个不同的百分比。',
          mood:'curious', board:[{kind:'example',text:'设备与原料 80 元，预付工资 20 元。生产结束，多出 20 元剩余价值。'},
            {kind:'formula',text:'c=80,\\quad v=20,\\quad m=20'}],citations:[],
        }, page] : [page], question: retryTransfer
          ? '工资 30 元，占全部预付资本的四分之一，剩余价值 18 元。请分别求出两个比率，说明依据。'
          : submitted ? '' : questions[stage],
      }
    }
    case 'assess_lesson':
      return {
        summary:'辨析了两个比率的分母。',decision:'partial',reason:'界面预览不进行实际评定。',step:-1,quote:'',
        solo:'单点',icap:'主动',friction:'请再换一组数字练习。',insight:{step:-1,quote:'',note:'',scope:'topic'},
        nextTopic:'资本构成如何影响利润率',review:{front:questions[1],back:'剩余价值率 50%，利润率 20%。'},
      }
  }
}

// Simulate a slow teaching reply only on explicit requests in the interrupted demo.
let stop: (() => void) | undefined
export const preview: Phone = (async (op: string, args: any, delta?: (part: string) => void) => {
  switch (op) {
    case 'library.load': return snapshot
    case 'library.save': snapshot = {...snapshot,data:args.data}; return true
    case 'config.get': return config
    case 'material.read': return {text: pageText(args.id, args.page)}
    case 'model.complete': {
      if (args.slot === 'vision') {
        const [id, page] = args.messages[0].image.split(':')
        return {text: pageText(id, Number(page))}
      }
      if (!args.tool) return {text:'这是独立的旁聊示例，返回后仍在原来的板书。'}
      const call = {name: args.tool.name, args: board(args)}
      if (demo === 'partial' && call.name === 'teach_pages' && delta) {
        delta(JSON.stringify(call.args).slice(0, 68))
        await new Promise<void>((resolve, reject) => {
          const timer = setTimeout(resolve, 5000)
          stop = () => {clearTimeout(timer); reject(Error('已停止离线示例。'))}
        }).finally(() => { stop = undefined })
      }
      return {text: '', call}
    }
    case 'search': return {hits: [],warning:'界面预览不联网'}
    case 'backup.export': throw Error('离线预览不会保存备份。请在 Android 上导出。')
    case 'backup.inspect': {
      if (!demo) throw Error('请在 Android 上选择备份文件。')
      const backup = scene('learn', params)
      const bytes = backup.materials[0].size + new Blob([JSON.stringify(backup.data)]).size
      return {...backup, version: 1, count: backup.materials.length, bytes}
    }
    case 'backup.restore': throw Error('离线预览只演示备份确认，不会替换课库。')
    case 'cancel': stop?.(); return true
    case 'backup.cancel': case 'haptic': case 'theme': case 'quiet': case 'cancel.search': return true
    default: throw Error('这是离线开发预览。文件、配置与语音请在 Android 上测试，不要填写真实密钥。')
  }
}) as Phone
