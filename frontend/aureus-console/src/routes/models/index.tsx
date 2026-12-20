import { Button, EmptyState, Field, Inline, Input, ScrollEdge, Select, Stack, Switch } from '../../ui'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Fragment, useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { queryKeys } from '../../lib/query'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { pushToast } from '../../notices/toast'
import { Icon } from '../../ui/icons/Icon'
import { ModelConfirmDialog } from './confirm-dialog'
import { ModelEditor } from './model-editor'
import { ModelAction } from './model-action'
import { ModelsReadbackError, modelsOptions, queueModelsEdit, removeModelEntry,
  saveModel, type Model, type ModelsEdit, type ModelsView, type Provider } from './models-data'
import { ProviderEditor } from './provider-editor'
import { bindingState } from '../organs/organ-data'
import { affectedRoutes, removalMessage } from './route-impact'
import { ProbeNotices, ProbePlan, useModelProbes } from './probes'
import './models.css'

type Draft = { view: ModelsView } & ({ type: 'provider'; before?: Provider } | { type: 'model'; before?: Model })

const kindLabels = { llm: '语言模型', embedding: '文本嵌入', image_embedding: '图片嵌入', transcription: '语音转写', reranker: '重排序' }

function useCompactViewport() {
  const [compact, setCompact] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(max-width: 820px)').matches
      : false,
  )
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
    const media = window.matchMedia('(max-width: 820px)')
    const sync = () => setCompact(media.matches)
    sync()
    media.addEventListener('change', sync)
    return () => media.removeEventListener('change', sync)
  }, [])
  return compact
}

export default function ModelsPage() {
  const client = useQueryClient()
  const resource = useQuery(modelsOptions)
  const denied = resource.error instanceof ApiError && [401, 403].includes(resource.error.status)
  const data = denied ? undefined : resource.data
  useInitialReadWait(resource.isFetching, Boolean(data))
  const [draft, setDraft] = useState<Draft>()
  const [remove, setRemove] = useState<{ model: Model; view: ModelsView }>()
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const submitting = useRef(false)
  const [readback, setReadback] = useState(false)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState('')
  const [expanded, setExpanded] = useState<string>()
  const [search, setSearch] = useState(() => typeof location === 'undefined' ? '' : new URLSearchParams(location.search).get('model') ?? '')
  const [kind, setKind] = useState('')
  const compact = useCompactViewport()
  const probes = useModelProbes(Boolean(data))
  const { notices, dismiss, probe, isPending } = probes
  const [undo, setUndo] = useState<{ before: Model; saved: ModelsView }>()
  useEffect(() => {
    if (!denied) return
    setDraft(undefined); setRemove(undefined)
  }, [denied])
  const open = (next: Draft) => { setError(''); setSaved(false); setDraft(next) }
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
    if (submitting.current) return
    setError('')
    try {
      await runActiveRequest(() => client.fetchQuery({ ...modelsOptions, staleTime: 0 }))
      if (getAuth() !== session) return
      if (readback) { setDraft(undefined); setRemove(undefined); setReadback(false); pushToast('配置已保存并重新读取。', 'ok') }
    } catch (failure) { if (getAuth() === session) setError(message(failure)) }
  }

  async function save(view: ModelsView, edit: ModelsEdit, success: string, undoModel?: Model) {
    const session = getAuth()
    if (submitting.current || readback || denied) return
    submitting.current = true
    setSaving(true); setSaved(false); setError('')
    try {
      const result = await runActiveRequest(() => queueModelsEdit(client, view.config, edit), 'save')
      if (getAuth() !== session) return
      setDraft(undefined); setRemove(undefined)
      setSaved(result.reply.changed)
      setUndo(undoModel ? { before: undoModel, saved: result.data } : undefined)
      void client.invalidateQueries({ queryKey: queryKeys.overview })
      pushToast(result.reply.changed ? success + (result.reply.restart_required ? '重启后生效。' : '已即时生效。') : '模型配置没有变化。', 'ok')
    } catch (failure) {
      if (getAuth() === session) {
        setReadback(failure instanceof ModelsReadbackError)
        setError(message(failure))
      }
    } finally {
      submitting.current = false
      if (getAuth() === session) setSaving(false)
    }
  }

  function modelName(model: Model) {
    return <Button variant="ghost" className="models-name-link" title={`${model.name} · 查看分工和测试计划`}
      aria-expanded={expanded === model.name} onClick={() => setExpanded(expanded === model.name ? undefined : model.name)}>
      <span className="models-row-name-text">{model.name}</span>
    </Button>
  }

  function details(view: ModelsView, model: Model) {
    const showPlan = expanded === model.name
    if (!showPlan && !probes.runs.has(model.name)) return null
    const provider = view.config.providers.find(item => item.name === model.provider)!
    const content = <>
      {showPlan && routeSummary(view, model)}
      <ProbePlan model={model} provider={provider} plan={view.probe_capabilities[model.name]}
        probes={probes} blocked={saving || readback} expanded={showPlan} />
    </>
    return compact ? content : <tr><td colSpan={8}>{content}</td></tr>
  }

  function routeSummary(view: ModelsView, model: Model) {
    const routes = affectedRoutes(view, [model.name])
    const provider = view.config.providers.find(item => item.name === model.provider)!
    const key = provider.api_key_env ?? provider.api_key_ref
    return <div className="models-impact">
      <a href="/organs">查看模型分工</a> · {key ? view.key_status[key] ? '已找到密钥' : '缺少密钥' : '未使用密钥'} · 未验证服务可用性
      {!routes.length && <p>未绑定器官</p>}
      {routes.map(route => <p key={route.name}>
        <a href={`/organs?organ=${encodeURIComponent(route.name)}`}>{route.label}</a>
        {' · '}{bindingState(view, route.name, model.name) || '本地可用'}
        {view.applied_organs && (view.applied_organs.includes(route.name) ? ' · 器官运行中' : ' · 器官未接管')}
        <br />停用或删除后 · {route.after}
      </p>)}
    </div>
  }

  function usageSwitch(view: ModelsView, model: Model) {
    return <Switch aria-label={`启用模型 ${model.name}`} checked={model.enabled} disabled={saving || readback}
      onChange={event => void save(view, saveModel(model, { ...model, enabled: event.target.checked }),
        event.target.checked ? '模型已启用。' : '模型已停用。', model)} />
  }

  return <section className="models-page" aria-labelledby="models-title">
    <header className="models-header ui-header-stitch"><h1 id="models-title">模型库</h1>
      {data && <span className="models-add-hint">能力测试会向厂商发送样例，可能收费。</span>}
      <span className="models-status" role="status">{saving ? '正在保存…' : saved ? '已保存' : '未修改'}</span>
    </header>
    {resource.isPending && <p role="status">正在读取模型配置…</p>}
    {resource.error && <div role="alert" className="console-error"><p>{message(resource.error)}</p>
      <Button type="button" disabled={resource.isFetching || saving} onClick={() => void refresh()}>重新读取模型配置</Button></div>}
    {error && !draft && <p role="alert" className="console-error">{error}</p>}
    {data && <>
      {undo && <Inline><Button disabled={saving || readback} onClick={() => void save(undo.saved,
          saveModel(undo.saved.config.models.find(model => model.name === undo.before.name), undo.before),
          '已撤销模型开关修改。')}>撤销模型开关修改</Button></Inline>}
      <ProbeNotices notices={notices} dismiss={dismiss} />
      <div className="models-library" aria-label="模型厂商与模型">
        <aside className="ui-card models-vendors" aria-label="模型厂商">
          <Inline className="models-vendors-head" justify="between" wrap={false}><h2>模型厂商</h2>
            <Button type="button" iconOnly className="models-add-provider" aria-label="添加厂商" title="添加厂商"
              disabled={saving || readback} onClick={() => open({ type: 'provider', view: data })}><Icon name="plus" /><span className="models-sr-only">添加厂商</span></Button>
          </Inline>
          <ScrollEdge><div className="models-provider-list">
            <Button type="button" variant="ghost" data-motion-press="none" className={`models-provider${!activeFilter ? ' is-active' : ''}`} aria-pressed={!activeFilter}
              aria-disabled={!activeFilter || undefined} onClick={() => { if (activeFilter) setSelected('') }}>
              <strong>全部</strong><span>{matching.length}</span></Button>
            {data.config.providers.map(entry => <Button type="button" key={entry.name}
              variant="ghost" data-motion-press="none" className={`models-provider${activeFilter === entry.name ? ' is-active' : ''}`} aria-pressed={activeFilter === entry.name}
              aria-disabled={activeFilter === entry.name || undefined} onClick={() => { if (activeFilter !== entry.name) setSelected(entry.name) }}>
              <strong>{entry.name}</strong>
              {entry.base_url != null && <small>{entry.base_url || '默认地址'}</small>}<span>{counts.get(entry.name) ?? 0}</span></Button>)}
          </div></ScrollEdge>
        </aside>
        <div className="models-main">
          <div className="models-toolbar">
            <div className="models-search"><Input type="search" aria-label="搜索模型" placeholder="搜索模型名称、标识符或模型厂商..."
              value={search} onChange={event => setSearch(event.target.value)} /></div>
            <span className="models-count" role="status">{query && `找到 ${models.length} 个结果`}</span>
            <Select aria-label="按类型筛选" value={kind} onChange={event => setKind(event.target.value)}>
              <option value="">全部类型</option>{data.choices.kinds.map(value => <option key={value} value={value}>{kindLabels[value]}</option>)}
            </Select>
            <Inline className="models-toolbar-actions">
              <Button type="button" title="仅检查地址是否可达，不发送密钥" disabled={!provider || saving || readback || isPending('provider', activeFilter)} aria-busy={isPending('provider', activeFilter)}
                onClick={() => provider && void probe(provider)}>测试地址</Button>
              <Button type="button" disabled={!provider || saving || readback} onClick={() => provider && open({ type: 'provider', before: provider, view: data })}>编辑厂商</Button>
              <Button type="button" variant="primary" className="models-add-model" disabled={saving || readback || !data.config.providers.length}
                title={data.config.providers.length ? undefined : '先添加厂商'}
                onClick={() => open({ type: 'model', view: data })}><Icon name="plus" />添加模型</Button>
              {!data.config.providers.length && <span className="models-add-hint">先添加厂商</span>}
            </Inline>
          </div>
          {!compact ? <div className="ui-panel models-table-wrap"><table className="models-table" aria-label="模型列表">
            <thead><tr><th>使用</th><th>模型名称</th><th>模型标识符</th><th>模型厂商</th><th>视觉</th><th>默认输入</th><th>默认输出</th><th>操作</th></tr></thead>
            <tbody>{models.map(model => <Fragment key={model.name}><tr>
              <td className="models-center">{usageSwitch(data, model)}</td>
              <td><div className="models-row-name">{modelName(model)}
                {!model.enabled && <span className="models-disabled">已停用</span>}</div>
                {model.price_periods.length > 0 && <div className="models-periods">{model.price_periods.length} 个价格时段</div>}</td>
              <td className="models-identifier" title={model.identifier}>{model.identifier}</td><td className="models-row-provider" title={model.provider}>{model.provider}</td>
              <td className="models-center"><span className={`models-vision${model.vision ? ' is-enabled' : ''}`}
                role="img" aria-label={model.vision ? '视觉已开启' : '视觉未开启'} /></td>
              <td className="models-price">{model.price_in == null ? '未知' : `¥${model.price_in}/M`}</td>
              <td className="models-price">{model.price_out == null ? '未知' : `¥${model.price_out}/M`}</td>
              <td><Inline className="models-icon-actions" gap="xs" justify="end" wrap={false}>
                <ModelAction action="测试能力" model={model.name} disabled={saving || readback || isPending('model', model.name)} aria-busy={isPending('model', model.name)}
                  onClick={() => void probe(data.config.providers.find(item => item.name === model.provider)!, { model, plan: data.probe_capabilities[model.name] })} />
                <ModelAction action="编辑" model={model.name} disabled={saving || readback} onClick={() => open({ type: 'model', before: model, view: data })} />
                <ModelAction action="删除" model={model.name} disabled={saving || readback} onClick={() => setRemove({ model, view: data })} />
              </Inline></td>
            </tr>{details(data, model)}</Fragment>)}</tbody>
          </table></div>
          : <Stack className="models-cards" aria-label="模型列表">{models.map(model => <article className="ui-card models-model-card" key={model.name}>
            <div className="models-model-card-head"><h3>{modelName(model)}</h3>
              <Field label="使用">{usageSwitch(data, model)}</Field></div>
            <p>{model.provider} · {model.identifier}</p><div className="models-model-meta">{kindLabels[model.kind]}<span className="models-vision-status">视觉<span className={`models-vision${model.vision ? ' is-enabled' : ''}`} role="img" aria-label={model.vision ? '视觉已开启' : '视觉未开启'} /></span>{!model.enabled && <span>已停用</span>}</div>
            {details(data, model)}
            <div className="models-model-prices"><span>输入 {model.price_in == null ? '未知' : `¥${model.price_in}/M`}</span>
              <span>输出 {model.price_out == null ? '未知' : `¥${model.price_out}/M`}</span></div>
            <Inline className="models-icon-actions" gap="xs" justify="end" wrap={false}>
              <ModelAction action="测试能力" model={model.name} disabled={saving || readback || isPending('model', model.name)} aria-busy={isPending('model', model.name)}
                onClick={() => void probe(data.config.providers.find(item => item.name === model.provider)!, { model, plan: data.probe_capabilities[model.name] })} />
              <ModelAction action="编辑" model={model.name} disabled={saving || readback} onClick={() => open({ type: 'model', before: model, view: data })} />
              <ModelAction action="删除" model={model.name} disabled={saving || readback} onClick={() => setRemove({ model, view: data })} />
            </Inline>
          </article>)}</Stack>}
          {!models.length && <EmptyState compact title={data.config.providers.length
            ? '没有匹配的模型。'
            : '还没有厂商。先添加厂商，再添加模型。'} />}
        </div>
      </div>
      {data.warnings.length > 0 && <ul aria-label="配置提醒">{data.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
    </>}
    {data && draft && (() => {
      const props = { data: draft.view, busy: saving, readback, error, onClose: () => setDraft(undefined), onError: setError,
        onReread: () => void refresh(), onSave: (edit: ModelsEdit, success: string) => void save(draft.view, edit, success) }
      return draft.type === 'provider' ? <ProviderEditor {...props} before={draft.before} /> : <ModelEditor {...props} before={draft.before} />
    })()}
    {remove && data && <ModelConfirmDialog message={`确定要删除模型「${remove.model.name}」吗？${removalMessage(remove.view, [remove.model.name])}`}
      onCancel={() => setRemove(undefined)}
      onConfirm={() => {
        const target = remove
        setRemove(undefined)
        void save(target.view, removeModelEntry('models', target.model), '模型已删除。')
      }} />}
  </section>
}
