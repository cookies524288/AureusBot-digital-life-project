import { Button, EmptyState, IconButton, Select, Input, Stack } from '../../ui'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { organLabel } from '../../lib/organ-labels'
import { queryKeys } from '../../lib/query'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { PromptPreview } from '../prompts/prompt-preview'
import { EDIT_DELAY } from '../config/runtime-draft'
import { routeParameters } from '../models/route-impact'
import { bindOrgan, modelsOptions, queueModelsEdit, sameModelsValue, type ModelsView, type Organ } from '../models/models-data'
import { allowedEfforts, asOrgan, bindingState, chatOrgan, embeddingOrgan, missingBindings, moveBinding, organConnections, organNames, reasoningLabels, routeStatus } from './organ-data'
import { FlowBoard } from './flow-board'
import { BindingPicker } from './binding-picker'
import { HeartbeatFlow, IndexProgress, organError, OrganDialog, PlannerTools } from './organ-details'
import '../console-pages.css'
import './organs.css'

interface Dialog { name: string; value: Organ; revision: number; pending: boolean; failure?: string }

export default function OrgansPage() {
  const client = useQueryClient()
  const models = useQuery(modelsOptions)
  const [dialog, renderDialog] = useState<Dialog>()
  const [undo, setUndo] = useState<{ name: string; previous: Organ; saved: Organ }>()
  const editor = useRef<Dialog>(undefined)
  const [tools, setTools] = useState('')
  const [preview, setPreview] = useState('')
  const revision = useRef(0)
  const [receipt, setReceipt] = useState<{ restart: boolean; changed: boolean; name: string }>()
  const denied = models.error instanceof ApiError && [401, 403].includes(models.error.status)
  const data = denied ? undefined : models.data
  useInitialReadWait(models.isFetching, data !== undefined)

  function setDialog(next: Dialog | undefined) {
    editor.current = next
    renderDialog(next)
  }

  useEffect(() => {
    if (!denied) return
    setDialog(undefined)
    setUndo(undefined)
    setPreview('')
    setTools('')
    setReceipt(undefined)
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
    setReceipt(undefined)
    try {
      const result = await runActiveRequest(() => queueModelsEdit(client, data.config, bindOrgan(next.name, () => value, current.value)), 'save')
      if (!live()) return
      void client.invalidateQueries({ queryKey: queryKeys.overview })
      if (result.reply.changed) setUndo({ name: next.name, previous: current.value, saved: asOrgan(result.data, next.name) })
      setReceipt({ restart: result.reply.restart_required, changed: result.reply.changed, name: next.name })
      setDialog({ ...next, value: asOrgan(result.data, next.name), pending: false })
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
  const core = { id: null, label: 'CORE', content: <><strong>CORE</strong><span className="organ-flow-code">总控调度</span></> }

  return <section className="organ-page" aria-labelledby="organs-title">
    <header className="console-page-header ui-header-stitch"><h1 id="organs-title">器官</h1>
      <IconButton icon="refresh" label="刷新器官" variant="ghost" data-motion-press="none" disabled={models.isFetching}
        onClick={() => void runActiveRequest(() => models.refetch())} /></header>
    {models.isPending && <p role="status">正在读取模型与器官配置…</p>}
    {models.error && <div role="alert" className="console-page-error">{organError(models.error)}
      <Button type="button" disabled={models.isFetching} onClick={() => void runActiveRequest(() => models.refetch())}>重新读取配置</Button></div>}
    {receipt && !dialog && <Receipt {...receipt} />}
    {data && <>
      {!data.exists && <p role="status">模型配置文件尚未生成；下列为服务端当前生效的器官默认值。</p>}
      <p className="console-page-muted">本地可用只表示已启用且类型和协议匹配，未验证密钥、连通性或远端服务。</p>
      {unconfigured > 0 && <p className="console-page-banner" role="status">{unconfigured} 个器官未配置模型。</p>}
      {missingCount > 0 && <p className="console-page-banner" role="status">{missingCount} 个器官的模型引用失效。</p>}
      {names.length ? <FlowBoard nodes={names.map(name => {
          const organ = asOrgan(data, name)
          const label = organLabel(name)
          const state = routeStatus(data, name, organ)
          return { id: name, label, content: <><strong>{label}</strong>
            <span className="organ-flow-code">{state}</span>
            <span className={`organ-flow-status${state === '无可用路线' || state === '部分路线可用' ? ' organ-missing' : organ.models.length ? '' : ' organ-unset'}`}
              title={state} aria-label={state} /></> }
        })}
        edges={edges} core={core} layoutKey="aureus.organ-layout.v1" onOpen={openOrgan}
        settings={<Link to="/config" search={{ focus: 'exploration.search_provider' }}>配置网页搜索</Link>} /> : <p>没有可显示的器官。</p>}
      {data.warnings.map(warning => <p className="console-page-banner" role="status" key={warning}>{warning}</p>)}
      <HeartbeatFlow />
      {dialog && <OrganEditor key={dialog.name} view={data} dialog={dialog} receipt={receipt?.name === dialog.name ? receipt : undefined}
        undo={undo?.name === dialog.name && sameModelsValue(dialog.value, undo.saved) ? () => void save(() => undo.previous) : undefined}
        close={() => setDialog(undefined)} change={update => void save(update)} reread={() => void reread()}
        preview={() => setPreview(dialog.name)} tools={() => setTools(dialog.name)} />}
      {preview && <PromptPreview organ={preview} nested close={() => setPreview('')} />}
      {tools && <PlannerTools organ={tools} close={() => setTools('')} />}
    </>}
  </section>
}

function Receipt({ name, restart, changed }: { name: string; restart: boolean; changed: boolean }) {
  if (!changed) return <p role="status">{organLabel(name)} 配置没有变化。</p>
  return <p role="status">{organLabel(name)} 配置已保存并读回。{restart ? '重启程序后生效。' : '已即时生效。'}</p>
}

function OrganEditor({ view, dialog, receipt, close, change, reread, preview, tools, undo }: {
  undo?: () => void
  view: ModelsView; dialog: Dialog; receipt?: { name: string; restart: boolean; changed: boolean }
  close: () => void; change: (update: (organ: Organ) => Organ) => void; reread: () => void; preview: () => void; tools: () => void
}) {
  const { name, value: organ, pending, failure, revision } = dialog
  const dragIndex = useRef<number>(undefined)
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
  const warning = missing.length > 0 && <p role="alert">此器官仍引用不存在的模型：{missing.join('、')}。模型删除不会自动改选其它模型。</p>
  const move = (from: number, to: number) => change(current => ({ ...current, models: moveBinding(current.models, from, to) }))
  return <OrganDialog title={organLabel(name)} drawer onClose={close} locked={pending || editingNumbers.size > 0}
    className={embeddingOrgan(name) ? 'organ-embedding-dialog' : ''}>
    <p>绑定、顺序和选择会自动保存。数值暂停输入或离开输入框时保存，不会发起模型测试。</p>
    {editingNumbers.size > 0 && <p role="status">数值尚未保存，请等待保存、修正输入或放弃本项修改。</p>}
    {undo && <Button type="button" disabled={pending || blocked || editingNumbers.size > 0} onClick={undo}>撤销上次器官修改</Button>}
    {pending && <p role="status">正在核对最新器官配置…</p>}
    {failure && <div role="alert"><p>{failure} 未自动重试。</p>
      <Button type="button" disabled={pending} onClick={reread}>放弃草稿并重新读取</Button></div>}
    {receipt && <Receipt {...receipt} />}
    <div className="organ-editor-layout">
    {embeddingOrgan(name) && <aside className="organ-index-panel" aria-label="当前嵌入统计">
      <h3>当前嵌入统计</h3><Stack className="organ-index-items" aria-live="polite">
      {pending || blocked ? <p role="status">模型配置改动尚未确认，未显示旧索引统计。</p>
        : <IndexProgress organ={name} revision={revision} />}</Stack>
    </aside>}
    <div><section aria-label="有序模型绑定" className="organ-editor-section">
      <p>{routeStatus(view, name, organ)}{view.applied_organs && (view.applied_organs.includes(name) ? ' · 运行中已接管' : ' · 运行中未接管')}</p>
      {name === 'focus' && <p>从当前页筛选值得记住的消息。</p>}
      {organ.models.length ? <ol className="organ-binding-list">{organ.models.map((model, index) => {
        const unavailable = bindingState(view, name, model)
        return <li key={`${model}:${index}`} draggable={!blocked} onDragStart={() => { dragIndex.current = index }}
          onDragOver={event => event.preventDefault()} onDragEnd={() => { dragIndex.current = undefined }} onDrop={event => {
            event.preventDefault()
            if (dragIndex.current !== undefined) move(dragIndex.current, index)
            dragIndex.current = undefined
          }}>
          <span className="organ-order">{index + 1}</span><span className={`organ-model-name${unavailable ? ' organ-missing' : ''}`}>{model}{unavailable && `（${unavailable}）`}</span>
          <IconButton icon="chevronDown" className="organ-move-up" label={`上移 ${model}`} disabled={blocked || index === 0} onClick={() => move(index, index - 1)} />
          <IconButton icon="chevronDown" label={`下移 ${model}`} disabled={blocked || index === organ.models.length - 1}
            onClick={() => move(index, index + 1)} />
          <IconButton icon="close" variant="danger" label={`移除 ${model}`} disabled={blocked} onClick={() => change(current => ({ ...current,
            models: current.models.filter((_, row) => row !== index) }))} />
        </li>
      })}</ol> : <EmptyState compact title={name === 'focus'
        ? '未独立绑定模型时，依次使用 fast_model、utils。' : `${organLabel(name)}未配置模型`} />}
      {organ.models.length > 0 && <section aria-label="路线参数">
        <h3>路线参数</h3>
        <p>按当前填写顺序显示。器官指定的参数优先，其次使用模型设置。停用或不匹配的模型会跳过。</p>
        {organ.models.map((model, index) => {
          const entry = view.config.models.find(item => item.name === model)
          return <p key={model}>{index + 1}. <a href={`/models?model=${encodeURIComponent(model)}`}>{model}</a>
            {' · '}{bindingState(view, name, model) || (entry?.kind === 'llm' ? routeParameters(organ, entry) : '本地可用')}
          </p>
        })}
        {view.applied_vision_organs && chatOrgan(name) && <p>当前运行的器官{view.applied_vision_organs.includes(name) ? '支持' : '不支持'}视觉。</p>}
      </section>}
      <BindingPicker view={view} name={name} organ={organ} disabled={blocked}
        choose={model => change(current => ({ ...current, models: [...current.models, model] }))} />
      <Button type="button" disabled={blocked || !organ.models.length} onClick={() => change(current => ({ ...current, models: [] }))}>清空模型</Button>
    </section>
    {chatOrgan(name) ? <><label>思考等级<Select value={organ.reasoning_effort ?? ''} disabled={blocked}
      onChange={event => { const value = event.currentTarget.value || null; change(current => ({ ...current, reasoning_effort: value })) }}>
      <option value="">继承模型配置</option><option value="default">模型默认（不发送思考参数）</option>
      {choices.map(level => <option key={level} value={level}>{reasoningLabels[level] ?? level}</option>)}
      {organ.reasoning_effort && organ.reasoning_effort !== 'default' && !choices.includes(organ.reasoning_effort) &&
        <option value={organ.reasoning_effort} disabled>旧配置：{reasoningLabels[organ.reasoning_effort] ?? organ.reasoning_effort}（模型不支持）</option>}
    </Select></label>
    <OrganNumber label="温度" value={organ.temperature} minimum={0} blocked={blocked}
      editing={active => editing('temperature', active)} submit={value => change(current => ({ ...current, temperature: value }))} />
    <OrganNumber label="单次回复 token 上限" value={organ.max_tokens} minimum={1} blocked={blocked}
      editing={active => editing('max_tokens', active)} submit={value => change(current => ({ ...current, max_tokens: value }))} />
    </> : (organ.temperature != null || organ.max_tokens != null || organ.reasoning_effort) &&
      <p>已保留旧配置中的生成参数，此器官不使用温度、回复上限和思考等级。</p>}
    <div className="console-page-controls">
      {chatOrgan(name) && <Button type="button" disabled={pending || blocked} onClick={preview}>预览完整提示词</Button>}
      {name === view.planner_organ && <Button type="button" disabled={pending} onClick={tools}>工具列表</Button>}
    </div>{warning}</div></div>
  </OrganDialog>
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
    <label>{label}<Input ref={field} type="number" min={minimum} step={minimum === 0 ? 'any' : '1'}
      placeholder="留空使用模型自己的值" defaultValue={value ?? ''} disabled={blocked} aria-invalid={invalid}
      onChange={event => {
        clearTimeout(timer.current)
        setDirty(true)
        editing(true)
        setInvalid(!event.currentTarget.validity.valid)
        if (event.currentTarget.validity.valid) timer.current = setTimeout(flush, EDIT_DELAY)
      }} onBlur={() => { if (dirty) flush() }} /></label>
    {invalid && <p role="alert">{minimum ? '回复上限请填正整数或留空。' : '温度不能小于 0，可留空。'}</p>}
    {dirty && <Button type="button" size="sm" onMouseDown={event => event.preventDefault()} onClick={reset}>放弃{label}修改</Button>}
  </>
}
