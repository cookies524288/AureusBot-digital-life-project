import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { Button, Field, Textarea } from '../../ui'
import { ApiError } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
import { profileTime } from './profile-data'
import {
  categories, changeLifecycle, displayText, factHash, historyPageSize, isGuided, lifecycleHistory, lifecycleLabels,
  memoryId, previewLifecycle, readSummary, setTextRemoved, sourceKey, sourceLabel, textMemoryKey, updateText,
  type LifecycleAction, type LifecyclePlan, type MemorySource, type TextMemory,
} from './text-data'

export type TextEditorTarget = { kind: 'detail'; id: string } | { kind: 'correct'; items: TextMemory[] }
  | { kind: 'remove'; items: TextMemory[]; removed: boolean }
type EditorMode = { kind: 'detail' } | Exclude<TextEditorTarget, { kind: 'detail' }>
  | { kind: 'lifecycle'; operation: LifecycleAction; source: MemorySource; initialText: string } | { kind: 'history' }
type Run = <Value>(operation: (signal: AbortSignal) => Promise<Value>, apply: (result: Value) => void) => void
type Change = (message?: string, keepPlan?: boolean) => void

function Fields({ fields }: { fields: Array<[string, string | null | undefined]> }) {
  return <dl className="console-text-fields">{fields.filter(([, value]) => value != null).map(([label, value]) => <div key={label}>
    <dt>{label}</dt><dd>{value || '暂无'}</dd>
  </div>)}</dl>
}

function lifecycleActions(item: TextMemory): LifecycleAction[] {
  if (item.status !== 'active') return []
  if (item.is_removed) return ['restore']
  const recall = item.is_enabled ? 'disable' : 'enable'
  if (item.source?.table !== 'relations') return ['correct', recall, 'remove']
  return [item.is_frozen ? 'unfreeze' : 'freeze', item.is_protected ? 'unprotect' : 'protect',
    ...(!item.is_frozen && !item.is_protected ? [recall, 'remove'] as const : [])]
}

function Details({ item, seeGraph, choose, run, busy, changed, close }: {
  item: TextMemory; seeGraph?: (search: string) => void; choose: (mode: EditorMode) => void; run: Run
  busy: boolean; changed: Change; close: () => void
}) {
  const type = item.kind === 'summary' ? '会话总结事实' : categories[item.labels[0]]
  const isFact = item.labels[0] === 'fact_claims'
  const guided = isGuided(item)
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
      {seeGraph && <Button type="button" disabled={busy} onClick={() => {
        close()
        seeGraph((item.actor_label || item.person_key || item.text || '').trim().split(/\s+/)[0].slice(0, 60))
      }}>图谱</Button>}
      {guided && source ? <>
        {lifecycleActions(item).map(operation => <Button type="button" key={operation} disabled={busy}
          onClick={() => choose({ kind: 'lifecycle', operation, source, initialText: displayText(item.text) })}>{lifecycleLabels[operation]}</Button>)}
        <Button type="button" disabled={busy} onClick={() => choose({ kind: 'history' })}>纠错历史</Button>
      </> : item.is_removed ? <Button type="button" disabled={busy}
        onClick={() => choose({ kind: 'remove', items: [item], removed: false })}>恢复</Button> : <>
        <Button type="button" disabled={busy} onClick={() => choose({ kind: 'correct', items: [item] })}>修正</Button>
        <Button type="button" disabled={busy} onClick={() => choose({ kind: 'remove', items: [item], removed: true })}>删除</Button>
        <Button type="button" disabled={busy} onClick={() => run(signal => updateText(item, { is_enabled: !item.is_enabled }, signal), () => {
          changed(item.is_enabled ? '已停用召回' : '已恢复召回'); close()
        })}>{item.is_enabled ? '停用召回' : '恢复召回'}</Button>
      </>}
    </div>
  </>
}

function Correct({ items, run, busy, changed, close }: { items: TextMemory[]; run: Run; busy: boolean; changed: Change; close: () => void }) {
  const [saved, setSaved] = useState(() => items.map(item => displayText(item.text)))
  const [draft, setDraft] = useState(saved)
  return <form className="console-text-stack" onSubmit={event => {
    event.preventDefault()
    run(async signal => {
      const confirmed = [...saved]
      let count = 0
      try {
        for (const [index, item] of items.entries()) {
          if (draft[index] === saved[index]) continue
          await updateText(item, { text: draft[index] }, signal)
          confirmed[index] = draft[index]
          count += 1
        }
      } finally {
        if (count && !signal.aborted) { setSaved(confirmed); changed(`已保存 ${count} 条文字记忆`) }
      }
      return count
    }, () => close())
  }}>
    {items.map((item, index) => <label key={memoryId(item)}>{categories[item.labels[0]]}
      <Textarea required maxLength={20000} rows={5} value={draft[index]} disabled={busy} onChange={event => {
        const value = event.currentTarget.value
        setDraft(previous => previous.map((text, position) => position === index ? value : text))
      }} /></label>)}
    <Button type="submit" variant="primary" disabled={busy || draft.every((text, index) => text === saved[index])}>保存修正</Button>
  </form>
}

function Lifecycle({ initialText, source, operation, visible, busy, run, changed }: {
  initialText: string; source: MemorySource; operation: LifecycleAction; visible: boolean; busy: boolean; run: Run; changed: Change
}) {
  const [draft, setDraft] = useState(initialText)
  const [plan, setPlan] = useState<LifecyclePlan>()
  const [status, setStatus] = useState<'applied' | 'undone'>()
  const label = lifecycleLabels[operation]
  const recall = (state: LifecyclePlan['state']) => state.is_enabled && !state.is_removed ? '开启' : '关闭'
  if (plan) return <>
    {visible && <Fields fields={[
      ['原件版本', plan.original_version], ['旧值', displayText(plan.before_text)], ['新值', displayText(plan.after_text)],
      ['影响', `召回${recall(plan.before)} → ${recall(plan.state)}；原件保留`], ['过期时间', profileTime(plan.expires_at)],
    ]} />}
    <div className="console-text-controls" role="group" aria-label="纠错计划">
      {!status && <><Button type="button" disabled={busy} onClick={() => setPlan(undefined)}>返回草稿</Button>
        <Button type="button" variant="primary" disabled={busy} onClick={() => run(signal => changeLifecycle(plan.plan_id, 'apply', signal), receipt => {
          setStatus(receipt.status); changed('已执行', true)
        })}>确认{label}</Button></>}
      {status === 'applied' && <Button type="button" disabled={busy} onClick={() => run(signal => changeLifecycle(plan.plan_id, 'undo', signal), receipt => {
        setStatus(receipt.status); changed('已撤销', true)
      })}>撤销本次操作</Button>}
    </div>
    {status && <p role="status">{status === 'applied' ? '已执行' : '已撤销'}</p>}
  </>
  return <form className="console-text-stack" onSubmit={event => {
    event.preventDefault()
    run(signal => previewLifecycle(source, operation, operation === 'correct' ? draft : undefined, signal), setPlan)
  }}>
    <Fields fields={[[ '来源', sourceLabel(source) ]]} />
    {operation === 'correct' && <Field label="修正正文"><Textarea required rows={6} maxLength={20000} value={draft} disabled={busy}
      onChange={event => setDraft(event.currentTarget.value)} /></Field>}
    <Button type="submit" variant="primary" disabled={busy}>生成预览</Button>
  </form>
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

export function TextEditor({ target, item, close, changed, openGraph }: {
  target: TextEditorTarget; item?: TextMemory; close: () => void; changed: Change; openGraph?: (search: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const controller = useRef<AbortController>(undefined)
  const [mode, setMode] = useState<EditorMode>(target)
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
  const label = mode.kind === 'correct' ? '修正记忆' : mode.kind === 'remove' ? (mode.removed ? '移除所选文字记忆' : '恢复所选文字记忆')
    : mode.kind === 'history' ? '纠错历史' : mode.kind === 'lifecycle' ? lifecycleLabels[mode.operation]
    : item?.kind === 'summary' ? '会话总结事实' : item ? categories[item.labels[0]] : '文字记忆'
  function choose(next: EditorMode) { setError(''); setMode(next) }
  return <dialog closedby={busy ? 'closerequest' : 'any'} ref={dialog} className="ui-dialog console-text-dialog" aria-labelledby="console-text-dialog-title"
    onCancel={event => { event.preventDefault(); if (!busy) close() }}>
    <div className="console-text-stack">
      <h2 id="console-text-dialog-title">{label}</h2>
      {error && <p role="alert">{error}</p>}
      {blocked ? <p>此资料或登录状态已不可用。</p> : summarySource && summary.error
        ? <p role="alert">{summary.error instanceof ApiError && summary.error.status === 404 ? '没有此事实，或当前不可见。' : summary.error.message}</p>
        : summarySource && !detailed ? <p role="status">正在复核事实来源…</p> : <>
          {mode.kind === 'detail' && detailed && <Details item={detailed} seeGraph={openGraph} run={run} busy={busy} changed={changed} close={close} choose={choose} />}
          {mode.kind === 'correct' && <Correct items={mode.items} run={run} busy={busy} changed={changed} close={close} />}
          {mode.kind === 'remove' && <>
            <p>仅{mode.removed ? '移除' : '恢复'}本页选中的 {mode.items.length} 条文字记忆，不影响其他记录。</p>
            <p>{mode.removed ? '原件、证据和时间线保留，移除后不再参与召回或导出。' : '恢复仅撤销移除，不会启用原已停用、过期或受限的记录。'}</p>
            <Button type="button" variant="primary" disabled={busy} onClick={() => run(signal => setTextRemoved(mode.items, mode.removed, signal), receipt => {
              changed(`已${mode.removed ? '移除' : '恢复'} ${receipt.changed} 条文字记忆`); close()
            })}>{mode.removed ? '确认移除' : '确认恢复'}</Button>
          </>}
          {mode.kind === 'lifecycle' && <Lifecycle initialText={mode.initialText} source={mode.source} visible={!!detailed}
            operation={mode.operation} run={run} busy={busy} changed={changed} />}
          {mode.kind === 'history' && detailed?.source && <History source={detailed.source} run={run} busy={busy} changed={changed} />}
        </>}
      <div className="console-text-controls">
        {!blocked && detailed && target.kind === 'detail' && mode.kind !== 'detail' && <Button type="button" disabled={busy} onClick={() => choose({ kind: 'detail' })}>返回详情</Button>}
        <Button type="button" disabled={busy} onClick={close}>{mode.kind === 'remove' ? '取消' : '关闭'}</Button>
      </div>
    </div>
  </dialog>
}
