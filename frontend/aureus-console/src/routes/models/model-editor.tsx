import { LoadingDots, Badge, Card, Checkbox, Field, FormRow, Grid, IconButton, Inline, Input, RegionFeedback,
  Select, Stack, Switch, Text } from '../../ui'
import { FieldGroup, FieldHeading, OptionRow } from '../../ui/Editing'
import { DEFAULT_TEMPERATURE, Picker, PixelSlider } from '../../ui/editors'
import { useEffect, useEffectEvent, useId, useRef, useState } from 'react'

import { ApiError, apiData, jsonPost } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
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
  none: '关闭', default: '默认', minimal: '极简', low: '低', medium: '中', high: '高', xhigh: '极高', max: '最高',
}

export function reasoningControl(extra: Record<string, unknown>, levels: string[], previous?: string) {
  const { reasoning_effort: effort, ...other } = extra
  const raw = JSON.stringify(withoutReasoning(other)) !== JSON.stringify(other)
  const active = typeof effort === 'string' && !['default', 'none'].includes(effort) ? effort : undefined
  const available = levels.filter(level => level !== 'default' && level !== 'none')
  const preferred = previous && available.includes(previous) ? previous
    : available.includes('high') ? 'high' : available[0]
  return { raw, active, preferred }
}

export function ModelEditor({ before, data, editor, selectedProvider }: {
  editor: EditorProps; before?: Model; data: ModelsView; selectedProvider?: string
}) {
  const defaults = data.defaults.models
  const identifierId = useId()
  const windowInput = useRef<HTMLInputElement>(null)
  const [advanced, setAdvanced] = useState(false)
  const [sendTemperature, setSendTemperature] = useState(before?.send_temperature ?? defaults.send_temperature ?? true)
  const [forceStream, setForceStream] = useState(before?.force_stream ?? defaults.force_stream ?? false)
  const [lastEffort, setLastEffort] = useState<string>()
  const [name, setName] = useState(before?.name ?? '')
  const [providerName, setProvider] = useState(before?.provider ?? selectedProvider ?? data.config.providers[0]?.name ?? '')
  const [identifier, setIdentifier] = useState(before?.identifier ?? '')
  const [kind, setKind] = useState<ModelKind>(before?.kind ?? defaults.kind ?? 'llm')
  const [levels, setLevels] = useState(before?.reasoning_levels ?? defaults.reasoning_levels ?? [])
  const [extra, setExtra] = useState(before?.extra_params ?? {})
  const [extraOpen, setExtraOpen] = useState(false)
  const [periods, setPeriods] = useState(() => (before?.price_periods ?? []).map((period, id) => ({ ...period, id })))
  const [hasTemperature, setHasTemperature] = useState(before?.temperature != null)
  const [hasTokens, setHasTokens] = useState(before?.max_tokens != null)
  const [temperature, setTemperature] = useState(String(before?.temperature ?? DEFAULT_TEMPERATURE))
  const [tokens, setTokens] = useState(String(before?.max_tokens ?? 2048))
  const [vision, setVision] = useState(before?.vision ?? false)
  const [webSearch, setWebSearch] = useState(before?.web_search ?? false)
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
  const reasoning = reasoningControl(extra, levels, lastEffort)
  const catalogState = catalog?.provider === providerName ? catalog : undefined
  async function loadCatalog() {
    catalogRequest.current?.abort()
    const request = new AbortController()
    catalogRequest.current = request
    setCatalog({ provider: providerName, models: catalogState?.models ?? [], busy: true })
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

  function changeEffort(level: string) {
    if (reasoning.active) setLastEffort(reasoning.active)
    const next = withoutReasoning(extra)
    if (level) {
      next.reasoning_effort = level
      setLevels(current => Array.from(new Set([...current, level])))
    }
    setExtra(next)
  }

  function save(form: HTMLFormElement) {
    const fields = new FormData(form)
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
      context_window_tokens: chat && windowTokens !== '' ? Number(windowTokens) : null,
      send_temperature: chat ? sendTemperature : before?.send_temperature ?? defaults.send_temperature ?? true,
      force_stream: chat ? forceStream : before?.force_stream ?? defaults.force_stream ?? false,
      reasoning_levels: levels,
      extra_params: extra,
    }), before ? '模型已保存。' : '模型已添加。')
  }

  const catalogMessage = catalogState?.error || (catalogState && !catalogState.busy && !catalogState.models.length ? '厂商没有返回可选模型。' : '')
  const reasoningChoices = data.choices.reasoning_levels.filter(level =>
    level !== 'default' && level !== 'none' && (levels.includes(level) || level === effort))
  const thinkingHint = reasoning.raw ? '请在额外参数中编辑厂商思考设置。'
    : !reasoning.active && !reasoning.preferred ? '请先在高级设置中声明支持的等级。'
      : off ? '关闭后向模型发送关闭思考指令。' : '关闭后由模型决定是否思考。'
  const keys = Object.keys(extra)
  return <><ModelDialog editor={editor} title={before ? '编辑模型' : '添加模型'} onSubmit={save} submitLabel="保存模型"
    headerAction={<IconButton icon="sliders" label="高级" variant={advanced ? 'primary' : 'default'} aria-pressed={advanced} disabled={editor.busy}
      onClick={() => {
        if (advanced && windowInput.current && !windowInput.current.reportValidity()) return
        setAdvanced(!advanced)
      }} />}>
    <FieldGroup label="基本信息" hideLabel>
      <Grid columns={2} gap="lg">
        <FormRow label="模型名称"><Input name="model_name" value={name} onChange={event => setName(event.target.value)}
          placeholder={formatModelName(providerName, identifier)} /></FormRow>
        <FormRow label="模型厂商">
          <Select value={providerName} options={data.config.providers.map(item => ({ value: item.name, label: item.name }))}
            onChange={event => {
              const nextProvider = event.target.value
              catalogRequest.current?.abort()
              setCatalog(undefined)
              setProvider(nextProvider)
              if (!before && identifier) {
                setName(current => resolveAutoModelName(current, providerName, identifier, nextProvider, identifier, true))
              }
            }} />
        </FormRow>
      </Grid>
      <Stack gap="xs">
        <FieldHeading label="模型标识符" htmlFor={identifierId} actions={<Inline gap="xs">
          <Badge>{providerName}</Badge>
          <IconButton icon="refresh" label={catalogState ? '刷新目录' : '读取目录'} disabled={catalogState?.busy} aria-busy={catalogState?.busy}
            onClick={() => void loadCatalog()} />
        </Inline>} />
        <Grid columns={2} gap="sm">
          <Picker variant="select" label="选择厂商模型" searchLabel="搜索厂商模型" listLabel="厂商可选模型"
            empty={catalogState?.busy && !catalogState.models.length
              ? <LoadingDots label="正在读取目录…" /> : catalogMessage || '没有匹配的模型'}
            options={(catalogState?.models ?? []).map(value => ({ value, label: value, group: '可用模型' }))}
            value={identifier} onOpen={() => {
              if (provider && (!catalogState || catalogState.error)) void loadCatalog()
            }} onChoose={choice => {
              setIdentifier(choice)
              setName(current => resolveAutoModelName(current, providerName, identifier, providerName, choice, !before))
            }} />
          <Input id={identifierId} required value={identifier} placeholder="手动填写模型标识符"
            onChange={event => setIdentifier(event.target.value)} />
        </Grid>
      </Stack>
      <Grid columns={2} gap="lg">
        <Inline gap="sm">
          {chat && <OptionRow label="启用视觉"><Switch name="vision" checked={vision}
            onChange={event => setVision(event.target.checked)} /></OptionRow>}
          {catalogMessage && <RegionFeedback operation="模型目录" announcement={catalogState?.error ? 'alert' : 'status'}
            phase={catalogState?.error ? 'error' : 'idle'} message={catalogMessage} />}
        </Inline>
        <FormRow label="模型类型"><Select value={kind} onChange={event => setKind(event.target.value as ModelKind)}
          options={data.choices.kinds.map(value => ({ value, label: kinds[value] }))} /></FormRow>
      </Grid>
    </FieldGroup>
    <FieldGroup label="默认价格（元 / 百万 Token）">
      <Grid columns={3} gap="sm">{priceKeys.map(key =>
        <Field key={key} label={key === 'price_cache_in' ? '缓存价格' : key === 'price_in' ? '输入价格' : '输出价格'}>
          <Input name={key} type="number" step="any" min="0" placeholder={key === 'price_cache_in' ? '留空按输入价计算' : '留空表示未知'}
            defaultValue={before?.[key] ?? ''} />
        </Field>)}</Grid>
      <Inline justify="between" gap="xs">
        <Text>分时价格（每天，服务器时间）</Text>
        <IconButton icon="plus" label="添加时段" size="sm" disabled={periods.length >= 12} onClick={() => setPeriods(current => [...current, {
          id: Math.max(-1, ...current.map(item => item.id)) + 1, start: '08:00', end: '12:00', price_in: 0, price_out: 0, price_cache_in: 0,
        }])} />
      </Inline>
      {periods.length > 0 && <Text>结束时刻起恢复默认价或接续下一时段。</Text>}
      {periods.map((period, index) => <FieldGroup key={period.id} label={`时段 ${index + 1}`}>
        <Grid columns={2}>
          {(['start', 'end'] as const).map(key => <Field key={key} label={key === 'start' ? '开始' : '结束'}>
            <Input required aria-label={`时段 ${index + 1} ${key === 'start' ? '开始时间' : '结束时间'}`} value={period[key]}
              pattern={key === 'start' ? '(?:[01][0-9]|2[0-3]):[0-5][0-9]' : '(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)'}
              onChange={event => setPeriods(current => current.map(item => item.id === period.id ? { ...item, [key]: event.target.value } : item))} />
          </Field>)}
        </Grid>
        <Grid columns={3}>
          {priceKeys.map(key => <Field key={key} label={prices[key]}>
            <Input aria-label={`时段 ${index + 1} ${prices[key]}`} type="number" min="0" step="any" required
              value={Number.isNaN(period[key]) ? '' : period[key]} onChange={event => {
                const value = event.target.valueAsNumber
                setPeriods(current => current.map(item => item.id === period.id ? { ...item, [key]: value } : item))
              }} />
          </Field>)}
        </Grid>
        <Inline justify="end">
          <IconButton label={`删除时段 ${index + 1}`} icon="trash" variant="danger"
            onClick={() => setPeriods(current => current.filter(item => item.id !== period.id))} />
        </Inline>
      </FieldGroup>)}
    </FieldGroup>
    {(inactiveGeneration || (!search && before?.web_search)) && <Text>已保留旧设置，切回兼容的类型和协议后生效。</Text>}
    {chat && <FieldGroup label="模型能力" hideLabel>
      <Grid columns={3}>
        <Card variant="option">
          <OptionRow label="启用思考" description={reasoning.raw || (!reasoning.preferred && !reasoning.active) ? thinkingHint : undefined}>
            <Switch checked={Boolean(reasoning.active)} title={thinkingHint}
              disabled={reasoning.raw || (!reasoning.preferred && !reasoning.active)}
              onChange={event => changeEffort(event.target.checked ? reasoning.preferred! : off ? 'none' : '')} />
          </OptionRow>
        </Card>
        <Card variant="option">
          <Field label="思考等级">
            <Select value={reasoning.raw ? 'raw' : effort === 'default' ? '' : effort ?? ''}
              disabled={reasoning.raw} title="器官设置的思考等级优先。"
              options={[
                { value: '', label: '模型默认' },
                ...(off ? [{ value: 'none', label: '关闭' }] : effort === 'none'
                  ? [{ value: 'none', disabled: true, label: '旧配置：关闭（此型号未验证）' }] : []),
                ...reasoningChoices.map(value => ({ value, label: reasoningLevelLabels[value] ?? value })),
                ...(reasoning.raw ? [{ value: 'raw', label: '沿用厂商原始参数', disabled: true }] : []),
              ]}
              onChange={event => changeEffort(event.target.value)} />
          </Field>
        </Card>
        <Card variant="option">
          <OptionRow label="启用联网搜索" description={search ? undefined : '仅支持 OpenAI Responses 协议。'}>
            <Switch name="web_search" disabled={!search} checked={search && webSearch}
              onChange={event => setWebSearch(event.target.checked)} />
          </OptionRow>
        </Card>
      </Grid>
      {advanced && <Card variant="accent">
        <OptionRow label="强制流式输出">
          <Switch name="force_stream" checked={forceStream} onChange={event => setForceStream(event.target.checked)} />
        </OptionRow>
        <OptionRow label="发送温度参数" description="关闭后省略模型和器官的温度设置。">
          <Switch name="send_temperature" checked={sendTemperature} onChange={event => setSendTemperature(event.target.checked)} />
        </OptionRow>
        <Grid columns={2} gap="sm">
          <Field label="上下文总窗口（Token）" description={detectedWindow
            ? `本地目录估算为 ${detectedWindow} Token。` : sameModel ? '本地目录未识别此型号。' : '包含输入和输出。'}>
            <Input ref={windowInput} name="context_window_tokens" type="number" min="1" step="1" placeholder="留空自动识别"
              value={windowTokens} onChange={event => setWindowTokens(event.target.value)} />
          </Field>
          <FieldGroup label="声明此模型支持的等级">
            <Inline>{data.choices.reasoning_levels.filter(level => level !== 'default' && (level !== 'none' || off)).map(level =>
              <Checkbox key={level} checked={levels.includes(level)} label={reasoningLevelLabels[level] ?? level}
                onCheckedChange={checked => setLevels(current => checked ? [...new Set([...current, level])] : current.filter(item => item !== level))} />)}
            </Inline>
          </FieldGroup>
        </Grid>
      </Card>}
    </FieldGroup>}
    {kind === 'image_embedding' && <Field label="图片输入格式">
      <Select value={String(extra.image_embedding_input ?? '')}
        options={[{ value: '', label: 'Jina 图片对象' }, { value: '{data_uri}', label: 'OpenAI 兼容图片地址（data URI）' }]}
        onChange={event => {
          const next = { ...extra }
          if (event.target.value) next.image_embedding_input = event.target.value
          else delete next.image_embedding_input
          setExtra(next)
        }} />
    </Field>}
    {!chat && kind !== 'reranker' && keys.some(key => kind !== 'image_embedding' || key !== 'image_embedding_input') &&
      <Text>当前类型不使用的额外参数仍会保留。</Text>}
    {chat && <FieldGroup label="生成参数" hideLabel>
      <Grid columns={2}>
        <Card variant="option">
          <OptionRow label="自定义模型温度">
            <Switch checked={hasTemperature} title="模型温度优先于器官温度。"
              onChange={event => setHasTemperature(event.target.checked)} />
          </OptionRow>
          {hasTemperature && <>
            <Field label="模型温度"><Input name="temperature" type="number" min="0" step="any"
              value={temperature} onChange={event => setTemperature(event.target.value)} required /></Field>
            <PixelSlider label="模型温度滑块" value={temperature === '' ? null : Number(temperature)}
              onCommit={next => setTemperature(String(next))} disabled={editor.busy} />
          </>}
        </Card>
        <Card variant="option">
          <OptionRow label="自定义输出上限">
            <Switch checked={hasTokens} title="器官设置的输出上限优先。"
              onChange={event => setHasTokens(event.target.checked)} />
          </OptionRow>
          {hasTokens && <Field label="输出上限（Token）"><Input name="max_tokens" type="number" min="1" step="1"
            value={tokens} onChange={event => setTokens(event.target.value)} required /></Field>}
        </Card>
      </Grid>
    </FieldGroup>}
    {(chat || kind === 'reranker') && <FieldGroup label="额外参数">
      <Inline justify="between" wrap={false}>
        <Text>{keys.length ? `已配置 ${keys.length} 个参数` : '未配置额外参数'}</Text>
        <IconButton icon="edit" label="编辑额外参数" onClick={() => setExtraOpen(true)} />
      </Inline>
      {keys.length > 0 && <Inline aria-label="已应用额外参数" gap="xs">
        {keys.slice(0, 5).map(key => <Badge key={key}>{key}</Badge>)}
        {keys.length > 5 && <Badge>另 {keys.length - 5} 项</Badge>}
      </Inline>}
    </FieldGroup>}
  </ModelDialog>
    {extraOpen && <ExtraParamsEditor initial={extra} levels={data.choices.reasoning_levels} onClose={() => setExtraOpen(false)} onApply={applyExtra} />}
  </>
}
