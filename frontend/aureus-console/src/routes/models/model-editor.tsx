import { Button, IconButton, Input, Select, Switch } from '../../ui'
import { useEffect, useEffectEvent, useRef, useState, type ComponentPropsWithoutRef, type FormEvent } from 'react'

import { ApiError, apiData, jsonPost } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import { Icon } from '../../ui/icons/Icon'
import { CatalogPicker } from './catalog-picker'
import type { EditorProps } from './editor'
import { ExtraParamsEditor, type JsonObject } from './extra-params'
import { ModelDialog } from './model-dialog'
import { saveModel, type Model, type ModelKind, type ModelsView, type Provider } from './models-data'

import { withoutReasoning } from './route-impact'
export { withoutReasoning } from './route-impact'

export function formatModelName(providerName: string, identifier: string) {
  return providerName ? `[${providerName}]${identifier}` : identifier
}

/** Update an empty or previously auto-generated model name without overwriting custom input. */
export function resolveAutoModelName(
  currentName: string,
  previousProvider: string,
  previousIdentifier: string,
  nextProvider: string,
  nextIdentifier: string,
  isAdding: boolean,
) {
  const nextDefault = formatModelName(nextProvider, nextIdentifier)
  if (!currentName.trim()) return nextDefault
  if (isAdding && previousIdentifier && currentName === formatModelName(previousProvider, previousIdentifier)) {
    return nextDefault
  }
  return currentName
}

export function allowsReasoningOff(data: ModelsView, provider: Provider | undefined, identifier: string) {
  const verified = provider && data.choices.reasoning_off[provider.protocol]
  if (!provider || !verified?.identifiers.includes(identifier)) return false
  if (!provider.base_url) return true
  try { const url = new URL(provider.base_url); return url.protocol === 'https:' && url.host === verified.hostname }
  catch { return false }
}

export function generationFields(kind: ModelKind, provider: Provider | undefined, fields: FormData, before?: Model) {
  const chat = kind === 'llm'
  const value = (key: 'temperature' | 'max_tokens') => chat
    ? fields.has(key) && fields.get(key) !== '' ? Number(fields.get(key)) : null
    : before?.[key] ?? null
  return { temperature: value('temperature'), max_tokens: value('max_tokens'),
    web_search: chat && provider?.protocol === 'openai_responses' ? fields.has('web_search') : before?.web_search ?? false }
}

const prices = { price_in: '输入价', price_out: '输出价', price_cache_in: '缓存输入价' } as const
const priceKeys = Object.keys(prices) as (keyof typeof prices)[]
const kinds = { llm: '语言模型', embedding: '文本嵌入', image_embedding: '图片嵌入', transcription: '语音转录', reranker: '重排序' }
const reasoningLevelLabels: Record<string, string> = {
  none: '关闭', default: '默认', minimal: '极简', low: '低', medium: '中', high: '高', xhigh: '极高',
}

function ModelSwitch({ title, description, ...input }: ComponentPropsWithoutRef<'input'> & { title: string; description: string }) {
  return <div className={`models-model-switch${input.disabled ? ' is-disabled' : ''}`}>
    <div><strong>{title}</strong><small>{description}</small></div>
    <Switch className="models-model-toggle" {...input} aria-label={title} />
  </div>
}

export function ModelEditor({ before, data, ...editor }: EditorProps & { before?: Model; data: ModelsView }) {
  const defaults = data.defaults.models
  const [name, setName] = useState(before?.name ?? '')
  const [providerName, setProvider] = useState(before?.provider ?? data.config.providers[0]?.name ?? '')
  const [identifier, setIdentifier] = useState(before?.identifier ?? '')
  const [kind, setKind] = useState<ModelKind>(before?.kind ?? defaults.kind ?? 'llm')
  const [levels, setLevels] = useState(before?.reasoning_levels ?? defaults.reasoning_levels ?? [])
  const [extra, setExtra] = useState(before?.extra_params ?? {})
  const [extraOpen, setExtraOpen] = useState(false)
  const [periods, setPeriods] = useState(() => (before?.price_periods ?? []).map((period, id) => ({ ...period, id })))
  const [hasTemperature, setHasTemperature] = useState(before?.temperature != null)
  const [hasTokens, setHasTokens] = useState(before?.max_tokens != null)
  const [windowTokens, setWindowTokens] = useState(String(before?.context_window_tokens ?? ''))
  const [catalog, setCatalog] = useState<{ provider: string; models: string[]; error?: string; busy?: boolean }>()
  const catalogRequest = useRef<AbortController>(null)
  const provider = data.config.providers.find(item => item.name === providerName)
  const chat = kind === 'llm'
  const sameModel = before?.kind === 'llm' && before.identifier === identifier.trim() && before.provider === providerName
  const detectedWindow = sameModel && data.detected_context_windows?.[before.name]
  const search = chat && provider?.protocol === 'openai_responses'
  const inactiveGeneration = !chat && (before?.temperature != null || before?.max_tokens != null || levels.length > 0)
  const off = allowsReasoningOff(data, provider, identifier.trim())
  const effort = extra.reasoning_effort as string | undefined
  const hasRaw = !effort && JSON.stringify(extra) !== JSON.stringify(withoutReasoning(extra))
  const catalogState = catalog?.provider === providerName ? catalog : undefined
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
      if (!request.signal.aborted) {
        const unavailable = error instanceof ApiError && ((error.status === 404 && error.message === 'Not Found')
          || (error.status === 405 && error.message === 'Method Not Allowed'))
        setCatalog({ provider: providerName, models: [], error: unavailable
          ? '当前 Aureus 进程未加载模型目录接口，请重启 Aureus 后再试。'
          : error instanceof Error ? error.message : '目录读取失败。' })
      }
    }
  }

  const loadInitialCatalog = useEffectEvent(() => {
    if (!before && provider) void loadCatalog()
  })
  useEffect(() => {
    loadInitialCatalog()
    return () => catalogRequest.current?.abort()
  }, [])

  function applyExtra(next: JsonObject) {
    if (next.reasoning_effort === '' || next.reasoning_effort === null) delete next.reasoning_effort
    setExtra(next)
    const level = next.reasoning_effort
    if (chat && typeof level === 'string' && level !== 'default' && (level !== 'none' || off)) setLevels(current => [...new Set([...current, level])])
    setExtraOpen(false)
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const number = (key: string) => fields.get(key) == null || fields.get(key) === '' ? null : Number(fields.get(key))
    if (!identifier.trim()) { editor.onError('请填写模型标识符。'); return }
    if (extraOpen) {
      editor.onError('请先应用额外参数，或放弃未应用的参数修改。'); return
    }
    editor.onSave(saveModel(before, {
      name: name.trim() || formatModelName(providerName, identifier.trim()), identifier: identifier.trim(), provider: providerName, kind,
      enabled: before?.enabled ?? defaults.enabled ?? true, vision: kind === 'llm' && fields.has('vision'),
      price_in: number('price_in'), price_out: number('price_out'), price_cache_in: number('price_cache_in'),
      price_periods: periods.map(({ id: _id, ...period }) => period).sort((left, right) => left.start.localeCompare(right.start)),
      ...generationFields(kind, provider, fields, before),
      context_window_tokens: chat ? number('context_window_tokens') : null,
      reasoning_levels: levels,
      extra_params: extra,
    }), before ? '模型已保存。' : '模型已添加。')
  }

  return <><ModelDialog {...editor} title={before ? '编辑模型' : '添加模型'} onSubmit={save} actions={<>
    <Button type="button" disabled={editor.busy} onClick={editor.onClose}>取消</Button>
    <Button type="submit" aria-label="保存模型" variant="primary" disabled={editor.busy || editor.readback}>保存模型</Button>
  </>}>
    <fieldset disabled={editor.busy} className="models-model-fields">
      <section className="models-model-section" aria-label="基本信息"><h3>基本信息</h3><div className="models-model-grid">
      <label><span>模型名称</span><Input name="model_name" value={name} onChange={event => setName(event.target.value)} placeholder={formatModelName(providerName, identifier)} /></label>
      <label><span>模型厂商</span><Select value={providerName} onChange={event => {
        const nextProvider = event.target.value
        catalogRequest.current?.abort()
        setCatalog(undefined)
        setProvider(nextProvider)
        if (!before && identifier) {
          setName(current => resolveAutoModelName(current, providerName, identifier, nextProvider, identifier, true))
        }
      }}>
        {data.config.providers.map(item => <option key={item.name}>{item.name}</option>)}
      </Select></label></div>
      <div className="models-model-grid"><div className="models-model-full"><label><span>模型标识符</span><Input required value={identifier} placeholder="从厂商目录选择，或手动填写" onChange={event => setIdentifier(event.target.value)} /></label>
        <div className="models-model-catalog">
          <CatalogPicker models={catalogState?.models ?? []} current={identifier} onChoose={choice => {
            setIdentifier(choice)
            setName(current => resolveAutoModelName(current, providerName, identifier, providerName, choice, !before))
          }} />
          <IconButton icon="refresh" label={catalogState ? '刷新目录' : '读取目录'} disabled={catalogState?.busy} onClick={() => void loadCatalog()} />
        </div>
        {catalogState?.busy && <p role="status">正在读取目录…</p>}
        {catalogState?.error && <p role="alert">{catalogState.error} 可以手动填写标识符。</p>}
        {catalogState && !catalogState.busy && !catalogState.error && !catalogState.models.length && <p role="status">厂商没有返回可选模型。</p>}
      </div></div>
      <div className="models-model-grid"><label><span>模型类型</span><Select value={kind} onChange={event => setKind(event.target.value as ModelKind)}>{data.choices.kinds.map(value => <option key={value} value={value}>{kinds[value]}</option>)}</Select></label>
        {chat && <label><span>上下文总窗口（Token）</span>
          <Input name="context_window_tokens" type="number" min="1" step="1" placeholder="留空自动识别"
            aria-describedby="model-window-hint" value={windowTokens} onChange={event => setWindowTokens(event.target.value)} />
        </label>}
      </div>
      {chat && <span id="model-window-hint" className="models-model-hint">
        {detectedWindow ? `本地目录估算为 ${detectedWindow} Token。` : sameModel ? '本地目录未识别此型号。' : '保存后按型号识别窗口。'}
        留空自动识别，手动填写时请包含输入和输出。规划时会预留输出空间。
      </span>}
      {kind === 'llm' && <ModelSwitch title="启用视觉" description="仅语言模型可以开启。" name="vision" defaultChecked={before?.vision ?? false} />}
      </section>
      <section className="models-model-section" aria-label="默认价格"><div className="models-model-section-head"><h3>默认价格</h3><span className="models-model-hint">元 / 百万 token</span></div>
        <div className="models-model-grid three">{priceKeys.map(key => <label key={key}><span>{key === 'price_cache_in' ? '缓存价格' : key === 'price_in' ? '输入价格' : '输出价格'}（¥/M token）</span><Input name={key} type="number" step="any" min="0" placeholder={key === 'price_cache_in' ? '留空按输入价计算' : '留空表示未知'} defaultValue={before?.[key] ?? ''} /></label>)}</div>
      </section>
      <section className="models-model-section" aria-label="分时价格"><div className="models-model-section-head"><div><h3>分时价格</h3><span className="models-model-hint">每日 · 服务器本地时间 · 左闭右开 · 未命中时段使用默认价格</span></div>
        <Button type="button" className="models-model-small" disabled={periods.length >= 12} onClick={() => setPeriods(current => [...current, {
          id: Math.max(-1, ...current.map(item => item.id)) + 1, start: '08:00', end: '12:00', price_in: 0, price_out: 0, price_cache_in: 0,
        }])}><ShellIcon name="plus" />添加时段</Button></div>
        <div className="models-model-periods">{!periods.length && <p className="models-model-note">未配置分时价格，所有时间使用默认价格。</p>}
        {periods.map((period, index) => <fieldset key={period.id} className="models-model-period" aria-label={`时段 ${index + 1}`}>
          {(['start', 'end'] as const).map(key => <label key={key}><span>{key === 'start' ? '开始' : '结束'}</span><Input required aria-label={`时段 ${index + 1} ${key === 'start' ? '开始时间' : '结束时间'}`} value={period[key]}
            pattern={key === 'start' ? '(?:[01][0-9]|2[0-3]):[0-5][0-9]' : '(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)'}
            onChange={event => setPeriods(current => current.map(item => item.id === period.id ? { ...item, [key]: event.target.value } : item))} /></label>)}
          {priceKeys.map(key => <label key={key}><span>{prices[key]}</span><Input aria-label={`时段 ${index + 1} ${prices[key]}`} type="number" min="0" step="any" required value={Number.isNaN(period[key]) ? '' : period[key]}
            onChange={event => { const value = event.target.valueAsNumber; setPeriods(current => current.map(item => item.id === period.id ? { ...item, [key]: value } : item)) }} /></label>)}
          <Button type="button" className="models-model-small" aria-label={`删除时段 ${index + 1}`} onClick={() => setPeriods(current => current.filter(item => item.id !== period.id))}>
            <Icon name="trash" /></Button>
        </fieldset>)}
        </div></section>
      {(inactiveGeneration || (!search && before?.web_search)) && <p className="models-model-note">
        已保留旧设置，当前类型或协议不使用{inactiveGeneration && '温度、回复上限和思考等级'}{inactiveGeneration && !search && before?.web_search && '、'}{!search && before?.web_search && '联网搜索'}。</p>}
      {(chat || kind === 'reranker') && <section className="models-model-section" aria-label="思考与参数"><h3>{chat ? '思考与参数' : '重排序参数'}</h3>
        {chat && <><label><span>思考等级</span><Select value={hasRaw ? 'raw' : effort === 'default' ? '' : effort ?? ''} onChange={event => {
          const level = event.target.value
          const next = withoutReasoning(extra)
          if (level) next.reasoning_effort = level
          if (level) setLevels(current => Array.from(new Set([...current, level])))
          setExtra(next)
        }}><option value="">模型默认（不发送思考参数）</option>
          {off && <option value="none">关闭</option>}
          {effort === 'none' && !off && <option value="none" disabled>旧配置：关闭（此型号未验证）</option>}
          {data.choices.reasoning_levels.filter(level => !['none', 'default'].includes(level) && (levels.includes(level) || level === effort)).map(level => <option key={level} value={level}>{reasoningLevelLabels[level] ?? level}</option>)}
          {hasRaw && <option value="raw" disabled>沿用厂商原始参数</option>}
        </Select></label>
        <span className="models-model-hint">器官选择的等级优先。要配置更多等级，请先声明模型支持的等级。</span>
        <details className="models-model-levels"><summary>声明此模型支持的等级</summary><div>{data.choices.reasoning_levels.filter(level => level !== 'default' && (level !== 'none' || off)).map(level =>
          <label key={level}><input type="checkbox" checked={levels.includes(level)} onChange={event => {
            const checked = event.target.checked
            setLevels(current => checked ? [...new Set([...current, level])] : current.filter(item => item !== level))
          }} />{reasoningLevelLabels[level] ?? level}</label>)}</div></details>
        <code className="models-model-effort">{effort && effort !== 'default' ? `思考等级：${reasoningLevelLabels[effort] ?? effort}` : hasRaw ? '沿用额外参数中的厂商思考配置' : '不发送思考参数'}</code></>}
        <Button type="button" aria-label="编辑额外参数" onClick={() => setExtraOpen(true)}>{Object.keys(extra).length ? `已配置 ${Object.keys(extra).length} 个参数` : '未配置额外参数'}</Button>
        <div className="models-model-extra-keys" aria-label="已应用额外参数">{Object.keys(extra).slice(0, 5).map(key => <code key={key}>{key}</code>)}{Object.keys(extra).length > 5 && <span>…</span>}</div>
      </section>}
      {kind === 'image_embedding' && <label>图片输入格式<Select value={String(extra.image_embedding_input ?? '')}
        onChange={event => {
          const next = { ...extra }
          if (event.target.value) next.image_embedding_input = event.target.value
          else delete next.image_embedding_input
          setExtra(next)
        }}><option value="">Jina 图片对象</option><option value="{data_uri}">OpenAI 兼容图片地址（data URI）</option></Select></label>}
      {!chat && kind !== 'reranker' && Object.keys(extra).some(key => kind !== 'image_embedding' || key !== 'image_embedding_input') &&
        <p className="models-model-note">当前类型不使用的额外参数仍会保留。</p>}
      {chat && <section className="models-model-section" aria-label="生成参数"><h3>生成参数</h3><div className="models-model-grid">
      <div className="models-model-parameter"><ModelSwitch title="自定义模型温度" description="关闭时使用模型厂商默认值。" checked={hasTemperature} onChange={event => setHasTemperature(event.target.checked)} />
      {hasTemperature && <label><span>模型温度</span><Input name="temperature" type="number" min="0" step="any" defaultValue={before?.temperature ?? 0.7} required /></label>}</div>
      <div className="models-model-parameter"><ModelSwitch title="自定义输出上限" description="器官设置优先。关闭时沿用额外参数或厂商默认值。" checked={hasTokens} onChange={event => setHasTokens(event.target.checked)} />
      {hasTokens && <label><span>输出上限（Token）</span><Input name="max_tokens" type="number" min="1" step="1" defaultValue={before?.max_tokens ?? 2048} required /></label>}</div></div>
      {search && <ModelSwitch title="启用联网搜索" description="给支持的协议添加原生 web_search 工具。" name="web_search" defaultChecked={before?.web_search ?? false} />}
      </section>}
    </fieldset>
  </ModelDialog>
    {extraOpen && <ExtraParamsEditor initial={extra} levels={data.choices.reasoning_levels} onClose={() => setExtraOpen(false)} onApply={applyExtra} />}
  </>
}
