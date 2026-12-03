import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'

import { getAuth } from '../../lib/auth'
import { organLabel } from '../../lib/organ-labels'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { catalogKey, denied, errorText, filterTemplates, readCatalog, selectTemplate, writeTemplate,
  type PromptTemplate } from './prompt-data'
import '../console-pages.css'
import './prompts.css'

const viewKey = ['prompts', 'view'] as const
const catalogOptions = { queryKey: catalogKey, queryFn: ({ signal }: { signal: AbortSignal }) => readCatalog(signal), staleTime: 60_000 }

interface Change {
  template: PromptTemplate
  source: string | null
}

interface View {
  organ: string
  search: string
  selected: string
  drafts: Record<string, string>
  busy?: boolean
  receipt?: { key: string; message: string }
  notice?: string
  error?: string
}

const initialView: View = { organ: '', search: '', selected: '', drafts: {} }

export default function PromptsPage() {
  const client = useQueryClient()
  const catalog = useQuery(catalogOptions)
  const { data: view } = useQuery({ queryKey: viewKey, queryFn: () => initialView, initialData: initialView,
    enabled: false, gcTime: Infinity })
  const sourceInput = useRef<HTMLTextAreaElement>(null)
  const data = denied(catalog.error) ? undefined : catalog.data
  const template = data && selectTemplate(data, view.selected)
  const source = template && (view.drafts[template.key] ?? template.source)
  const organ = view.organ && Object.hasOwn(data?.organs ?? {}, view.organ) ? view.organ : ''
  const entries = data ? filterTemplates(data, organ, view.search) : []
  const groups = new Map<string, PromptTemplate[]>()
  const labelCounts = new Map<string, number>()
  if (data) {
    for (const entry of entries) {
      labelCounts.set(entry.label, (labelCounts.get(entry.label) ?? 0) + 1)
      const group = Object.entries(data.organs).find(([, keys]) => keys.includes(entry.key))?.[0] ?? ''
      groups.set(group, [...(groups.get(group) ?? []), entry])
    }
  }
  const templateGroup = data && template
    ? Object.entries(data.organs).find(([, keys]) => keys.includes(template.key))?.[0]
    : undefined
  useInitialReadWait(catalog.isFetching, Boolean(data))

  const updateView = (update: (previous: View) => View) => client.setQueryData<View>(viewKey, previous => update(previous ?? initialView))

  async function run(change?: Change) {
    const session = getAuth()
    if (session.mode !== 'ready' || client.getQueryData<View>(viewKey)?.busy) return
    const ownsSession = () => getAuth() === session
    let receipt = view.receipt
    updateView(previous => ({ ...previous, busy: true, error: undefined, notice: undefined }))
    try {
      await runActiveRequest(async () => {
        if (change) {
          await writeTemplate(change.template, change.source)
          if (!ownsSession()) return
          receipt = { key: change.template.key, message: change.source === null ? '已恢复默认模板。' : '已保存提示词。' }
          updateView(previous => ({ ...previous, receipt }))
        }
        await client.cancelQueries({ queryKey: catalogKey, exact: true })
        if (!ownsSession()) return
        const refreshedCatalog = await client.fetchQuery({ ...catalogOptions, staleTime: 0 })
        if (!ownsSession()) return
        updateView(previous => {
          const drafts = { ...previous.drafts }
          if (receipt) delete drafts[receipt.key]
          return { ...previous, drafts, notice: receipt?.message, receipt: undefined }
        })
        const selection = client.getQueryData<View>(viewKey)?.selected ?? ''
        if (receipt && selectTemplate(refreshedCatalog, selection)?.key === receipt.key) {
          sourceInput.current?.focus()
        }
      }, change ? 'save' : 'read')
    } catch (error) {
      if (ownsSession()) updateView(previous => ({ ...previous,
        error: (receipt ? '写入已确认，但重新读取失败：' : '') + errorText(error) }))
    } finally {
      if (ownsSession()) updateView(previous => ({ ...previous, busy: false }))
    }
  }

  return <section className="prompts-page" aria-labelledby="prompts-title">
    <header className="console-page-header"><h1 id="prompts-title">Prompt 管理</h1>
      <button type="button" className="prompts-refresh" disabled={view.busy || catalog.isFetching} onClick={() => void run()}>
        {view.receipt || catalog.error ? '重新读取提示词' : '刷新提示词'}</button></header>
    {view.notice && <p role="status" className="console-page-banner">{view.notice}</p>}
    {view.receipt && <p role="status">{view.receipt.message} 等待重新读取。</p>}
    {(view.error || catalog.error) && <p role="alert" className="console-page-error">{view.error || errorText(catalog.error)}</p>}
    {catalog.isPending && <p role="status">正在读取提示词…</p>}
    {data && <div className="prompts-layout">
      <div className="prompts-directory">
        <label>器官<select value={organ} onChange={event => {
          const value = event.target.value
          updateView(previous => ({ ...previous, organ: value }))
        }}><option value="">全部器官</option>
          {Object.keys(data.organs).map(name => <option key={name} value={name}>{name.toUpperCase()}</option>)}</select></label>
        <label>搜索模板<input type="search" value={view.search} onChange={event => {
          const value = event.target.value
          updateView(previous => ({ ...previous, search: value }))
        }} /></label>
        <div className="prompts-entries" role="group" aria-label="提示词目录">
          {[...groups].map(([group, groupEntries]) => <section className="prompts-group" key={group || 'other'}>
            <h3>{group ? organLabel(group) : '其他'}</h3>
            <div className="prompts-group-list">
              {groupEntries.map(entry => <button key={entry.key} type="button" aria-pressed={entry.key === template?.key} onClick={() => {
                updateView(previous => ({ ...previous, selected: entry.key, notice: undefined, error: undefined }))
                sourceInput.current?.focus()
              }}>{(labelCounts.get(entry.label) ?? 0) > 1 ? `${organLabel(group)} · ${entry.label}` : entry.label}</button>)}
            </div>
          </section>)}
          {!entries.length && <p className="prompts-empty">没有匹配的提示词。</p>}
        </div>
      </div>
      {template && source !== undefined && <div className="prompts-editor">
        <label htmlFor="prompt-source">{templateGroup ? `${organLabel(templateGroup)} · ` : ''}{template.label}</label>
        <span className="prompts-muted" role="status">{template.editable ? template.customized ? '自定义' : '默认' : '固定片段'}</span>
        <div className="prompts-muted" id="prompt-variables">{template.variables.length
          ? `变量　${template.variables.map(variable => `$${variable}`).join('、')}` : '无变量'}</div>
        <textarea id="prompt-source" ref={sourceInput} aria-describedby="prompt-variables" value={source}
          readOnly={!template.editable || view.busy || Boolean(view.receipt)} onChange={event => {
            const value = event.target.value
            updateView(previous => ({ ...previous, drafts: { ...previous.drafts, [template.key]: value } }))
          }} />
        <div className="prompts-actions">
          {template.editable && <button type="button" className="console-primary" disabled={view.busy || Boolean(view.receipt) || source === template.source}
            onClick={() => void run({ template, source })}>保存</button>}
          <button type="button" disabled={!template.editable || view.busy || Boolean(view.receipt)}
            onClick={() => void run({ template, source: null })}>恢复默认</button>
        </div>
      </div>}
    </div>}
  </section>
}
