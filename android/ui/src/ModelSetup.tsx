import {useState} from 'react'
import {
  ArrowRight, ChevronDown, Eye, EyeOff, FolderOpen, Globe, KeyRound, Layers3, LockKeyhole, SlidersHorizontal,
} from 'lucide-react'
import {Bar, Brand, Button, Confirm, Fold, MiniZ, useSchool} from './components.tsx'
import type {Connection} from './phone.ts'
import './styles/model.css'

// Names are editable: a provider account may have access to only a subset of models.
const presets = [
  ['智谱 GLM', 'openai', 'https://open.bigmodel.cn/api/paas/v4', 'glm-4.5-flash'],
  ['Z.AI GLM', 'anthropic', 'https://api.z.ai/api/anthropic', 'glm-5.3-flash'],
  ['智谱 Coding', 'anthropic', 'https://open.bigmodel.cn/api/anthropic', 'glm-4.5'],
  ['DeepSeek', 'openai', 'https://api.deepseek.com/v1', 'deepseek-chat'],
  ['OpenAI', 'openai', 'https://api.openai.com/v1', 'gpt-4o-mini'],
  ['Anthropic', 'anthropic', 'https://api.anthropic.com', 'claude-haiku-4-5'],
  ['本机 Ollama', 'openai', 'http://127.0.0.1:11434/v1', 'qwen2.5:14b'],
  ['自定义接口', 'openai', '', ''],
] as const
function preset(index: number): Connection {
  const [, protocol, baseUrl, model] = presets[index]
  return {protocol, baseUrl, model, strong: '', cheap: '', vision: '', searchUrl: ''}
}

export function ModelSetup() {
  const app = useSchool()
  const current = app.state.config
  const fresh = !app.canEnter
  const [fields, set] = useState<Connection>(current?.ready ? current : preset(0))
  const [apiKey, setApi] = useState('')
  const [searchKey, setSearch] = useState('')
  const [show, reveal] = useState(false)
  const [clear, confirm] = useState(false)
  const [forgetSearch, forget] = useState(false)
  const [forgetKey, drop] = useState(false)
  const same = current?.baseUrl === fields.baseUrl.trim().replace(/\/+$/, '') && current.protocol === fields.protocol
  const savedKey = same && current?.hasKey
  const reuseKey = savedKey && !forgetKey && !apiKey.trim()
  const keyPlaceholder = fields.baseUrl.trim().startsWith('http:') ? '本机 HTTP 服务请留空' : '填写模型密钥'
  const reuseSearch = current?.hasSearchKey && !forgetSearch && !fields.searchUrl.trim()
  // A successful test belongs to the active profile, not to the edited form.
  const pending = current?.ready && (
    !same || fields.model !== current.model || fields.strong !== current.strong || fields.cheap !== current.cheap ||
    fields.vision !== current.vision || fields.searchUrl !== current.searchUrl ||
    !!apiKey.trim() || !!searchKey.trim() || forgetKey || forgetSearch
  )
  const index = presets.findIndex(([, protocol, url]) => protocol === fields.protocol && url === fields.baseUrl)
  const custom = presets.length - 1
  // Reset the fold on preset selection, never while a URL edit changes the matching preset.
  const [customPreset, setCustomPreset] = useState(index < 0 || index === custom)
  function resetKey() {
    setApi('')
    drop(false)
    reveal(false)
  }
  const bind = (key: keyof Connection) => ({
    value: fields[key], spellCheck: false, autoCorrect: 'off', autoCapitalize: 'none', autoComplete: 'off',
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
      if (key === 'baseUrl' || key === 'protocol') resetKey()
      set({...fields, [key]: e.target.value})
    },
  })

  return <section className="screen">
    {!fresh && <Bar title="模型与搜索"/>}
    <main className={'scroll model-page' + (fresh ? ' model-first' : '')}>
      {fresh ? <header className="model-welcome">
        <div className="model-greeting">
          <Brand/>
          <h1>先连接你的模型</h1>
          <p>我是小Z，等你来上第一课。</p>
          <Button className="glass small model-restore" disabled={!!app.state.busy} onClick={() => app.inspect()}>
            <FolderOpen size={17}/>从备份恢复课库
          </Button>
        </div>
        <div className="model-portrait"><MiniZ mood="encouraging"/></div>
      </header> : <div className="glass model-status" role="status">
        <i className={'status-dot' + (app.connected ? ' connected' : '')} aria-hidden="true"/>
        {app.connected ? <>
          <span className="model-online">{pending ? '当前使用' : '已连接'}</span>
          <b className="grow">{current?.model}</b>
          {pending ? <span className="pill neutral">新配置待测试</span>
            : current?.latencyMs != null && <span className="pill neutral">{current.latencyMs} ms</span>}
        </> : <span>新请求需要先通过教学测试</span>}
      </div>}

      <div className="card model-form">
        <label className="model-provider">
          服务商
          <span className="model-select">
            <select value={index === -1 ? custom : index} onChange={e => {
              const selected = Number(e.target.value)
              set({...preset(selected), searchUrl: fields.searchUrl})
              setCustomPreset(selected === custom)
              resetKey()
            }}>
              {presets.map(([label], i) => <option key={label} value={i}>{label}</option>)}
            </select>
            <ChevronDown size={17} aria-hidden="true"/>
          </span>
        </label>
        <div>
          <div className="model-key-title">
            <label htmlFor="model-key">API Key</label>
            {reuseKey && <span className="pill success"><LockKeyhole size={12}/>沿用本机密钥</span>}
          </div>
          <div className="input-icon">
            <input id="model-key" type={show ? 'text' : 'password'} autoComplete="off" autoCapitalize="none"
              autoCorrect="off" spellCheck={false} value={apiKey}
              placeholder={reuseKey ? '留空沿用，输入新密钥可替换' : keyPlaceholder}
              onChange={e => {setApi(e.target.value); drop(false)}}/>
            <Button className="icon" aria-label={show ? '隐藏密钥' : '显示密钥'} onClick={() => reveal(!show)}>
              {show ? <EyeOff size={19}/> : <Eye size={19}/>}
            </Button>
          </div>
        </div>
        <label>主模型<input {...bind('model')} placeholder="填写完整模型名"/></label>
      </div>

      <div className="glass model-options">
        <Fold key={customPreset ? 'custom' : 'preset'} open={customPreset} title={<span className="model-options-title">
          <SlidersHorizontal size={17}/>高级配置
          <small>{fields.protocol === 'openai' ? 'OpenAI' : 'Anthropic'} 兼容</small>
        </span>}>
          <section className="model-group">
            <label>协议
              <span className="model-select">
                <select {...bind('protocol')}>
                  <option value="openai">OpenAI 兼容</option><option value="anthropic">Anthropic 兼容</option>
                </select>
                <ChevronDown size={17} aria-hidden="true"/>
              </span>
            </label>
            <label>服务地址<input {...bind('baseUrl')} inputMode="url" placeholder="https://…"/></label>
            {savedKey && <label className="checkbox">
              <input type="checkbox" checked={forgetKey} onChange={e => {
                drop(e.target.checked)
                if (e.target.checked) setApi('')
              }}/>这次不沿用模型密钥
            </label>}
          </section>
          <section className="model-group">
            <h3><Layers3 size={17}/>按任务选模型</h3>
            <p className="sub">共用服务地址和密钥，留空就用主模型。</p>
            <label><span>强推理 <small>备课与评课</small></span><input {...bind('strong')} placeholder="同主模型"/></label>
            <label><span>经济 <small>追问与试聊</small></span><input {...bind('cheap')} placeholder="同主模型"/></label>
            <label><span>视觉 <small>照片与扫描页</small></span><input {...bind('vision')} placeholder="同主模型，需支持图片"/></label>
          </section>
          <section className="model-group">
            <h3><Globe size={17}/>网页搜索</h3>
            <p className="sub">默认网页与学术搜索无需密钥。以下服务可选其一，Tavily 可能计费。</p>
            <label>SearXNG 地址<input {...bind('searchUrl')} inputMode="url" placeholder="https://…"/></label>
            {current?.hasSearchKey && fields.searchUrl.trim() && <p className="sub">
              启用 SearXNG 将清除本机 Tavily 密钥。
            </p>}
            <label>Tavily 搜索密钥
              <input type="password" value={searchKey} autoComplete="off" autoCorrect="off" autoCapitalize="none"
                spellCheck={false} placeholder={reuseSearch ? '留空沿用本机搜索密钥' : '可选，不能使用模型密钥'}
                onChange={e => {setSearch(e.target.value); forget(false)}}/>
            </label>
            {current?.hasSearchKey && <label className="checkbox">
              <input type="checkbox" checked={forgetSearch} onChange={e => {forget(e.target.checked); setSearch('')}}/>
              清除 Tavily 密钥
            </label>}
          </section>
        </Fold>
      </div>

      <div className="model-privacy">
        <LockKeyhole size={15} aria-hidden="true"/>
        <div>
          密钥仅存本机，测试不发送课程材料。
          <div>{pending ? '测试将直连' : '直连'} <bdi>{fields.baseUrl.trim() || '所填服务地址'}</bdi></div>
          两次短请求测试文字和板书，可能计费。
        </div>
      </div>
      <Button className="primary wide" disabled={!!app.state.busy || !fields.baseUrl.trim() || !fields.model.trim()}
        onClick={() => app.connect({...fields, apiKey, searchKey, deleteSearchKey: forgetSearch, deleteApiKey: forgetKey})}>
        测试并启用 <ArrowRight size={19}/>
      </Button>
      {(current?.ready || !current) && <Button className="plain warn model-clear" disabled={!!app.state.busy}
        onClick={() => confirm(true)}><KeyRound size={17}/>清除本机模型和搜索配置</Button>}
      {clear && <Confirm title="清除本机配置？" label="清除" danger close={() => confirm(false)} onConfirm={() => {
        resetKey()
        setSearch('')
        forget(false)
        set(preset(0))
        setCustomPreset(false)
        confirm(false)
        void app.clearConfig()
      }}>保留课程和材料。下次请求模型前需要重新测试。</Confirm>}
    </main>
  </section>
}
