import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { Button, Field, Textarea } from '../../ui'
import { ApiError } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
import { profileTime } from './profile-data'
import {
  categories, changeLifecycle, displayText, factHash, historyPageSize, isGuided, lifecycleHistory, lifecycleLabels,
  readSummary, sourceKey, sourceLabel, textMemoryKey, writeMemory,
  type MemorySource, type TextMemory,
} from './text-data'

export type TextEditorTarget = { id: string; action: 'detail' | 'correct' | 'remove' | 'restore' }
type EditorMode = TextEditorTarget['action'] | 'history'
type Run = <Value>(operation: (signal: AbortSignal) => Promise<Value>, apply: (result: Value) => void) => void
type Change = (message?: string, keepPlan?: boolean) => void

function Fields({ fields }: { fields: Array<[string, string | null | undefined]> }) {
  return <dl className="console-text-fields">{fields.filter(([, value]) => value != null).map(([label, value]) => <div key={label}>
    <dt>{label}</dt><dd>{value || '暂无'}</dd>
  </div>)}</dl>
}

function Details({ item, seeGraph, choose, close }: {
  item: TextMemory; seeGraph?: (search: string) => void; choose: (mode: EditorMode) => void; close: () => void
}) {
  const type = item.kind === 'summary' ? '会话总结事实' : categories[item.labels[0]]
  const isFact = item.labels[0] === 'fact_claims'
  const relation = item.source?.table === 'relations'
  const related = [item.actor_label && `人物：${item.actor_label}`, ...(item.evidence ?? []).map(entry =>
    [entry.kind, entry.source ? sourceLabel(entry.source) : entry.reference, entry.status].filter(Boolean).join(' · '))].filter(Boolean).join('\n')
  const source = item.source
  return <>
    <Fields fields={[
      ['类型与来源', `${type} · ${sourceLabel(item.source)}`],
      ['事实标识', isFact ? [factHash(item.actor_label), `#${item.entry_id}`].filter(Boolean).join(' · ') : null],
      ['时间', profileTime(item.recorded_at)], ['全文', displayText(item.text)], ['来源', sourceLabel(item.source)],
      ['关联条目', related], ['原件', item.original_text && displayText(item.original_text)],
      ['状态', item.kind === 'summary' && item.status === 'superseded' ? '已更正' : null],
      ['召回状态', item.is_recallable ? '参与召回' : '不参与召回'],
      ['关系状态', relation ? item.is_frozen ? '已冻结' : item.is_protected ? '受保护' : '正常' : null],
    ]} />
    <div className="console-text-controls" role="group" aria-label="记忆操作">
      {seeGraph && <Button type="button" onClick={() => {
        close()
        seeGraph((item.actor_label || item.person_key || item.text || '').trim().split(/\s+/)[0].slice(0, 60))
      }}>图谱</Button>}
      {isGuided(item) && source && <Button onClick={() => choose('history')}>纠错历史</Button>}
    </div>
  </>
}

function History({ source, run, busy, changed }: { source: MemorySource; run: Run; busy: boolean; changed: Change }) {
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const result = useQuery({ queryKey: [...textMemoryKey, 'history', sourceKey(source), offset, revision],
    queryFn: ({ signal }) => lifecycleHistory(source, offset, signal), staleTime: 0, gcTime: 0 })
  if (result.error) return <p role="alert">{result.error.message}</p>
  if (!result.data) return <p role="status">正在读取纠错历史…</p>
  const { items, total } = result.data
  return <>
    <p role="status">{total ? `${offset + 1}–${offset + items.length} / ${total} 项` : '没有已执行的操作'}</p>
    {items.map(operation => <section key={operation.plan_id}>
      <Fields fields={[
        [lifecycleLabels[operation.action], profileTime(operation.applied_at)],
        ['撤销日期', operation.undone_at && profileTime(operation.undone_at)],
      ]} />
      {operation.can_undo && <Button type="button" disabled={busy} onClick={() => run(signal => changeLifecycle(operation.plan_id, 'undo', signal), () => {
        setRevision(previous => previous + 1); changed('已撤销')
      })}>撤销此操作</Button>}
    </section>)}
    <div className="console-text-controls" role="group" aria-label="纠错历史分页">
      <Button type="button" disabled={busy || offset === 0} onClick={() => setOffset(offset - historyPageSize)}>上一页</Button>
      <Button type="button" disabled={busy || offset + historyPageSize >= total} onClick={() => setOffset(offset + historyPageSize)}>下一页</Button>
    </div>
  </>
}

export function TextEditor({ action, item, close, changed, openGraph }: {
  action: TextEditorTarget['action']; item: TextMemory; close: () => void; changed: Change; openGraph?: (search: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const controller = useRef<AbortController>(undefined)
  const [mode, setMode] = useState<EditorMode>(action)
  const [draft, setDraft] = useState(displayText(item.text))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [blocked, setBlocked] = useState(false)
  const summarySource = item?.kind === 'summary' ? item.source : null
  const summary = useQuery({ queryKey: [...textMemoryKey, 'fact', summarySource && sourceKey(summarySource)],
    queryFn: ({ signal }) => readSummary(summarySource!, signal), enabled: !!summarySource, staleTime: 0, gcTime: 0 })
  const detailed = summarySource ? item && summary.data && { ...item, ...summary.data } : item
  useEffect(() => {
    if (summary.error instanceof ApiError && [403, 404].includes(summary.error.status)) changed()
  }, [summary.error])
  useEffect(() => {
    const element = dialog.current
    const opener = document.activeElement
    element?.showModal()
    return () => {
      controller.current?.abort()
      element?.close()
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus()
    }
  }, [])

  const run: Run = (operation, apply) => {
    if (controller.current) return
    const request = new AbortController()
    controller.current = request
    setBusy(true)
    setError('')
    void runActiveRequest(() => operation(request.signal), 'save').then(result => {
      if (!request.signal.aborted) apply(result)
    }).catch((failure: unknown) => {
      if (request.signal.aborted) return
      setError(failure instanceof Error ? failure.message : String(failure))
      if (failure instanceof ApiError && [401, 403, 404].includes(failure.status)) {
        setBlocked(true)
        changed()
      }
    }).finally(() => {
      if (controller.current === request) controller.current = undefined
      if (!request.signal.aborted) setBusy(false)
    })
  }
  const label = { correct: '编辑记忆', remove: '删除记忆', restore: '恢复记忆', history: '纠错历史', detail: categories[item.labels[0]] }[mode]
  function choose(next: EditorMode) { setError(''); setMode(next) }
  return <dialog closedby={busy ? 'closerequest' : 'any'} ref={dialog} className="ui-dialog console-text-dialog" aria-labelledby="console-text-dialog-title"
    onCancel={event => { event.preventDefault(); if (!busy) close() }}>
    <div className="console-text-stack">
      <h2 id="console-text-dialog-title">{label}</h2>
      {error && <p role="alert">{error}</p>}
      {blocked ? <p>此资料或登录状态已不可用。</p> : summarySource && summary.error
        ? <p role="alert">{summary.error instanceof ApiError && summary.error.status === 404 ? '没有此事实，或当前不可见。' : summary.error.message}</p>
        : summarySource && !detailed ? <p role="status">正在复核事实来源…</p> : <>
          {mode === 'detail' && detailed && <Details item={detailed} seeGraph={openGraph} close={close} choose={choose} />}
          {mode === 'correct' && <form className="console-text-stack" onSubmit={event => {
            event.preventDefault()
            run(signal => writeMemory(item, 'correct', signal, draft), () => { changed('记忆已保存'); close() })
          }}>
            <Field label="记忆正文"><Textarea required maxLength={20000} rows={5} value={draft} disabled={busy}
              onChange={event => setDraft(event.currentTarget.value)} /></Field>
            <Button type="submit" variant="primary" disabled={busy || !draft.trim() || draft === displayText(item.text)}>保存</Button>
          </form>}
          {(mode === 'remove' || mode === 'restore') && <>
            <p>{displayText(item.text)}</p>
            <p>{mode === 'remove' ? '删除后将停止召回，可在“查看已移除”中恢复。' : '恢复后沿用这条记忆原有的启停设置。'}</p>
            <Button variant="primary" disabled={busy} onClick={() => run(signal => writeMemory(item, mode, signal), () => {
              changed(mode === 'remove' ? '记忆已删除' : '记忆已恢复'); close()
            })}>{mode === 'remove' ? '确认删除' : '确认恢复'}</Button>
          </>}
          {mode === 'history' && detailed?.source && <History source={detailed.source} run={run} busy={busy} changed={changed} />}

        </>}
      <div className="console-text-controls">
        {!blocked && detailed && mode === 'history' && <Button type="button" disabled={busy} onClick={() => choose('detail')}>返回详情</Button>}
        <Button type="button" disabled={busy} onClick={close}>{mode === 'remove' ? '取消' : '关闭'}</Button>
      </div>
    </div>
  </dialog>
}
