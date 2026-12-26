import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { beginActiveRequest } from '../../lib/wait'
import { Button, ConfirmDialog, Field, Inline, Input, Pager, ScrollEdge, Select } from '../../ui'
import {
  changeHistory, historyPageSize, pageHistory, previewHistory, readHistory, selectionProblem,
  type HistoryChange, type HistoryJob, type HistoryPlan, type HistorySelection,
} from './backfill-data'
import { profileTime } from './profile-data'

const modes = { priority: '优先消息', selected: '指定范围', all: '全部剩余消息' }
const states = { running: '进行中', paused: '已暂停', cancelled: '已取消', completed: '已完成' }
const explanations = {
  priority: '选择可核实的维护者发言、直接对话和明确的纠错消息。',
  selected: '只选同时满足各项条件的消息。按运行时区筛选日期，可能读取相关的早期上下文。',
  all: '选择升级分界前所有仍可处理且尚未整理的消息。',
}
const spending = '确认后会在空闲且预算允许时处理。语义去重、失败重试、更新画像和向量索引也可能消耗模型预算。'

export function MemoryHistory() {
  const [open, setOpen] = useState(false)
  return <details className="console-memory-work" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>整理历史消息</summary>
    {open && <HistoryControls />}
  </details>
}

export function HistoryOverview({ plan, enabled, pending, start, move }: {
  plan: HistoryPlan; enabled: boolean; pending: boolean; start: () => void; move: (page: number) => void
}) {
  const estimate = plan.estimated_cost
  return <section className="console-audit" aria-label="历史范围预览">
    <p role="status">{modes[plan.mode]} · 可整理 {plan.eligible} 条，排除 {plan.excluded} 条，共 {plan.windows} 个窗口。
      <small>输入约 {plan.input_chars} 字符 · 提取费用估算 {estimate == null ? '未知' : `¥${Number(estimate.toPrecision(4))}`}</small>
      {estimate != null && <small>按首个已配置的提取模型当前价格，每字符折算 1 个词元，每窗口调用一次并输出上限 {plan.output_limit} 个词元。未计模板、补充上下文和缓存折扣，实际用量未知。</small>}
      <small>{spending}</small>
    </p>
    {plan.bounds.length > 0 && <ScrollEdge><div className="console-audit-list" role="region" tabIndex={0} aria-label="已选历史范围">
      {plan.bounds.map((row, index) => <p key={index} className="console-audit-record">
        {row.conversation} · 序号 {row.start + 1}–{row.end} · {row.eligible} 条
      </p>)}
    </div></ScrollEdge>}
    {plan.total > historyPageSize && <Pager page={plan.offset / historyPageSize + 1} disabled={pending}
      jumpLabel="历史范围分页" totalPages={Math.ceil(plan.total / historyPageSize)} onPageChange={move} />}
    {!plan.eligible ? <p>没有符合条件的历史消息。</p> : enabled &&
      <Inline><Button disabled={pending} onClick={start}>核对并开始整理</Button></Inline>}
  </section>
}

function JobRow({ job, enabled, pending, change }: {
  job: HistoryJob; enabled: boolean; pending: boolean; change: (change: HistoryChange) => void
}) {
  return <Inline className="console-audit-record" justify="between">
    <div>
      <strong>{modes[job.mode]} · {states[job.state]}</strong>
      <small>已处理 {job.processed} 条 · 剩余 {job.outstanding} 条 · 排除 {job.excluded} 条 · {job.windows} 个窗口</small>
      <small>创建于 {profileTime(job.created_at)} · 更新于 {profileTime(job.updated_at)}</small>
    </div>
    {(job.state === 'running' || job.state === 'paused') && <Inline>
      {job.state === 'running' ? <Button disabled={pending} onClick={() => change({ job, action: 'pause' })}>暂停</Button>
        : enabled && <Button disabled={pending} onClick={() => change({ job, action: 'resume' })}>继续整理</Button>}
      <Button disabled={pending} onClick={() => change({ job, action: 'cancel' })}>取消任务</Button>
    </Inline>}
  </Inline>
}

function Confirmation({ change, pending, close, confirm }: {
  change: HistoryChange; pending: boolean; close: () => void; confirm: () => void
}) {
  const cancel = change.action === 'cancel'
  const label = cancel ? '取消任务' : change.action === 'start' ? '开始整理' : '继续整理'
  const detail = change.action === 'start'
    ? `${modes[change.plan.mode]} · 全部 ${change.plan.eligible} 条消息，包含每一页列出的范围。`
    : `${modes[change.job.mode]} · 创建于 ${profileTime(change.job.created_at)}，剩余 ${change.job.outstanding} 条。`
  return <ConfirmDialog open pending={pending} danger={cancel} title={label + '？'} confirmLabel={'确认' + label}
    cancelLabel="返回核对" onCancel={close} onConfirm={confirm} message={<>
      <p>{detail}</p>
      {change.action !== 'start' && <p>数量只含当前可见范围。操作作用于整个已确认任务。</p>}
      <p>{cancel ? '未写入的结果将失效。已经写入的事实会保留。' : spending}</p>
    </>} />
}

export function HistoryControls() {
  const [selection, setSelection] = useState<HistorySelection>({ mode: 'priority' })
  const [plan, setPlan] = useState<HistoryPlan>()
  const [confirmation, setConfirmation] = useState<HistoryChange>()
  const [notice, setNotice] = useState<{ error: boolean; text: string }>()
  const [pending, setPending] = useState(false)
  const request = useRef<AbortController>(null)
  const refresh = useRef<HTMLButtonElement>(null)
  const preview = useRef<HTMLButtonElement>(null)
  const result = useQuery({
    queryKey: [...queryKeys.memoryFlow, 'history'], queryFn: ({ signal }) => readHistory(signal), gcTime: 0,
  })
  const status = result.error ? undefined : result.data?.history
  const problem = selectionProblem(selection)
  useEffect(() => () => request.current?.abort(), [])

  function update(next: HistorySelection) {
    setSelection(next)
    setPlan(undefined)
    setNotice(undefined)
  }

  async function run(action?: HistoryChange, page?: number) {
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    const { signal } = controller
    const done = beginActiveRequest(action ? 'save' : 'read')
    signal.addEventListener('abort', done, { once: true })
    setPending(true)
    setNotice(undefined)
    if (!page) setPlan(undefined)
    let focus: 'refresh' | 'preview' | undefined
    try {
      if (action) {
        const job = await changeHistory(action, signal)
        if (!signal.aborted) setNotice({ error: false, text: '历史任务' + states[job.state] + '。' })
        focus = 'refresh'
      } else {
        const next = page && plan ? await pageHistory(plan, page, signal) : await previewHistory(selection, signal)
        if (!signal.aborted) setPlan(next)
      }
    } catch (error) {
      if (signal.aborted) return
      setPlan(undefined)
      const stale = error instanceof ApiError && [404, 409].includes(error.status)
      const text = error instanceof Error ? error.message : '请求失败。'
      setNotice({ error: true, text: text + (stale ? ' 请核对最新状态并重新预览。' : action ? ' 请先核对最新状态。' : '') })
      focus = stale || !action ? 'preview' : 'refresh'
    } finally {
      done()
      if (!signal.aborted) {
        setConfirmation(undefined)
        if (focus) await result.refetch()
        setPending(false)
        if (focus) requestAnimationFrame(() => (focus === 'preview' ? preview : refresh).current?.focus())
      }
      request.current = null
    }
  }

  return <section className="console-audit" aria-label="整理历史消息" aria-busy={pending}>
    <Inline>
      <Button ref={refresh} disabled={pending} onClick={() => { update(selection); void result.refetch() }}>刷新历史进度</Button>
      {result.isPending && <p role="status">正在读取历史任务。</p>}
      {result.error && <p role="alert">{result.error.message}</p>}
    </Inline>
    {status && <>
      {!status.can_start && <p role="status">{result.data?.status}，当前不能启动或继续历史任务。</p>}
      {status.jobs.length ? <>
        <small>数量只含当前可见范围。暂停、继续和取消均作用于整个已确认任务。重启后需手动继续。</small>
        <small>显示全部未完成任务和最近 20 个已结束任务。</small>
        <ScrollEdge><div className="console-audit-list" role="region" tabIndex={0} aria-label="历史任务">
          {status.jobs.map(job => <JobRow key={job.key} job={job} enabled={status.can_start} pending={pending}
            change={next => next.action === 'pause' ? void run(next) : setConfirmation(next)} />)}
        </div></ScrollEdge>
      </> : <p>没有可查看的历史任务。</p>}
      {status.can_preview && <>
        <Inline>
          <Field label="历史范围"><Select disabled={pending} value={selection.mode}
            onChange={event => update({ mode: event.currentTarget.value as HistorySelection['mode'] })}>
            {Object.entries(modes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </Select></Field>
          {selection.mode === 'selected' && <>
            <Field label="已知人物"><Input disabled={pending} value={selection.person ?? ''} maxLength={64}
              onChange={event => update({ ...selection, person: event.currentTarget.value })} /></Field>
            <Field label="会话"><Select disabled={pending} value={selection.conversation ?? ''}
              onChange={event => update({ ...selection, conversation: event.currentTarget.value })}>
              <option value="">不限会话</option>
              {status.conversations.map(item => <option key={item.key} value={item.key}>{item.label}</option>)}
            </Select></Field>
            <Field label="起始日期（含）"><Input type="date" disabled={pending} value={selection.from_date ?? ''}
              onChange={event => update({ ...selection, from_date: event.currentTarget.value })} /></Field>
            <Field label="截止日期（不含）"><Input type="date" disabled={pending} value={selection.before_date ?? ''}
              onChange={event => update({ ...selection, before_date: event.currentTarget.value })} /></Field>
          </>}
          <Button ref={preview} disabled={pending || !!problem} onClick={() => void run()}>预览范围</Button>
        </Inline>
        <small>{explanations[selection.mode]}预览仅读取本地记录，不会启动任务或调用模型。{problem}</small>
        {plan && <HistoryOverview plan={plan} enabled={status.can_start} pending={pending}
          move={page => void run(undefined, page)} start={() => setConfirmation({ action: 'start', plan })} />}
      </>}
      {confirmation && <Confirmation change={confirmation} pending={pending}
        close={() => setConfirmation(undefined)} confirm={() => void run(confirmation)} />}
    </>}
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
  </section>
}
