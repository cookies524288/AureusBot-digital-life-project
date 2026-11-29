import { useEffect, useRef, useState, type FormEvent } from 'react'

import { apiData, jsonPost } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
import { Editor, type EditorProps } from './editor'
import { saveModel, type Model, type ModelKind, type ModelsView, type Provider } from './models-data'

const reasoningKeys = ['reasoning_effort', 'reasoning', 'thinking', 'thinking_config', 'thinkingConfig']
const lockedKeys = ['model', 'messages', 'tools', 'stream', 'stream_options', 'timeout', 'num_retries', 'api_base', 'api_key', '__proto__', 'constructor', 'prototype']

export function withoutReasoning(params: Record<string, unknown>) {
  const result = { ...params }
  for (const key of reasoningKeys) delete result[key]
  for (const [container, keys] of Object.entries({ output_config: ['effort'], generationConfig: ['thinkingConfig'], extra_body: reasoningKeys })) {
    const source = result[container]
    if (!source || typeof source !== 'object' || Array.isArray(source) || !keys.some(key => Object.hasOwn(source, key))) continue
    const rest = Object.fromEntries(Object.entries(source).filter(([key]) => !keys.includes(key)))
    if (Object.keys(rest).length) result[container] = rest
    else delete result[container]
  }
  return result
}

export function allowsReasoningOff(data: ModelsView, provider: Provider | undefined, identifier: string) {
  const verified = provider && data.choices.reasoning_off[provider.protocol]
  if (!provider || !verified?.identifiers.includes(identifier)) return false
  if (!provider.base_url) return true
  try { const url = new URL(provider.base_url); return url.protocol === 'https:' && url.host === verified.hostname }
  catch { return false }
}

function readExtra(input: string, levels: string[]): Record<string, unknown> {
  if (new TextEncoder().encode(input).length > 8192) throw new Error('额外参数最多 8 KB。')
  const value: unknown = JSON.parse(input)
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('额外参数必须是 JSON 对象。')
  const next = value as Record<string, unknown>
  if (Object.keys(next).some(key => lockedKeys.includes(key))) throw new Error('额外参数不能覆盖核心请求字段。')
  if (next.reasoning_effort === '' || next.reasoning_effort === null) delete next.reasoning_effort
  if (next.reasoning_effort !== undefined && (typeof next.reasoning_effort !== 'string' || !levels.includes(next.reasoning_effort))) {
    throw new Error('请选择有效的思考等级。')
  }
  return next
}

const prices = { price_in: '输入价', price_out: '输出价', price_cache_in: '缓存输入价' } as const
const priceKeys = Object.keys(prices) as (keyof typeof prices)[]
const kinds = { llm: '语言模型', embedding: '文本嵌入', image_embedding: '图片嵌入', transcription: '语音转录' }

export function ModelEditor({ before, data, ...editor }: EditorProps & { before?: Model; data: ModelsView }) {
  const defaults = data.defaults.models
  const [name, setName] = useState(before?.name ?? '')
  const [providerName, setProvider] = useState(before?.provider ?? data.config.providers[0]?.name ?? '')
  const [identifier, setIdentifier] = useState(before?.identifier ?? '')
  const [kind, setKind] = useState<ModelKind>(before?.kind ?? defaults.kind ?? 'llm')
  const [levels, setLevels] = useState(before?.reasoning_levels ?? defaults.reasoning_levels ?? [])
  const [extra, setExtra] = useState(before?.extra_params ?? {})
  const [raw, setRaw] = useState(JSON.stringify(extra, null, 2))
  const [rawError, setRawError] = useState('')
  const [periods, setPeriods] = useState(() => (before?.price_periods ?? []).map((period, id) => ({ ...period, id })))
  const [hasTemperature, setHasTemperature] = useState(before?.temperature != null)
  const [hasTokens, setHasTokens] = useState(before?.max_tokens != null)
  const [catalog, setCatalog] = useState<{ provider: string; models: string[]; error?: string; busy?: boolean }>()
  const catalogRequest = useRef<AbortController>(null)
  const [search, setSearch] = useState('')
  const provider = data.config.providers.find(item => item.name === providerName)
  const off = allowsReasoningOff(data, provider, identifier.trim())
  const effort = extra.reasoning_effort as string | undefined
  const hasRaw = !effort && JSON.stringify(extra) !== JSON.stringify(withoutReasoning(extra))
  const catalogState = catalog?.provider === providerName ? catalog : undefined
  useEffect(() => () => catalogRequest.current?.abort(), [])

  async function loadCatalog() {
    catalogRequest.current?.abort()
    const request = new AbortController()
    catalogRequest.current = request
    setCatalog({ provider: providerName, models: [], busy: true })
    try {
      const result = await runActiveRequest(() => apiData<{ models: string[] }>('/api/models/catalog', {
        ...jsonPost({ provider: providerName }), signal: request.signal,
      }))
      if (!request.signal.aborted) setCatalog({ provider: providerName, models: result.models })
    } catch (error) {
      if (!request.signal.aborted) setCatalog({ provider: providerName, models: [], error: error instanceof Error ? error.message : '目录读取失败。' })
    }
  }

  function applyExtra() {
    try {
      const next = readExtra(raw, data.choices.reasoning_levels)
      setExtra(next)
      setRaw(JSON.stringify(next, null, 2))
      const level = next.reasoning_effort
      if (typeof level === 'string' && level !== 'default' && (level !== 'none' || off)) setLevels(current => [...new Set([...current, level])])
      setRawError('')
    } catch (error) { setRawError(error instanceof Error ? error.message : '额外参数无效。') }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const number = (key: string) => fields.get(key) == null || fields.get(key) === '' ? null : Number(fields.get(key))
    if (!identifier.trim()) { editor.onError('请填写模型标识符。'); return }
    if (rawError || JSON.stringify(extra, null, 2) !== raw) {
      editor.onError('请先应用额外参数，或放弃未应用的参数修改。'); return
    }
    editor.onSave(saveModel(before, {
      name: name.trim() || `[${providerName}]${identifier.trim()}`, identifier: identifier.trim(), provider: providerName, kind,
      enabled: fields.has('enabled'), vision: kind === 'llm' && fields.has('vision'),
      price_in: number('price_in'), price_out: number('price_out'), price_cache_in: number('price_cache_in'),
      price_periods: periods.map(({ id: _id, ...period }) => period).sort((left, right) => left.start.localeCompare(right.start)),
      temperature: number('temperature'), max_tokens: number('max_tokens'), reasoning_levels: levels,
      web_search: provider?.protocol === 'openai_responses' ? fields.has('web_search') : before?.web_search ?? false,
      extra_params: extra,
    }), before ? '模型已保存。' : '模型已添加。')
  }

  return <Editor {...editor} title={before ? '编辑模型' : '添加模型'}><form onSubmit={save}>
    <fieldset disabled={editor.busy}>
      <label>模型名称<input autoFocus value={name} onChange={event => setName(event.target.value)} placeholder={`[${providerName}]${identifier}`} /></label>
      <label>API 提供商<select value={providerName} onChange={event => {
        catalogRequest.current?.abort(); setCatalog(undefined); setProvider(event.target.value); setSearch('')
      }}>
        {data.config.providers.map(item => <option key={item.name}>{item.name}</option>)}
      </select></label>
      <label>模型标识符<input required value={identifier} onChange={event => setIdentifier(event.target.value)} /></label>
      <details><summary>厂商模型目录</summary>
        <label>搜索厂商模型<input type="search" value={search} onChange={event => setSearch(event.target.value)} /></label>
        <button type="button" disabled={catalogState?.busy} onClick={() => void loadCatalog()}>{catalogState ? '刷新目录' : '读取目录'}</button>
        {catalogState?.busy && <p role="status">正在读取目录…</p>}
        {catalogState?.error && <p role="alert">{catalogState.error} 可以手动填写标识符。</p>}
        {catalogState && !catalogState.busy && !catalogState.error && <select aria-label="厂商模型" value="" onChange={event => {
          setIdentifier(event.target.value); if (!name.trim()) setName(event.target.value)
        }}><option value="" disabled>选择模型</option>{catalogState.models.filter(item => item.toLowerCase().includes(search.trim().toLowerCase())).map(item =>
          <option key={item}>{item}</option>)}</select>}
      </details>
      <label>模型类型<select value={kind} onChange={event => setKind(event.target.value as ModelKind)}>{data.choices.kinds.map(value => <option key={value} value={value}>{kinds[value]}</option>)}</select></label>
      <label><input name="enabled" type="checkbox" defaultChecked={before?.enabled ?? defaults.enabled ?? true} />启用模型</label>
      {kind === 'llm' && <label><input name="vision" type="checkbox" defaultChecked={before?.vision ?? false} />启用视觉</label>}
      <details><summary>默认价格与分时价格（元／百万 Token）</summary>
        {priceKeys.map(key => <label key={key}>{prices[key]}<input name={key} type="number" step="any" min="0" defaultValue={before?.[key] ?? ''} /></label>)}
        {periods.map((period, index) => <fieldset key={period.id}><legend>时段 {index + 1}</legend>
          {(['start', 'end'] as const).map(key => <label key={key}>{key === 'start' ? '开始时间' : '结束时间'}<input required value={period[key]}
            pattern={key === 'start' ? '(?:[01][0-9]|2[0-3]):[0-5][0-9]' : '(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)'}
            onChange={event => setPeriods(current => current.map(item => item.id === period.id ? { ...item, [key]: event.target.value } : item))} /></label>)}
          {priceKeys.map(key => <label key={key}>{prices[key]}<input type="number" min="0" step="any" required value={Number.isNaN(period[key]) ? '' : period[key]}
            onChange={event => { const value = event.target.valueAsNumber; setPeriods(current => current.map(item => item.id === period.id ? { ...item, [key]: value } : item)) }} /></label>)}
          <button type="button" onClick={() => setPeriods(current => current.filter(item => item.id !== period.id))}>删除时段</button>
        </fieldset>)}
        <button type="button" disabled={periods.length >= 12} onClick={() => setPeriods(current => [...current, {
          id: Math.max(-1, ...current.map(item => item.id)) + 1, start: '08:00', end: '12:00', price_in: 0, price_out: 0, price_cache_in: 0,
        }])}>添加时段</button>
      </details>
      {kind === 'llm' && <section aria-label="思考与参数">
        <label>思考等级<select value={hasRaw ? 'raw' : effort === 'default' ? '' : effort ?? ''} onChange={event => {
          const level = event.target.value
          const next = withoutReasoning(extra)
          if (level) next.reasoning_effort = level
          if (level) setLevels(current => Array.from(new Set([...current, level])))
          setExtra(next); setRaw(JSON.stringify(next, null, 2)); setRawError('')
        }}><option value="">模型默认（不发送思考参数）</option>
          {off && <option value="none">关闭</option>}
          {effort === 'none' && !off && <option value="none" disabled>旧配置：关闭（此型号未验证）</option>}
          {data.choices.reasoning_levels.filter(level => !['none', 'default'].includes(level) && (levels.includes(level) || level === effort)).map(level => <option key={level}>{level}</option>)}
          {hasRaw && <option value="raw" disabled>沿用厂商原始参数</option>}
        </select></label>
        <p>器官指定的等级优先。声明支持等级不会改变当前选择。</p>
        <details><summary>声明此模型支持的等级</summary>{data.choices.reasoning_levels.filter(level => level !== 'default' && (level !== 'none' || off)).map(level =>
          <label key={level}><input type="checkbox" checked={levels.includes(level)} onChange={event => {
            const checked = event.target.checked
            setLevels(current => checked ? [...new Set([...current, level])] : current.filter(item => item !== level))
          }} />{level}</label>)}</details>
      </section>}
      <details><summary>额外参数</summary>
        <label>额外参数 JSON<textarea value={raw} rows={8} onChange={event => setRaw(event.target.value)} /></label>
        {rawError && <p role="alert">{rawError}</p>}
        <button type="button" onClick={applyExtra}>应用额外参数</button>
        <button type="button" onClick={() => { setRaw(JSON.stringify(extra, null, 2)); setRawError('') }}>放弃参数修改</button>
      </details>
      <label><input type="checkbox" checked={hasTemperature} onChange={event => setHasTemperature(event.target.checked)} />自定义模型温度</label>
      {hasTemperature && <label>模型温度<input name="temperature" type="number" min="0" step="any" defaultValue={before?.temperature ?? 0.7} required /></label>}
      <label><input type="checkbox" checked={hasTokens} onChange={event => setHasTokens(event.target.checked)} />自定义最大 Token</label>
      {hasTokens && <label>最大 Token<input name="max_tokens" type="number" min="1" step="1" defaultValue={before?.max_tokens ?? 2048} required /></label>}
      <label><input name="web_search" type="checkbox" disabled={provider?.protocol !== 'openai_responses'} defaultChecked={before?.web_search ?? false} />启用联网搜索</label>
    </fieldset>
    <div className="models-actions"><button type="button" disabled={editor.busy} onClick={editor.onClose}>取消</button>
      <button type="submit" className="console-primary" disabled={editor.busy || editor.readback}>保存模型</button></div>
  </form></Editor>
}
