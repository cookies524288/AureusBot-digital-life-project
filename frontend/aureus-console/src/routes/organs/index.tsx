import { Button, Select, Input } from '../../ui'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { organLabel } from '../../lib/organ-labels'
import { queryKeys } from '../../lib/query'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { PromptPreview } from '../prompts/prompt-preview'
import { bindOrgan, modelsOptions, queueModelsEdit, sameModelsValue, type ModelsView, type Organ } from '../models/models-data'
import { allowedEfforts, asOrgan, embeddingOrgan, missingBindings, moveBinding, organConnections, organNames, reasoningLabels } from './organ-data'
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
  const editor = useRef<Dialog>(undefined)
  const organTrigger = useRef<HTMLElement | null>(null)
  const [tools, setTools] = useState('')
  const [preview, setPreview] = useState('')
  const revision = useRef(0)
  const [receipt, setReceipt] = useState<{ restart: boolean; name: string }>()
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
    setPreview('')
    setTools('')
    setReceipt(undefined)
  }, [denied])

  function openOrgan(name: string) {
    if (!data || models.error) return
    organTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setDialog({ name, value: asOrgan(data, name), revision: ++revision.current, pending: false })
  }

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
      const result = await runActiveRequest(() => queueModelsEdit(client, data.config, bindOrgan(next.name, () => value)), 'save')
      if (!live()) return
      void client.invalidateQueries({ queryKey: queryKeys.overview })
      setReceipt({ restart: result.reply.restart_required, name: next.name })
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
    <header className="console-page-header"><h1 id="organs-title">器官</h1>
      <Button type="button" variant="ghost" data-motion-press="none" disabled={models.isFetching}
        onClick={() => void runActiveRequest(() => models.refetch())}>刷新器官</Button></header>
    {models.isPending && <p role="status">正在读取模型与器官配置…</p>}
    {models.error && <div role="alert" className="console-page-error">{organError(models.error)}
      <Button type="button" disabled={models.isFetching} onClick={() => void runActiveRequest(() => models.refetch())}>重新读取配置</Button></div>}
    {receipt && !dialog && <Receipt {...receipt} />}
    {data && <>
      {!data.exists && <p role="status">模型配置文件尚未生成；下列为服务端当前生效的器官默认值。</p>}
      {unconfigured > 0 && <p className="console-page-banner" role="status">{unconfigured} 个器官未配置模型。</p>}
      {missingCount > 0 && <p className="console-page-banner" role="status">{missingCount} 个器官的模型引用失效。</p>}
      {names.length ? <FlowBoard nodes={names.map(name => {
          const organ = asOrgan(data, name)
          const missing = missingBindings(data.config, organ)
          const label = organLabel(name)
          const state = missing.length ? '模型引用失效' : organ.models.length ? '已配置模型' : '未配置模型'
          return { id: name, label, content: <><strong>{label}</strong>
            <span className="organ-flow-code">{state}</span>
            <span className={`organ-flow-status${missing.length ? ' organ-missing' : organ.models.length ? '' : ' organ-unset'}`}
              title={state} aria-label={state} /></> }
        })}
        edges={edges} core={core} layoutKey="aureus.organ-layout.v1" onOpen={openOrgan}
        settings={<Link to="/config" search={{ focus: 'exploration.search_provider' }}>配置网页搜索</Link>} /> : <p>没有可显示的器官。</p>}
      {data.warnings.map(warning => <p className="console-page-banner" role="status" key={warning}>{warning}</p>)}
      <HeartbeatFlow />
      {dialog && <OrganEditor key={dialog.name} view={data} dialog={dialog} receipt={receipt?.name === dialog.name ? receipt : undefined}
        close={() => setDialog(undefined)} change={update => void save(update)} reread={() => void reread()}
        preview={() => setPreview(dialog.name)} tools={() => setTools(dialog.name)} />}
      {preview && <PromptPreview organ={preview} close={() => setPreview('')}
        closeParent={() => setDialog(undefined)} restoreParentFocus={() => organTrigger.current?.focus()} />}
      {tools && <PlannerTools organ={tools} close={() => setTools('')} />}
    </>}
  </section>
}

function Receipt({ name, restart }: { name: string; restart: boolean }) {
  return <p role="status">{organLabel(name)} 配置已保存并读回。{restart && '重启程序后生效。'}</p>
}

function OrderIcon({ down = false }: { down?: boolean }) {
  return <svg aria-hidden="true" viewBox="0 0 16 16" fill="currentColor" shapeRendering="crispEdges">
    <path transform={down ? 'translate(0 16) scale(1 -1)' : undefined}
      d="M7 2h2v1h1v1h1v1h1v1h1v2h-2V7h-1V6H9v8H7V6H6v1H5v1H3V6h1V5h1V4h1V3h1z" /></svg>
}

function OrganEditor({ view, dialog, receipt, close, change, reread, preview, tools }: {
  view: ModelsView; dialog: Dialog; receipt?: { name: string; restart: boolean }
  close: () => void; change: (update: (organ: Organ) => Organ) => void; reread: () => void; preview: () => void; tools: () => void
}) {
  const { name, value: organ, pending, failure, revision } = dialog
  const dragIndex = useRef<number>(undefined)
  const blocked = Boolean(failure)
  const choices = allowedEfforts(view, organ)
  const missing = missingBindings(view.config, organ)
  const warning = missing.length > 0 && <p role="alert">此器官仍引用不存在的模型：{missing.join('、')}。模型删除不会自动改选其它模型。</p>
  const move = (from: number, to: number) => change(current => ({ ...current, models: moveBinding(current.models, from, to) }))
  return <OrganDialog title={organLabel(name)} drawer onClose={close} locked={pending}
    className={embeddingOrgan(name) ? 'organ-embedding-dialog' : ''}>
    {pending && <p role="status">正在核对最新器官配置…</p>}
    {failure && <div role="alert"><p>{failure} 未自动重试。</p>
      <Button type="button" disabled={pending} onClick={reread}>放弃草稿并重新读取</Button></div>}
    {receipt && <Receipt {...receipt} />}
    <div className="organ-editor-layout">
    {embeddingOrgan(name) && <aside className="organ-index-panel" aria-label="当前嵌入统计">
      <h3>当前嵌入统计</h3><div className="organ-index-items" aria-live="polite">
      {pending || blocked ? <p role="status">模型配置改动尚未确认，未显示旧索引统计。</p>
        : <IndexProgress organ={name} revision={revision} />}</div>
    </aside>}
    <div><section aria-label="有序模型绑定" className="organ-editor-section">
      {organ.models.length ? <ol className="organ-binding-list">{organ.models.map((model, index) => {
        const unavailable = !view.config.models.some(item => item.name === model)
        return <li key={`${model}:${index}`} draggable={!blocked} onDragStart={() => { dragIndex.current = index }}
          onDragOver={event => event.preventDefault()} onDragEnd={() => { dragIndex.current = undefined }} onDrop={event => {
            event.preventDefault()
            if (dragIndex.current !== undefined) move(dragIndex.current, index)
            dragIndex.current = undefined
          }}>
          <span className="organ-order">{index + 1}</span><span className={`organ-model-name${unavailable ? ' organ-missing' : ''}`}>{model}</span>
          <Button type="button" aria-label={`上移 ${model}`} disabled={blocked || index === 0} onClick={() => move(index, index - 1)}><OrderIcon /></Button>
          <Button type="button" aria-label={`下移 ${model}`} disabled={blocked || index === organ.models.length - 1}
            onClick={() => move(index, index + 1)}><OrderIcon down /></Button>
          <Button type="button" aria-label={`移除 ${model}`} disabled={blocked} onClick={() => change(current => ({ ...current,
            models: current.models.filter((_, row) => row !== index) }))}>移除</Button>
        </li>
      })}</ol> : <p className="organ-binding-empty">{organLabel(name)}未配置模型</p>}
      <BindingPicker view={view} name={name} organ={organ} disabled={blocked}
        choose={model => change(current => ({ ...current, models: [...current.models, model] }))} />
      <Button type="button" disabled={blocked || !organ.models.length} onClick={() => change(current => ({ ...current, models: [] }))}>清空模型</Button>
    </section>
    <label>思考等级<Select value={organ.reasoning_effort ?? ''} disabled={blocked}
      onChange={event => { const value = event.currentTarget.value || null; change(current => ({ ...current, reasoning_effort: value })) }}>
      <option value="">继承模型配置</option><option value="default">模型默认（不发送思考参数）</option>
      {choices.map(level => <option key={level} value={level}>{reasoningLabels[level] ?? level}</option>)}
      {organ.reasoning_effort && organ.reasoning_effort !== 'default' && !choices.includes(organ.reasoning_effort) &&
        <option value={organ.reasoning_effort} disabled>旧配置：{reasoningLabels[organ.reasoning_effort] ?? organ.reasoning_effort}（模型不支持）</option>}
    </Select></label>
    <label>温度<Input key={`temp:${organ.temperature}`} type="number" min="0" step="any" placeholder="留空使用模型自己的值" defaultValue={organ.temperature ?? ''} disabled={blocked}
      onBlur={event => {
        const field = event.currentTarget
        if (field.reportValidity()) change(current => ({ ...current, temperature: field.value === '' ? null : field.valueAsNumber }))
      }} /></label>
    <label>单次回复 token 上限<Input key={`tokens:${organ.max_tokens}`} type="number" min="1" step="1" defaultValue={organ.max_tokens ?? ''} disabled={blocked}
      onBlur={event => {
        const field = event.currentTarget
        if (field.reportValidity()) change(current => ({ ...current, max_tokens: field.value === '' ? null : field.valueAsNumber }))
      }} /></label>
    <div className="console-page-controls">
      <Button type="button" disabled={pending || blocked} onClick={preview}>预览完整提示词</Button>
      {name === view.planner_organ && <Button type="button" disabled={pending} onClick={tools}>工具列表</Button>}
    </div>{warning}</div></div>
  </OrganDialog>
}
