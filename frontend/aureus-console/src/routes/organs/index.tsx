import { LoadingDots, Badge, Card, CardHeading, Destination, Drawer, EmptyState, Field, Grid, IconButton,
  Inline, Input, RegionFeedback, Select, SettingsPage, Stack, Text } from '../../ui'
import { DEFAULT_TEMPERATURE, OrderedList, Picker, PixelSlider } from '../../ui/editors'
import { FlowBoard } from '../../ui/FlowBoard'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { organLabel } from '../../lib/organ-labels'
import { queryKeys } from '../../lib/query'
import { runActiveRequest } from '../../lib/wait'
import { PromptPreview } from '../prompts/prompt-preview'
import { EDIT_DELAY } from '../config/runtime-draft'
import { bindOrgan, modelsOptions, queueModelsEdit, sameModelsValue, type ModelsView, type Organ } from '../models/models-data'
import { allowedEfforts, asOrgan, availableModels, chatOrgan, embeddingOrgan, missingBindings,
  moveBinding, orderedBindings, organConnections, organNames, reasoningLabels, routeStatus } from './organ-data'
import { HeartbeatFlow, IndexProgress, organError, PlannerTools } from './organ-details'

interface Dialog { name: string; value: Organ; revision: number; pending: boolean; failure?: string; restart?: boolean }

export default function OrgansPage() {
  const client = useQueryClient()
  const models = useQuery(modelsOptions)
  const [dialog, renderDialog] = useState<Dialog>()
  const editor = useRef<Dialog>(undefined)
  const [tools, setTools] = useState('')
  const [preview, setPreview] = useState('')
  const revision = useRef(0)
  const denied = models.error instanceof ApiError && [401, 403].includes(models.error.status)
  const data = denied ? undefined : models.data

  function setDialog(next: Dialog | undefined) {
    editor.current = next
    renderDialog(next)
  }

  useEffect(() => {
    if (!denied) return
    setDialog(undefined)
    setPreview('')
    setTools('')
  }, [denied])

  function openOrgan(name: string) {
    if (!data || models.error) return
    setDialog({ name, value: asOrgan(data, name), revision: ++revision.current, pending: false })
  }

  const linked = useRef(false)
  useEffect(() => {
    if (!data || linked.current) return
    linked.current = true
    const name = new URLSearchParams(location.search).get('organ')
    if (name && organNames(data).includes(name)) openOrgan(name)
  }, [data])

  async function save(update: (organ: Organ) => Organ) {
    const current = editor.current
    const session = getAuth()
    if (!current || !data || current.failure || session.mode !== 'ready') return
    const value = update(current.value)
    if (sameModelsValue(value, current.value)) return
    const next = { ...current, value, pending: true, revision: ++revision.current }
    const live = () => getAuth() === session && editor.current?.revision === next.revision
    setDialog(next)
    try {
      const result = await runActiveRequest(() => queueModelsEdit(client, data.config, bindOrgan(next.name, () => value, current.value)), 'save')
      if (!live()) return
      void client.invalidateQueries({ queryKey: queryKeys.overview })
      setDialog({ ...next, value: asOrgan(result.data, next.name), pending: false, restart: result.reply.restart_required })
    } catch (error) {
      if (live()) setDialog({ ...next, pending: false, failure: organError(error) })
    }
  }

  async function reread() {
    const current = editor.current
    if (!current || current.pending) return
    const session = getAuth()
    const next = { ...current, pending: true, revision: ++revision.current }
    const live = () => getAuth() === session && editor.current?.revision === next.revision
    setDialog(next)
    try {
      const latest = await runActiveRequest(() => client.fetchQuery({ ...modelsOptions, staleTime: 0 }))
      if (live()) setDialog({ name: next.name, value: asOrgan(latest, next.name), revision: next.revision, pending: false })
    } catch (error) {
      if (live()) setDialog({ ...next, pending: false, failure: organError(error) })
    }
  }

  const names = data ? organNames(data) : []
  const edges = data ? organConnections(data.organ_connections) : []
  const unconfigured = names.filter(name => asOrgan(data!, name).models.length === 0).length
  const missingCount = names.filter(name => missingBindings(data!.config, asOrgan(data!, name)).length > 0).length
  const reload = () => void runActiveRequest(() => models.refetch())
  return <SettingsPage title="器官" headingId="organs-title"
    actions={<IconButton icon="refresh" label="刷新器官" variant="toolbar" disabled={models.isFetching} onClick={reload} />}
    dialogs={data && <>
      {dialog && <OrganEditor key={dialog.name} view={data} dialog={dialog} sync={() => openOrgan(dialog.name)}
        close={() => setDialog(undefined)} change={update => void save(update)} reread={() => void reread()}
        preview={() => setPreview(dialog.name)} tools={() => setTools(dialog.name)} />}
      {preview && <PromptPreview organ={preview} nested close={() => setPreview('')} />}
      {tools && <PlannerTools organ={tools} close={() => setTools('')} />}
    </>}>
    {models.isPending && <LoadingDots label="正在读取模型与器官配置…" />}
    {data && <>
      <Inline gap="sm">
        {!data.exists && <Badge>使用默认配置</Badge>}
        {unconfigured > 0 && <Badge tone="warn">{unconfigured} 个器官未配置模型</Badge>}
        {missingCount > 0 && <Badge tone="danger">{missingCount} 个器官的模型引用失效</Badge>}
      </Inline>
      {names.length ? <FlowBoard title="器官配置与调用关系" label="器官逻辑流向"
        core={{ label: 'CORE', detail: '总控调度' }} edges={edges}
        legend={{ call: '核心调用', return: '器官返回', relay: '经核心衔接' }}
        nodes={names.map(name => {
          const organ = asOrgan(data, name)
          const detail = routeStatus(data, name, organ)
          return { id: name, label: organLabel(name), detail,
            tone: detail === '无可用路线' || detail === '部分路线可用' ? 'danger' : organ.models.length ? 'ok' : 'warn' }
        })}
        layoutKey="aureus.organ-layout.v1" onOpen={openOrgan}
        help="点击器官配置模型。拖动节点或用方向键调整布局。"
        actions={<Destination to="/config" search={{ focus: 'exploration.search_provider' }}>配置网页搜索</Destination>} />
        : <EmptyState title="没有可显示的器官。" />}
      {data.warnings.map(warning => <Text role="status" key={warning}>{warning}</Text>)}
    </>}
    {models.error && <RegionFeedback operation="器官配置" phase="error" announcement="alert"
      message={organError(models.error)} action={{ label: '重新读取配置', pending: models.isFetching, onClick: reload }} />}
    {data && <HeartbeatFlow />}
  </SettingsPage>
}

function OrganEditor({ view, dialog, sync, close, change, reread, preview, tools }: {
  view: ModelsView; dialog: Dialog; sync: () => void
  close: () => void; change: (update: (organ: Organ) => Organ) => void; reread: () => void; preview: () => void; tools: () => void
}) {
  const { name, value: organ, pending, failure, revision } = dialog
  const retry = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    // A rejected edit disables the focused control. Keep recovery inside this drawer.
    if (failure && document.activeElement?.matches('body, dialog, :disabled')) retry.current?.focus()
  }, [failure])
  const [editingNumbers, setEditingNumbers] = useState(new Set<string>())
  function editing(key: string, active: boolean) {
    setEditingNumbers(previous => {
      const next = new Set(previous)
      if (active) next.add(key)
      else next.delete(key)
      return next
    })
  }
  const blocked = Boolean(failure)
  const choices = allowedEfforts(view, organ, name)
  const missing = missingBindings(view.config, organ)
  const locked = pending || editingNumbers.size > 0
  useLayoutEffect(() => {
    // Adopt background changes only while the drawer has no draft or write in progress.
    if (!locked && !blocked && !sameModelsValue(asOrgan(view, name), organ)) sync()
  }, [view, name, organ, locked, blocked, sync])
  const unsupported = organ.reasoning_effort && organ.reasoning_effort !== 'default' &&
    !choices.includes(organ.reasoning_effort) ? organ.reasoning_effort : undefined
  const embedding = embeddingOrgan(name)
  return <Drawer title={organLabel(name)} open dismissible={!locked} onOpenChange={close}
    size={embedding ? 'wide' : undefined}
    headerAction={<IconButton icon="close" label="关闭编辑" disabled={locked} autoFocus onClick={close} />}>
    <Stack>
      {(failure || locked || dialog.restart) && <RegionFeedback operation="器官编辑" announcement={failure ? 'alert' : 'status'}
        phase={failure ? 'error' : pending ? 'pending' : 'idle'}
        message={failure ? failure + ' 未自动重试。' : pending ? '正在核对最新器官配置…'
          : editingNumbers.size ? '数值尚未保存。' : '重启程序后生效。'}
        action={failure ? { label: '放弃草稿并重新读取', pending, onClick: reread, ref: retry } : undefined} />}
      <Grid minItemWidth="20rem">
        <Stack role="group" aria-label="有序模型绑定">
          {(organ.models.length > 0 || view.applied_organs) && <Inline gap="sm">
            {organ.models.length > 0 && <Badge>{routeStatus(view, name, organ)}</Badge>}
            {view.applied_organs && <Badge>{view.applied_organs.includes(name) ? '运行中已接管' : '运行中未接管'}</Badge>}
          </Inline>}
          {name === 'focus' && <Text>从当前页筛选值得记住的消息。</Text>}
          <OrderedList label="绑定顺序" disabled={blocked}
            items={orderedBindings(view, name, organ)}
            onMove={(from, to) => change(current => ({ ...current, models: moveBinding(current.models, from, to) }))}
            onRemove={index => change(current => ({ ...current, models: current.models.filter((_, row) => row !== index) }))}
            empty={<EmptyState compact title={name === 'focus'
              ? '未独立绑定时，依次使用 fast_model、utils。' : organLabel(name) + '未配置模型'} />} />
          {missing.length > 0 && <Text role="alert">模型引用失效，请手动替换或移除。</Text>}
          <Inline justify="end" align="start" gap="sm" wrap={false}>
            <Picker icon="plus" label="添加模型" searchLabel="搜索模型名称或模型厂商" listLabel="添加模型"
              empty="没有匹配的模型" disabled={blocked}
              options={availableModels(view, name, organ).flatMap(({ provider, models }) =>
                models.map(model => ({ label: model.name, value: model.name, group: provider })))}
              onChoose={model => change(current => ({ ...current, models: [...current.models, model] }))} />
            <IconButton icon="broom" label="清空模型" disabled={blocked || !organ.models.length}
              onClick={() => change(current => ({ ...current, models: [] }))} />
          </Inline>
          {chatOrgan(name) ? <>
            <Field label="思考等级"><Select value={organ.reasoning_effort ?? ''} disabled={blocked}
              options={[
                { value: '', label: '继承模型配置' }, { value: 'default', label: '模型默认（不发送思考参数）' },
                ...choices.map(level => ({ value: level, label: reasoningLabels[level] ?? level })),
                ...(unsupported ? [{ value: unsupported, label: '旧配置：' + (reasoningLabels[unsupported] ?? unsupported) + '（模型不支持）', disabled: true }] : []),
              ]}
              onChange={event => { const value = event.currentTarget.value || null; change(current => ({ ...current, reasoning_effort: value })) }} /></Field>
            <OrganNumber label="温度" value={organ.temperature} minimum={0} blocked={blocked}
              editing={active => editing('temperature', active)} submit={value => change(current => ({ ...current, temperature: value }))} />
            <PixelSlider label="温度滑块" value={organ.temperature} disabled={blocked || editingNumbers.has('temperature')}
              onCommit={temperature => change(current => ({ ...current, temperature }))} />
            <OrganNumber label="单次回复 token 上限" value={organ.max_tokens} minimum={1} blocked={blocked}
              editing={active => editing('max_tokens', active)} submit={value => change(current => ({ ...current, max_tokens: value }))} />
          </> : (organ.temperature != null || organ.max_tokens != null || organ.reasoning_effort) &&
            <Text>旧生成参数已保留，此器官不使用这些参数。</Text>}
          {(chatOrgan(name) || name === view.planner_organ) && <Inline justify="end" gap="sm">
            {chatOrgan(name) && <IconButton icon="eye" label="预览完整提示词" disabled={pending || blocked} onClick={preview} />}
            {name === view.planner_organ && <IconButton icon="list" label="工具列表" disabled={pending} onClick={tools} />}
          </Inline>}
        </Stack>
        {embedding && <Card role="region" aria-label="当前嵌入统计">
          <Stack aria-live="polite">
            <CardHeading title="当前嵌入统计" />
            {pending || blocked ? <Text role="status">模型配置改动尚未确认，未显示旧索引统计。</Text>
              : <IndexProgress organ={name} revision={revision} />}
          </Stack>
        </Card>}
      </Grid>
    </Stack>
  </Drawer>
}

function OrganNumber({ label, value, minimum, blocked, editing, submit }: {
  label: string; value: number | null; minimum: number; blocked: boolean
  editing: (active: boolean) => void; submit: (value: number | null) => void
}) {
  const field = useRef<HTMLInputElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const [dirty, setDirty] = useState(false)
  const [invalid, setInvalid] = useState(false)
  useEffect(() => () => clearTimeout(timer.current), [])
  useEffect(() => {
    if (!dirty && field.current) field.current.value = value == null ? '' : String(value)
  }, [value, dirty])
  function reset() {
    clearTimeout(timer.current)
    setDirty(false)
    setInvalid(false)
    editing(false)
  }
  function flush() {
    const input = field.current
    if (!input?.validity.valid || blocked) return
    const next = input.value === '' ? null : input.valueAsNumber
    reset()
    if (next !== value) submit(next)
  }
  return <>
    <Field label={label} error={invalid && (minimum ? '回复上限请填正整数或留空。' : '温度不能小于 0，可留空。')}>
      <Input ref={field} type="number" min={minimum} step={minimum === 0 ? 'any' : '1'}
      placeholder={minimum === 0 ? String(DEFAULT_TEMPERATURE) : '留空使用模型自己的值'}
      defaultValue={value ?? ''} disabled={blocked} aria-invalid={invalid}
      onChange={event => {
        clearTimeout(timer.current)
        setDirty(true)
        editing(true)
        setInvalid(!event.currentTarget.validity.valid)
        if (event.currentTarget.validity.valid) timer.current = setTimeout(flush, EDIT_DELAY)
      }} onBlur={() => { if (dirty) flush() }} /></Field>
    {dirty && <IconButton icon="close" label={`放弃${label}修改`} type="button" size="sm" onMouseDown={event => event.preventDefault()}
      onClick={reset} />}
  </>
}
