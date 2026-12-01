import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { ModelEditor } from './model-editor'
import { ModelAction } from './model-action'
import { ModelsReadbackError, modelsOptions, queueModelsEdit, removeModelEntry,
  saveModel, type Model, type ModelsEdit, type ModelsView, type Provider } from './models-data'
import { ProviderEditor } from './provider-editor'
import { ProbeNotices, useModelProbes } from './probes'
import './models.css'

type Draft = { view: ModelsView } & ({ type: 'provider'; before?: Provider } | { type: 'model'; before?: Model })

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
  const { notices, dismiss, probe, isPending } = useModelProbes(Boolean(data))
  useEffect(() => {
    if (!denied) return
    setDraft(undefined); setRemove(undefined); setNotice('')
  }, [denied])
  const open = (next: Draft) => { setError(''); setDraft(next) }
  const provider = data?.config.providers.find(entry => entry.name === selected)
  const activeFilter = provider ? selected : ''
  const models = data?.config.models.filter(model => (!activeFilter || model.provider === activeFilter)
    && (!kind || model.kind === kind)
    && `${model.name} ${model.identifier} ${model.provider}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())) ?? []
  const visibleProviders = data?.config.providers.filter(entry => !search.trim()
    || `${entry.name} ${entry.base_url ?? ''}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())) ?? []
  const providerCount = (name: string) => data?.config.models.filter(model => model.provider === name
    && (!kind || model.kind === kind)
    && `${model.name} ${model.identifier} ${model.provider}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())).length ?? 0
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

  return <section className="models-page" aria-labelledby="models-title">
    <header className="models-header"><h1 id="models-title">模型与服务商</h1>
      <button type="button" disabled={saving || resource.isFetching} onClick={() => void refresh()}>重新读取配置</button>
    </header>
    {resource.isPending && <p role="status">正在读取模型配置…</p>}
    {resource.error && <p role="alert" className="console-error">{message(resource.error)}</p>}
    {error && !draft && <p role="alert" className="console-error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {data && <>
      <ProbeNotices notices={notices} dismiss={dismiss} />
      <div className={`models-library${data.config.providers.length ? '' : ' is-empty'}`} aria-label="服务商与模型">
        <aside className="models-vendors" aria-label="模型厂商">
          <div className="models-vendors-head"><h2>模型厂商</h2>
            <button type="button" className="models-add-provider" aria-label="添加厂商" title="添加厂商"
              disabled={saving || readback} onClick={() => open({ type: 'provider', view: data })}>添加厂商</button>
          </div>
          <div className="models-provider-list">
            <button type="button" className={`models-provider${!activeFilter ? ' is-active' : ''}`} aria-pressed={!activeFilter}
              onClick={() => setSelected('')}><span>全部</span><span>{models.length}</span></button>
            {visibleProviders.map(entry => <button type="button" key={entry.name}
              className={`models-provider${activeFilter === entry.name ? ' is-active' : ''}`} aria-pressed={activeFilter === entry.name}
              onClick={() => setSelected(entry.name)}><strong>{entry.name}</strong>
              <small>{entry.base_url || '默认地址'}</small><span>{providerCount(entry.name)}</span></button>)}
          </div>
        </aside>
        <div className="models-main">
          <div className="models-toolbar">
            <label className="models-search">搜索模型<input type="search" aria-label="搜索模型" placeholder="搜索模型名称、标识符或提供商..."
              value={search} onChange={event => setSearch(event.target.value)} /></label>
            <label className="models-kind">模型类型<select aria-label="按类型筛选" value={kind} onChange={event => setKind(event.target.value)}>
              <option value="">全部类型</option>{data.choices.kinds.map(value => <option key={value} value={value}>{value}</option>)}
            </select></label>
            <div className="models-toolbar-actions">
              {provider && <>
                <button type="button" disabled={saving || readback || isPending('provider', provider.name)} aria-busy={isPending('provider', provider.name)}
                  onClick={() => void probe('provider', provider.name)}>网络测速</button>
                <button type="button" disabled={saving || readback} onClick={() => open({ type: 'provider', before: provider, view: data })}>编辑厂商</button>
              </>}
              <button type="button" className="models-add-model" disabled={saving || readback || !data.config.providers.length}
                onClick={() => open({ type: 'model', view: data })}>添加模型</button>
            </div>
            <span className="models-count" role="status">找到 {models.length} 个模型</span>
          </div>
          <div className="models-table-wrap"><table className="models-table" aria-label="模型列表">
            <thead><tr><th>使用</th><th>模型名称</th><th>模型标识符</th><th>提供商</th><th>视觉</th><th>默认输入</th><th>默认输出</th><th>操作</th></tr></thead>
            <tbody>{models.map(model => <tr key={model.name}>
              <td className="models-center"><input type="checkbox" aria-label={`启用模型 ${model.name}`} checked={model.enabled}
                disabled={saving || readback} onChange={event => void save(data, saveModel(model, { ...model, enabled: event.target.checked }),
                  event.target.checked ? '模型已启用。' : '模型已停用。')} /></td>
              <td><strong>{model.name}</strong>{!model.enabled && <small>已停用</small>}</td>
              <td className="models-identifier" title={model.identifier}>{model.identifier}</td><td>{model.provider}</td>
              <td className="models-center"><span className={`models-vision${model.vision ? ' is-enabled' : ''}`}
                role="img" aria-label={model.vision ? '视觉已开启' : '视觉未开启'} /></td>
              <td className="models-price">{model.price_in == null ? '未知' : `¥${model.price_in}/M`}</td>
              <td className="models-price">{model.price_out == null ? '未知' : `¥${model.price_out}/M`}</td>
              <td><div className="models-icon-actions">
                <ModelAction action="测速" model={model.name} disabled={saving || readback || isPending('model', model.name)} aria-busy={isPending('model', model.name)}
                  onClick={() => void probe('model', model.name)} />
                <ModelAction action="编辑" model={model.name} disabled={saving || readback} onClick={() => open({ type: 'model', before: model, view: data })} />
                <ModelAction action="删除" model={model.name} disabled={saving || readback} onClick={() => setRemove({ model, view: data })} />
              </div></td>
            </tr>)}</tbody>
          </table></div>
          <div className="models-cards" aria-label="模型列表">{models.map(model => <article className="models-model-card" key={model.name}>
            <div className="models-model-card-head"><h3>{model.name}</h3><label><input type="checkbox" aria-label={`启用模型 ${model.name}`} checked={model.enabled}
              disabled={saving || readback} onChange={event => void save(data, saveModel(model, { ...model, enabled: event.target.checked }),
                event.target.checked ? '模型已启用。' : '模型已停用。')} /> 使用</label></div>
            <p>{model.provider} · {model.identifier}</p><div className="models-model-meta">{model.kind}<span>{model.vision ? '视觉已开启' : '视觉未开启'}</span></div>
            <div className="models-model-prices"><span>输入 {model.price_in == null ? '未知' : `¥${model.price_in}/M`}</span>
              <span>输出 {model.price_out == null ? '未知' : `¥${model.price_out}/M`}</span></div>
            <div className="models-icon-actions">
              <ModelAction action="测速" model={model.name} disabled={saving || readback || isPending('model', model.name)} aria-busy={isPending('model', model.name)}
                onClick={() => void probe('model', model.name)} />
              <ModelAction action="编辑" model={model.name} disabled={saving || readback} onClick={() => open({ type: 'model', before: model, view: data })} />
              <ModelAction action="删除" model={model.name} disabled={saving || readback} onClick={() => setRemove({ model, view: data })} />
            </div>
          </article>)}</div>
          {!models.length && <div className="models-empty">{data.config.providers.length
            ? '没有匹配的模型。先添加厂商，再添加模型。'
            : '还没有配置厂商，请先添加厂商。'}</div>}
        </div>
      </div>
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
