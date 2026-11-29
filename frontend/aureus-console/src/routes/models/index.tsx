import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ApiError, apiData, jsonPost } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { ModelEditor } from './model-editor'
import { ModelsReadbackError, modelsOptions, queueModelsEdit, removeModelEntry,
  saveModel, type Model, type ModelsEdit, type ModelsView, type Provider } from './models-data'
import { ProviderEditor } from './provider-editor'
import './models.css'

type Draft = { view: ModelsView } & ({ type: 'provider'; before?: Provider } | { type: 'model'; before?: Model })
type Check = { capability: string; input: unknown; reply: string; sent: boolean; error?: string; latency_ms?: number }
type Result = { kind: 'provider'; latency_ms: number } | { kind: 'model'; checks: Check[] }
type Outcome = { pending: true } | { result: Result } | { error: string }

export default function ModelsPage() {
  const client = useQueryClient()
  const resource = useQuery(modelsOptions)
  const denied = resource.error instanceof ApiError && [401, 403].includes(resource.error.status)
  const data = denied ? undefined : resource.data
  useInitialReadWait(resource.isFetching, Boolean(data))
  const [draft, setDraft] = useState<Draft>()
  const [remove, setRemove] = useState<{ model: Model; view: ModelsView }>()
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)
  const [readback, setReadback] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [selected, setSelected] = useState('')
  const [search, setSearch] = useState('')
  const [kind, setKind] = useState('')
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({})
  useEffect(() => {
    if (!denied) return
    setDraft(undefined); setRemove(undefined); setOutcomes({}); setNotice('')
  }, [denied])
  const open = (next: Draft) => { setError(''); setDraft(next) }
  const provider = data?.config.providers.find(entry => entry.name === selected)
  const activeFilter = provider ? selected : ''
  const models = data?.config.models.filter(model => (!activeFilter || model.provider === activeFilter)
    && (!kind || model.kind === kind)
    && `${model.name} ${model.identifier} ${model.provider}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())) ?? []
  const message = (failure: unknown) => failure instanceof Error ? failure.message : '请求失败。'

  async function refresh() {
    const session = getAuth()
    if (submitting.current) return
    setError('')
    try {
      await runActiveRequest(() => client.fetchQuery({ ...modelsOptions, staleTime: 0 }))
      if (getAuth() !== session) return
      if (readback) { setDraft(undefined); setRemove(undefined); setReadback(false); setNotice('配置已保存并重新读取。') }
    } catch (failure) { if (getAuth() === session) setError(message(failure)) }
  }

  async function save(view: ModelsView, edit: ModelsEdit, success: string) {
    const session = getAuth()
    if (submitting.current || readback || denied) return
    submitting.current = true
    setSaving(true); setError(''); setNotice('')
    try {
      const result = await runActiveRequest(() => queueModelsEdit(client, view.config, edit), 'save')
      if (getAuth() !== session) return
      setDraft(undefined); setRemove(undefined)
      setNotice(success + (result.reply.restart_required ? '需重启。' : ''))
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

  async function probe(kind: 'provider' | 'model', name: string) {
    const session = getAuth()
    const key = `${kind}:${name}`
    setOutcomes(current => ({ ...current, [key]: { pending: true } }))
    try {
      const result: Result = kind === 'provider'
        ? { kind, ...await runActiveRequest(() => apiData<{ latency_ms: number }>('/api/models/provider-test', jsonPost({ provider: name }))) }
        : { kind, checks: (await runActiveRequest(() => apiData<{ checks: Check[] }>('/api/models/test', jsonPost({ model: name })))).checks }
      if (getAuth() === session) setOutcomes(current => ({ ...current, [key]: { result } }))
    } catch (failure) {
      if (getAuth() === session) setOutcomes(current => ({ ...current, [key]: { error: message(failure) } }))
    }
  }

  function result(kind: 'provider' | 'model', name: string) {
    const key = `${kind}:${name}`
    const outcome = outcomes[key]
    if (!outcome) return null
    if ('pending' in outcome) return <p role="status">测试进行中…</p>
    return <section aria-label={`${name}的测试结果`}>
      {'error' in outcome ? <p role="alert">{outcome.error}</p>
        : outcome.result.kind === 'provider' ? <p role="status">服务商网络测试：{outcome.result.latency_ms} ms</p>
          : <ul>{outcome.result.checks.map(check => <li key={check.capability}>
            <strong>{check.capability}</strong> · {check.sent ? '已发出' : '未发出'}
            {check.latency_ms !== undefined && ` · ${check.latency_ms} ms`}
            <details><summary>测试输入</summary><pre>{JSON.stringify(check.input, null, 2)}</pre></details>
            {check.reply && <p>{check.reply}</p>}{check.error && <p role="alert">{check.error}</p>}
          </li>)}</ul>}
      <button type="button" onClick={() => setOutcomes(current => { const next = { ...current }; delete next[key]; return next })}>关闭测试结果</button>
    </section>
  }

  return <section className="models-page" aria-labelledby="models-title">
    <header className="models-header"><h1 id="models-title">模型与服务商</h1>
      <button type="button" disabled={!data || saving || readback} onClick={() => { if (data) open({ type: 'provider', view: data }) }}>添加厂商</button>
      <button type="button" disabled={!data?.config.providers.length || saving || readback} onClick={() => { if (data) open({ type: 'model', view: data }) }}>添加模型</button>
      <button type="button" disabled={saving || resource.isFetching} onClick={() => void refresh()}>重新读取配置</button>
    </header>
    {resource.isPending && <p role="status">正在读取模型配置…</p>}
    {resource.error && <p role="alert" className="console-error">{message(resource.error)}</p>}
    {error && !draft && <p role="alert" className="console-error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {data && <>
      {!data.config.providers.length && <p>还没有配置厂商，请先添加厂商。</p>}
      {data.config.providers.length > 0 && <section className="models-card" aria-label="服务商与模型">
        <div className="models-actions">
          <label>厂商筛选<select aria-label="按厂商筛选" value={activeFilter} onChange={event => setSelected(event.target.value)}>
            <option value="">全部厂商</option>{data.config.providers.map(entry => <option key={entry.name}>{entry.name}</option>)}
          </select></label>
          {provider && <>
            <button type="button" disabled={saving || readback} onClick={() => open({ type: 'provider', before: provider, view: data })}>编辑厂商</button>
            <button type="button" disabled={saving || readback || Boolean(outcomes[`provider:${provider.name}`] && 'pending' in outcomes[`provider:${provider.name}`])}
              onClick={() => void probe('provider', provider.name)}>测试服务商网络</button>
          </>}
        </div>
        {provider && result('provider', provider.name)}
        <div className="models-actions">
          <label>搜索模型<input type="search" value={search} onChange={event => setSearch(event.target.value)} /></label>
          <label>模型类型<select aria-label="按类型筛选" value={kind} onChange={event => setKind(event.target.value)}>
            <option value="">所有类型</option>{data.choices.kinds.map(value => <option key={value} value={value}>{value}</option>)}
          </select></label>
          <span role="status">找到 {models.length} 个模型</span>
        </div>
        <ul aria-label="模型列表">{models.map(model => <li key={model.name}>
          <h2>{model.name}</h2>
          <label><input type="checkbox" checked={model.enabled} disabled={saving || readback}
            onChange={event => void save(data, saveModel(model, { ...model, enabled: event.target.checked }),
              event.target.checked ? '模型已启用。' : '模型已停用。')} />启用模型</label>
          <p>{model.identifier} · {model.kind}{model.enabled ? '' : ' · 已停用'}</p>
          <div className="models-actions">
            <button type="button" disabled={saving || readback || Boolean(outcomes[`model:${model.name}`] && 'pending' in outcomes[`model:${model.name}`])}
              onClick={() => void probe('model', model.name)}>测试模型</button>
            <button type="button" disabled={saving || readback} onClick={() => open({ type: 'model', before: model, view: data })}>编辑模型</button>
            <button type="button" className="models-danger" disabled={saving || readback} onClick={() => setRemove({ model, view: data })}>删除模型</button>
          </div>
          {result('model', model.name)}
        </li>)}</ul>
      </section>}
      {data.warnings.length > 0 && <ul aria-label="配置提醒">{data.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
    </>}
    {data && draft && (() => {
      const props = { data: draft.view, busy: saving, readback, error, onClose: () => setDraft(undefined), onError: setError,
        onReread: () => void refresh(), onSave: (edit: ModelsEdit, success: string) => void save(draft.view, edit, success) }
      return draft.type === 'provider' ? <ProviderEditor {...props} before={draft.before} /> : <ModelEditor {...props} before={draft.before} />
    })()}
    {remove && data && <section className="models-card" aria-label="确认删除模型">
      <p>删除「{remove.model.name}」？器官已有引用会保留并显示失效。</p>
      <button type="button" disabled={saving} onClick={() => setRemove(undefined)}>取消删除</button>
      <button type="button" className="models-danger" disabled={saving || readback}
        onClick={() => void save(remove.view, removeModelEntry('models', remove.model), '模型已删除。')}>确定删除模型</button>
    </section>}
  </section>
}
