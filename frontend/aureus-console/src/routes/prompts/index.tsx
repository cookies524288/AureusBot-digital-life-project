import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'

import { getAuth } from '../../lib/auth'
import { organLabel } from '../../lib/organ-labels'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { runActiveRequest } from '../../lib/wait'
import { LoadingDots, Badge, Card, ConfirmDialog, EmptyState, Field, IconButton, Inline,
  ReceiptAction, RegionFeedback, ResourcePage, SearchField, Select, Stack, Textarea } from '../../ui'
import { DirectoryEditor } from '../../ui/editors'
import { catalogKey, denied, errorText, filterTemplates, readCatalog, selectTemplate, writeTemplate,
  type PromptTemplate } from './prompt-data'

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

  const entries = useMemo(() => {
    if (!data) return []
    return filterTemplates(data, organ, search).map(entry => {
      const group = Object.entries(data.organs).find(([, keys]) => keys.includes(entry.key))?.[0]
      return { id: entry.key, label: entry.label, group: group ? organLabel(group) : '其他' }
    })
  }, [data, organ, search])

  const templateGroup = data && template
    ? Object.entries(data.organs).find(([, keys]) => keys.includes(template.key))?.[0]
    : undefined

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

  const message = error || (catalog.error ? errorText(catalog.error) : undefined)
  const retry = Boolean(receipt || catalog.error)
  const feedback = <RegionFeedback operation="提示词状态" announcement={message ? 'alert' : 'status'}
    phase={message ? 'error' : busy ? 'pending' : notice ? 'success' : 'idle'}
    message={message ?? (busy ? '正在更新提示词…' : notice)} />
  return <ResourcePage title="高级提示词模板" headingId="prompts-title"
    actions={<IconButton icon="refresh" label={retry ? '重新读取提示词' : '刷新提示词'}
      disabled={busy || catalog.isFetching} onClick={() => void run()} />}
    empty={denied(catalog.error) && feedback}
    list={!denied(catalog.error) && <DirectoryEditor label="提示词目录" selected={template?.key} items={entries} compact="stacked"
      empty={catalog.isPending ? <LoadingDots label="正在读取提示词目录…" /> : data && <EmptyState compact title="没有匹配的提示词。" />} onSelect={key => {
        setSelected(key)
        setNotice(undefined)
        if (!receipt) setError(undefined)
        sourceInput.current?.focus()
      }} filters={<>
        <Field label="器官"><Select disabled={!data} value={organ} options={[
          { value: '', label: '全部器官' },
          ...Object.keys(data?.organs ?? {}).map(name => ({ value: name, label: organLabel(name) })),
        ]} onChange={event => updateFilters({ ...filters, organ: event.target.value })} /></Field>
        <Field label="搜索模板"><SearchField value={search}
          onChange={event => updateFilters({ ...filters, search: event.target.value })} /></Field>
      </>}>
      {catalog.isPending ? <Card><LoadingDots label="正在读取提示词…" /></Card> : template && source !== undefined ? <Card><Stack>
        <Inline gap="sm" role="status">
          {templateGroup && <Badge>{organLabel(templateGroup)}</Badge>}
          <Badge>{template.editable ? (template.customized ? '自定义' : '默认') : '固定片段（只读）'}</Badge>
          {source !== template.source && <Badge tone="warn">未保存</Badge>}
        </Inline>
        <Field label={template.label} description={template.variables.length
          ? <Inline gap="xs" aria-label="变量">{template.variables.map(variable =>
            <Badge key={variable}>{'$' + variable}</Badge>)}</Inline> : undefined}>
          <Textarea source id="prompt-source" ref={sourceInput} value={source}
            readOnly={!template.editable || busy || Boolean(receipt)} onChange={event => {
              const value = event.target.value
              setNotice(undefined)
              setDrafts(previous => ({ ...previous, [template.key]: value }))
            }} />
        </Field>
        <Inline role="group" aria-label="模板操作">
          {template.editable && <ReceiptAction icon="save" operation="保存" label="保存" variant="primary"
            phase={busy ? 'pending' : 'idle'} disabled={Boolean(receipt) || source === template.source}
            onClick={() => void run({ template, source })} />}
          <IconButton icon="reset" label="恢复默认" disabled={!template.editable || !template.customized || busy || Boolean(receipt)}
            onClick={() => setRestoreTarget(template)} />
        </Inline>
        {feedback}
      </Stack></Card> : <>{data && <EmptyState compact title="没有可用模板" />}{feedback}</>}
    </DirectoryEditor>}
    dialogs={data && <ConfirmDialog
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
    />} />
}
