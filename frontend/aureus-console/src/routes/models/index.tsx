import {
  LoadingDots, Badge, Card, CardHeading, EmptyState, FilterBar, IconButton, Inline,
  RegionFeedback, ResourcePage, Select, Stack, Switch, Text,
} from '../../ui'
import { DataTable, DirectoryEditor, type DataColumn } from '../../ui/editors'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { queryKeys } from '../../lib/query'
import { runActiveRequest } from '../../lib/wait'
import { startNoticeTimer } from '../../ui/NoticeCard'
import { ModelConfirmDialog } from './confirm-dialog'
import { ModelEditor } from './model-editor'
import { ModelsReadbackError, modelsOptions, queueModelsEdit, removeModelEntry,
  saveModel, type Model, type ModelsEdit, type ModelsView, type Provider } from './models-data'
import { ProviderEditor } from './provider-editor'
import { affectedRoutes } from './route-impact'
import { ProbeNotices, useModelProbes } from './probes'

type Draft = { view: ModelsView } & ({ type: 'provider'; before?: Provider } | { type: 'model'; before?: Model; provider?: string })

const kindLabels = { llm: '语言模型', embedding: '文本嵌入', image_embedding: '图片嵌入', transcription: '语音转写', reranker: '重排序' }

type Undo = { before: Model; saved: ModelsView }

function saveReceipt(success: string, reply: ModelsReadbackError['reply'], undo?: Undo) {
  const message = reply.changed ? success + (reply.restart_required ? '重启后生效。' : '已即时生效。') : '模型配置没有变化。'
  return { message, restart: reply.restart_required, undo }
}

export default function ModelsPage() {
  const client = useQueryClient()
  const resource = useQuery(modelsOptions)
  const denied = resource.error instanceof ApiError && [401, 403].includes(resource.error.status)
  const data = denied ? undefined : resource.data
  const [draft, setDraft] = useState<Draft>()
  const [remove, setRemove] = useState<{ model: Model; view: ModelsView }>()
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<ReturnType<typeof saveReceipt>>()
  const submitting = useRef(false)
  const [receipt, setReceipt] = useState<ModelsReadbackError['reply']>()
  const readback = Boolean(receipt)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState('')
  const [search, setSearch] = useState(() => typeof location === 'undefined' ? '' : new URLSearchParams(location.search).get('model') ?? '')
  const [kind, setKind] = useState('')
  const { notices, dismiss, probe, isPending } = useModelProbes(Boolean(data))
  const undo = saved?.undo
  useEffect(() => {
    if (!saved || (saved.restart && !saved.undo)) return
    const timer = startNoticeTimer('ok', () => {
      setSaved(current => current !== saved ? current : saved.restart ? { ...saved, undo: undefined } : undefined)
    })
    return timer.cancel
  }, [saved])
  useEffect(() => {
    if (!denied) return
    setDraft(undefined); setRemove(undefined)
  }, [denied])
  const open = (next: Draft) => { setError(''); setDraft(next) }
  const provider = data?.config.providers.find(entry => entry.name === selected)
  const activeFilter = provider ? selected : ''
  const query = search.trim().toLocaleLowerCase()
  const matching = data?.config.models.filter(model => (!kind || model.kind === kind)
    && `${model.name} ${model.identifier} ${model.provider}`.toLocaleLowerCase().includes(query)) ?? []
  const counts = new Map<string, number>()
  for (const model of matching) counts.set(model.provider, (counts.get(model.provider) ?? 0) + 1)
  const models = activeFilter ? matching.filter(model => model.provider === activeFilter) : matching
  const message = (failure: unknown) => failure instanceof Error ? failure.message : '请求失败。'

  async function refresh() {
    const session = getAuth()
    if (submitting.current || resource.isFetching) return
    setError('')
    try {
      await runActiveRequest(() => client.fetchQuery({ ...modelsOptions, staleTime: 0 }))
      if (getAuth() !== session) return
      if (receipt) {
        setDraft(undefined); setRemove(undefined); setReceipt(undefined)
        setSaved(saveReceipt('配置已保存并重新读取。', receipt))
      }
    } catch (failure) { if (getAuth() === session) setError(message(failure)) }
  }

  async function save(view: ModelsView, edit: ModelsEdit, success: string, undoModel?: Model) {
    const session = getAuth()
    if (submitting.current || readback || denied) return
    submitting.current = true
    setSaving(true); setSaved(undefined); setError('')
    try {
      const result = await runActiveRequest(() => queueModelsEdit(client, view.config, edit), 'save')
      if (getAuth() !== session) return
      setDraft(undefined); setRemove(undefined)
      setSaved(saveReceipt(success, result.reply, undoModel ? { before: undoModel, saved: result.data } : undefined))
      void client.invalidateQueries({ queryKey: queryKeys.overview })
    } catch (failure) {
      if (getAuth() === session) {
        setReceipt(failure instanceof ModelsReadbackError ? failure.reply : undefined)
        setError(message(failure))
      }
    } finally {
      submitting.current = false
      if (getAuth() === session) setSaving(false)
    }
  }

  const blocked = !data || saving || readback
  function columns(view: ModelsView | undefined): DataColumn<Model>[] {
    const price = (amount: number | null | undefined) => amount == null ? '未知' : `¥${amount}/M`
    return [
      { label: '使用', kind: 'control', cell: (model, id) => view &&
        <Switch id={id} aria-label={`启用模型 ${model.name}`} checked={model.enabled} disabled={blocked}
          onChange={event => void save(view, saveModel(model, { ...model, enabled: event.target.checked }),
            event.target.checked ? '模型已启用。' : '模型已停用。', model)} /> },
      { label: '模型名称', kind: 'name', cell: model => <>
        <Text>{model.name}</Text>
        <Inline gap="xs">
          <Badge>{kindLabels[model.kind]}</Badge>
          {model.price_periods.length > 0 && <Badge>{model.price_periods.length} 个价格时段</Badge>}
        </Inline>
      </> },
      { label: '模型标识符', cell: model => model.identifier },
      { label: '模型厂商', cell: model => model.provider },
      { label: '视觉', cell: model => <Badge tone={model.vision ? 'ok' : 'neutral'}
        aria-label={model.vision ? '视觉已开启' : '视觉未开启'}>{model.vision ? '开启' : '未开启'}</Badge> },
      { label: '默认输入', kind: 'number', cell: model => price(model.price_in) },
      { label: '默认输出', kind: 'number', cell: model => price(model.price_out) },
      { label: '操作', kind: 'actions', cell: model => view && <Inline gap="xs" justify="end" wrap={false}>
        <IconButton icon="zap" label={`测试模型 ${model.name}`} title="测试能力（可能收费）"
          disabled={blocked || isPending('model', model.name)} aria-busy={isPending('model', model.name)}
          onClick={() => void probe(view.config.providers.find(item => item.name === model.provider)!,
            { model, plan: view.probe_capabilities[model.name] })} />
        <IconButton icon="edit" label={`编辑模型 ${model.name}`} title="编辑" disabled={blocked}
          onClick={() => open({ type: 'model', before: model, view })} />
        <IconButton variant="danger" icon="trash" label={`删除模型 ${model.name}`} title="删除" disabled={blocked}
          onClick={() => setRemove({ model, view })} />
      </Inline> },
    ]
  }

  const failure = !draft && (error || (resource.error && message(resource.error)))
  const retry = !draft && (resource.error || readback)
  const editor = data && draft && {
    busy: saving || (readback && resource.isFetching),
    readback, error,
    onClose: () => {
      if (!readback) setError('')
      setDraft(undefined)
    },
    onError: setError,
    onReread: () => void refresh(),
    onSave: (edit: ModelsEdit, success: string) => void save(draft.view, edit, success),
  }
  const addProvider = <IconButton icon="folderPlus" label="添加厂商" variant="primary" disabled={blocked}
    onClick={() => data && open({ type: 'provider', view: data })} />
  const noProviders = data?.config.providers.length === 0
  const library = <DirectoryEditor label="模型厂商" title="模型厂商" selected={activeFilter}
    resultStatus={query && models.length ? `找到 ${models.length} 个结果` : ''}
    onSelect={setSelected} actions={addProvider}
    empty={resource.isPending ? <LoadingDots label="正在读取模型厂商…" /> : noProviders && <EmptyState compact title="暂无厂商" />}
    items={data && !noProviders ? [
      { id: '', label: '全部', count: matching.length },
      ...data.config.providers.map(entry => ({ id: entry.name, label: entry.name,
        subtitle: entry.base_url ?? undefined, count: counts.get(entry.name) ?? 0 })),
    ] : []}>
    <FilterBar label="搜索模型" disabled={noProviders} placeholder="名称、标识符或厂商" value={search} onValueChange={setSearch}
      filters={<Select aria-label="按类型筛选" disabled={!data || noProviders} value={kind} onChange={event => setKind(event.target.value)}
        options={[{ value: '', label: '全部类型' }, ...(data?.choices.kinds ?? []).map(value => ({ value, label: kindLabels[value] }))]} />}
      actions={<IconButton icon="plus" label="添加模型" variant="primary" disabled={blocked || noProviders}
        onClick={() => data && open({ type: 'model', view: data, provider: provider?.name })} />} />
    {data && provider && <Card variant="summary" role="group" aria-label="当前厂商">
      <CardHeading level={2} title={provider.name} actions={<Inline gap="xs" wrap={false}>
        <IconButton icon="zap" label="测试地址" title="只检查地址，不发送密钥"
          disabled={blocked || isPending('provider', activeFilter)} aria-busy={isPending('provider', activeFilter)}
          onClick={() => void probe(provider)} />
        <IconButton icon="edit" label="编辑厂商" disabled={blocked}
          onClick={() => open({ type: 'provider', before: provider, view: data })} />
      </Inline>} />
      {provider.base_url && <Text>{provider.base_url}</Text>}
    </Card>}
    {!data || models.length
      ? <DataTable label="模型列表" rows={models} rowKey={model => model.name} columns={columns(data)}
          empty={resource.isPending && <LoadingDots label="正在读取模型配置…" />} />
      : data && !noProviders && <EmptyState compact title={kind || query || data.config.models.length ? '没有匹配的模型。' : '暂无模型'} />}
  </DirectoryEditor>

  return <ResourcePage title="模型库" headingId="models-title" headerFeedback={<RegionFeedback operation="模型配置"
    phase={resource.isPending || saving ? 'pending' : failure ? 'error' : saved ? 'success' : 'idle'}
    announcement={failure ? 'alert' : 'status'}
    message={saving ? '正在保存…' : failure || saved?.message}
    action={retry ? { label: '重新读取模型配置', onClick: () => void refresh(), pending: resource.isFetching, disabled: saving }
      : data && undo ? { label: '撤销模型开关修改', icon: 'undo', disabled: blocked, onClick: () => void save(undo.saved,
        saveModel(undo.saved.config.models.find(model => model.name === undo.before.name), undo.before),
        '已撤销模型开关修改。') } : undefined} />}
    list={!denied && <Stack>
      {library}
      {data && data.warnings.length > 0 && <Stack aria-label="配置提醒">
        {data.warnings.map((warning, index) => <Text key={index}>{warning}</Text>)}
      </Stack>}
    </Stack>}
    dialogs={<>
      {data && <ProbeNotices notices={notices} dismiss={dismiss} />}
      {editor && draft && (draft.type === 'provider'
        ? <ProviderEditor before={draft.before} data={draft.view} editor={editor} />
        : <ModelEditor before={draft.before} selectedProvider={draft.provider} data={draft.view} editor={editor} />)}
      {remove && data && <ModelConfirmDialog question={`确定要删除模型「${remove.model.name}」吗？`}
        impact={affectedRoutes(remove.view, [remove.model.name])}
        onCancel={() => setRemove(undefined)}
        onConfirm={() => {
          const target = remove
          setRemove(undefined)
          void save(target.view, removeModelEntry('models', target.model), '模型已删除。')
        }} />}
    </>} />
}
