import { Button, EmptyState, IconButton, Input, Select, Textarea } from '../../ui'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'

import { getAuth } from '../../lib/auth'
import { organLabel } from '../../lib/organ-labels'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { ConfirmDialog } from '../../ui/ConfirmDialog'
import { PageHeader } from '../../ui/PageHeader'
import { catalogKey, denied, errorText, filterTemplates, readCatalog, selectTemplate, writeTemplate,
  type PromptTemplate } from './prompt-data'
import '../console-pages.css'
import './prompts.css'

const catalogOptions = { queryKey: catalogKey, queryFn: ({ signal }: { signal: AbortSignal }) => readCatalog(signal), staleTime: 60_000 }
const filterKey = ['prompts', 'filters'] as const
interface PromptFilters { organ: string; search: string }

interface Change {
  template: PromptTemplate
  source: string | null
}

export default function PromptsPage() {
  const client = useQueryClient()
  const catalog = useQuery(catalogOptions)
  const [filters, setFilters] = useState<PromptFilters>(() => client.getQueryData(filterKey) ?? { organ: '', search: '' })
  const { organ: organFilter, search } = filters
  const [selected, setSelected] = useState('')
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [receipt, setReceipt] = useState<{ key: string; message: string }>()
  const [notice, setNotice] = useState<string>()
  const [error, setError] = useState<string>()
  const [restoreTarget, setRestoreTarget] = useState<PromptTemplate>()
  const busyRef = useRef(false)
  const selectedRef = useRef('')
  selectedRef.current = selected
  const sourceInput = useRef<HTMLTextAreaElement>(null)
  const focusAfterRead = useRef(false)
  const data = denied(catalog.error) ? undefined : catalog.data
  const template = data && selectTemplate(data, selected)
  const source = template && (drafts[template.key] ?? template.source)
  const organ = organFilter && Object.hasOwn(data?.organs ?? {}, organFilter) ? organFilter : ''

  const { entries, groups, labelCounts } = useMemo(() => {
    const nextEntries = data ? filterTemplates(data, organ, search) : []
    const nextGroups = new Map<string, PromptTemplate[]>()
    const nextCounts = new Map<string, number>()
    if (data) {
      for (const entry of nextEntries) {
        nextCounts.set(entry.label, (nextCounts.get(entry.label) ?? 0) + 1)
        const group = Object.entries(data.organs).find(([, keys]) => keys.includes(entry.key))?.[0] ?? ''
        nextGroups.set(group, [...(nextGroups.get(group) ?? []), entry])
      }
    }
    return { entries: nextEntries, groups: nextGroups, labelCounts: nextCounts }
  }, [data, organ, search])

  const templateGroup = data && template
    ? Object.entries(data.organs).find(([, keys]) => keys.includes(template.key))?.[0]
    : undefined
  useInitialReadWait(catalog.isFetching, Boolean(data))

  useLayoutEffect(() => {
    if (busy || !focusAfterRead.current) return
    focusAfterRead.current = false
    if (sourceInput.current) return focusAfterRouteEntrance(sourceInput.current)
  }, [busy])

  function updateFilters(next: PromptFilters) {
    client.setQueryData(filterKey, next)
    setFilters(next)
  }

  async function run(change?: Change) {
    const session = getAuth()
    if (session.mode !== 'ready' || busyRef.current) return
    const ownsSession = () => getAuth() === session
    let nextReceipt = receipt
    busyRef.current = true
    setBusy(true)
    setError(undefined)
    setNotice(undefined)
    try {
      await runActiveRequest(async () => {
        if (change) {
          await writeTemplate(change.template, change.source)
          if (!ownsSession()) return
          nextReceipt = { key: change.template.key, message: change.source === null ? '已恢复默认模板。' : '已保存提示词。' }
          setReceipt(nextReceipt)
        }
        await client.cancelQueries({ queryKey: catalogKey, exact: true })
        if (!ownsSession()) return
        const refreshedCatalog = await client.fetchQuery({ ...catalogOptions, staleTime: 0 })
        if (!ownsSession()) return
        if (nextReceipt) {
          const clearedKey = nextReceipt.key
          setDrafts(previous => {
            if (!(clearedKey in previous)) return previous
            const next = { ...previous }
            delete next[clearedKey]
            return next
          })
          setNotice(nextReceipt.message)
          setReceipt(undefined)
        }
        if (nextReceipt && selectTemplate(refreshedCatalog, selectedRef.current)?.key === nextReceipt.key) {
          focusAfterRead.current = true
        }
      }, change ? 'save' : 'read')
    } catch (failure) {
      if (ownsSession()) {
        setError((nextReceipt ? '写入已确认，但重新读取失败：' : '') + errorText(failure))
      }
    } finally {
      busyRef.current = false
      if (ownsSession()) setBusy(false)
    }
  }

  return <section className="prompts-page" aria-labelledby="prompts-title">
    <PageHeader headingId="prompts-title" title="高级提示词模板" subtitle="这里编辑器官使用的提示词片段。手动保存后，下一次组装请求就会使用新内容。" actions={
      receipt || catalog.error
        ? <Button size="sm" disabled={busy || catalog.isFetching} onClick={() => void run()}>重新读取提示词</Button>
        : <IconButton icon="refresh" label="刷新提示词" disabled={busy || catalog.isFetching} onClick={() => void run()} />} />
    <details className="prompts-muted">
      <summary>人设、发言规则和单个会话的要求在哪里改？</summary>
      <p>身份和性格在「人设」修改。按场景约束说话方式，请到「设置 → 聊天与回复 → 发言规则与文字整理」。</p>
      <p>只对一个会话生效的要求在「平台 → 会话设置」修改。人工固定提示词只能由你编辑，优先于会话注意事项。允许自动更新时，助手也能修改注意事项。</p>
      <p>在「器官」预览已保存模板的合成示例。要核对最近实际发出的请求，请看「观察」。</p>
    </details>
    {notice && <p role="status" className="console-page-banner">{notice}</p>}
    {receipt && <p role="status">{receipt.message} 等待重新读取。</p>}
    {(error || catalog.error) && <p role="alert" className="console-page-error">{error || errorText(catalog.error)}</p>}
    {catalog.isPending && <p role="status">正在读取提示词…</p>}
    {data && <div className="prompts-layout">
      <div className="ui-card prompts-directory">
        <label>器官<Select value={organ} onChange={event => updateFilters({ ...filters, organ: event.target.value })}><option value="">全部器官</option>
          {Object.keys(data.organs).map(name => <option key={name} value={name}>{organLabel(name)}</option>)}</Select></label>
        <label>搜索模板<Input type="search" value={search} onChange={event => updateFilters({ ...filters, search: event.target.value })} /></label>
        <div className="prompts-entries" role="group" aria-label="提示词目录">
          {[...groups].map(([group, groupEntries]) => <section className="prompts-group" key={group || 'other'}>
            <h3>{group ? organLabel(group) : '其他'}</h3>
            <div className="prompts-group-list">
              {groupEntries.map(entry => <Button variant={entry.key === template?.key ? 'default' : 'ghost'} data-motion-press="none" key={entry.key} type="button" aria-pressed={entry.key === template?.key} onClick={() => {
                setSelected(entry.key)
                setNotice(undefined)
                setError(undefined)
                sourceInput.current?.focus()
              }}>{(labelCounts.get(entry.label) ?? 0) > 1 ? `${organLabel(group)} · ${entry.label}` : entry.label}</Button>)}
            </div>
          </section>)}
          {!entries.length && <EmptyState compact title="没有匹配的提示词。" />}
        </div>
      </div>
      {template && source !== undefined && <div className="ui-card prompts-editor">
        <label htmlFor="prompt-source">{templateGroup ? `${organLabel(templateGroup)} · ` : ''}{template.label}</label>
        <span className="prompts-muted" role="status">{template.editable
          ? (template.customized ? '自定义 · 可编辑，恢复默认会清除本项自定义内容和草稿' : '默认 · 可编辑')
          : '固定片段 · 只读，不能修改或恢复'}
          {source !== template.source && ' · 有未保存草稿'}</span>
        <div className="prompts-muted" id="prompt-variables">{template.variables.length
          ? `变量　${template.variables.map(variable => `$${variable}`).join('、')}` : '无变量'}</div>
        <Textarea id="prompt-source" ref={sourceInput} aria-describedby="prompt-variables" value={source}
          readOnly={!template.editable || busy || Boolean(receipt)} onChange={event => {
            const value = event.target.value
            setDrafts(previous => ({ ...previous, [template.key]: value }))
          }} />
        <div className="prompts-actions">
          {template.editable && <Button type="button" variant="primary" disabled={busy || Boolean(receipt) || source === template.source}
            onClick={() => void run({ template, source })}>保存</Button>}
          <Button type="button" disabled={!template.editable || !template.customized || busy || Boolean(receipt)}
            onClick={() => setRestoreTarget(template)}>恢复默认</Button>
        </div>
      </div>}
    </div>}
    <ConfirmDialog
      open={Boolean(restoreTarget)}
      title="恢复默认模板"
      message={restoreTarget ? `确定要将「${restoreTarget.label}」恢复为默认模板吗？当前自定义内容及未保存草稿将被清除。` : undefined}
      confirmLabel="确认恢复"
      cancelLabel="取消"
      danger
      pending={busy}
      onCancel={() => setRestoreTarget(undefined)}
      onConfirm={() => {
        const target = restoreTarget
        setRestoreTarget(undefined)
        if (target) void run({ template: target, source: null })
      }}
    />
  </section>
}
