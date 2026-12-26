import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { typedGet, typedPost, type EndpointResponse } from '../../lib/typed-api'
import { beginActiveRequest } from '../../lib/wait'
import { Button, ConfirmDialog, Field, Inline, ScrollEdge, Select } from '../../ui'
import { auditPageSize } from './audit-data'
import { AuditPager } from './audit-pager'
import { profileTime } from './profile-data'

const path = '/api/resources/memory/work'
type WorkRow = EndpointResponse<'GET /api/resources/memory/work'>['rows'][number]
type Filter = WorkRow['state'] | ''
const states = { pending: '待处理', paused: '已暂停', committed: '已完成', invalidated: '已失效' }
const stages = { pending: '待提取', extracted: '已提取', validated: '已核验', deduplicated: '已去重', committed: '已写入' }
const reasons: Record<string, string> = {
  format: '输出格式有误', evidence: '证据未通过核验', unexpected_tools: '模型误用了工具',
  OrganCallError: '总结模型调用失败', PermissionError: '缺少调用权限', PermissionDeniedError: '缺少调用权限',
  BudgetExceededError: '等待可用预算', EnergyDepletedError: '等待精力恢复', RunawayBlockedError: '调用频率受限',
  LedgerUnavailableError: '用量账本不可用', CallRejectedError: '模型调用被拒绝', ValueError: '请求无效',
  dispatched: '已发出请求，等待核对结果', cancelled: '上次处理被中断', reviewed: '已确认再尝试一次',
  error: '存储或校验失败', source_changed: '来源已变更', commit_rejected: '写入前复核未通过',
  no_summarizer: '语义去重需要启用总结器官', TimeoutError: '模型调用超时',
  conflict: '更正内容存在争议', disabled: '整理已关闭',
}

export function readWork(page: number, state: Filter, signal: AbortSignal) {
  return typedGet(path, { query: {
    offset: page * auditPageSize, limit: auditPageSize, state: state || undefined, include_stages: true,
  }, signal })
}

export async function resumeWork(row: WorkRow, signal: AbortSignal) {
  const receipt = await typedPost('/api/resources/memory/work/{key}/resume',
    { revision: row.revision, reviewed: true }, { path: { key: row.key }, signal })
  if (receipt.key !== row.key || receipt.state !== 'pending' || !(receipt.revision > row.revision)) {
    throw new Error('未收到有效的整理回执，请重新读取进度。')
  }
}

function scope(row: WorkRow) {
  const lane = row.purpose === 'person' ? '回复后提取' : row.lane === 'new' ? '新增消息' : '历史消息'
  return `${row.scope} · ${lane} · 序号 ${row.start + 1}–${row.end}`
}

export function MemoryWork() {
  const [open, setOpen] = useState(false)
  return <details className="console-memory-work" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>会话整理进度</summary>
    {open && <WorkList />}
  </details>
}

export function WorkList() {
  const [page, setPage] = useState(0)
  const [state, setState] = useState<Filter>('')
  const [selected, setSelected] = useState<WorkRow>()
  const [pending, setPending] = useState(false)
  const [notice, setNotice] = useState<{ error: boolean; text: string }>()
  const request = useRef<AbortController>(null)
  const refresh = useRef<HTMLButtonElement>(null)
  const result = useQuery({
    queryKey: [...queryKeys.memoryFlow, 'work', state, page],
    queryFn: ({ signal }) => readWork(page, state, signal),
    gcTime: 0,
  })
  const data = result.error ? undefined : result.data
  const current = data?.rows.find(row => row.can_resume && row.key === selected?.key && row.revision === selected.revision)
  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    if (data && page && page * auditPageSize >= data.total) setPage(Math.max(0, Math.ceil(data.total / auditPageSize) - 1))
  }, [data, page])
  useEffect(() => {
    if (selected && !current && !pending) {
      setSelected(undefined)
      setNotice({ error: true, text: '任务已变化，请重新核对。' })
    }
  }, [selected, current, pending])

  async function confirm() {
    if (!current || request.current) return
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    const done = beginActiveRequest('save')
    controller.signal.addEventListener('abort', done, { once: true })
    try {
      await resumeWork(current, controller.signal)
      if (!controller.signal.aborted) setNotice({ error: false, text: '已允许再尝试一次，空闲时会重新核验来源。' })
    } catch (error) {
      if (!controller.signal.aborted) setNotice({ error: true, text: error instanceof ApiError && error.status === 409
        ? error.message : '无法确认是否已继续整理。请先核对最新状态。' })
    } finally {
      done()
      if (!controller.signal.aborted) {
        setSelected(undefined)
        await result.refetch()
        setPending(false)
        refresh.current?.focus()
      }
      request.current = null
    }
  }

  return <section className="console-audit" aria-label="会话整理进度">
    <Inline>
      <Field label="任务状态"><Select value={state} disabled={pending} onChange={event => {
        setState(event.currentTarget.value as Filter); setPage(0); setNotice(undefined)
      }}>
        <option value="">全部状态</option>
        {Object.entries(states).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </Select></Field>
      <Button type="button" ref={refresh} onClick={() => void result.refetch()}>刷新进度</Button>
    </Inline>
    {result.isPending && <p role="status">正在读取已登记任务，数量暂未确定。</p>}
    {result.error && <p role="alert">{result.error.message}</p>}
    {data && <>
      <p role="status">会话整理 · {data.status}<br />
        {data.person_status && <>回复后提取 · {data.person_status}<br /></>}
        已登记任务中待处理 {data.pending_count} 项，暂停 {data.paused_count} 个任务。累计完成 {data.completed_count} 个窗口，写入 {data.accepted_count} 项事实。
        <small>最早可处理时间 {profileTime(data.oldest_eligible_at)} · 上次完成 {profileTime(data.last_success_at)}</small>
      </p>
      {data.stages && <p>
        可整理原件 {data.stages.eligible ?? '未知'} 条 · 已预留 {data.stages.reserved} 个窗口
        <small>累计接纳 {data.stages.accepted} 项事实 · 已停用 {data.stages.disabled ?? '未知'} 项 · 当前可召回 {data.stages.recallable ?? '未知'} 项</small>
        <small>本次未通过 {data.stages.rejected} 个窗口 · 暂停或部分写入 {data.stages.held} 个窗口（可重叠）</small>
      </p>}
      {data.rows.length ? <ScrollEdge><div className="console-audit-list" role="region" tabIndex={0} aria-label="整理任务" aria-busy={result.isFetching}>
        {data.rows.map(row => <Inline key={row.key} className="console-audit-record" justify="between">
          <div>
            <strong>{scope(row)}</strong>
            <small>{states[row.state]} · {stages[row.stage]} · 已尝试 {row.attempts} 次 · 待处理 {row.pending_count} 项 · 已写入 {row.accepted_count} 项</small>
            {row.reason && <small>{reasons[row.reason] ?? '待核对'}{row.field && `（${row.field}）`}</small>}
            <small>更新于 {profileTime(row.updated_at)}{row.next_check && ` · 下次检查 ${profileTime(row.next_check)}`}</small>
          </div>
          {row.can_resume && <Button type="button" disabled={pending} onClick={() => { setSelected(row); setNotice(undefined) }}>核对并继续</Button>}
        </Inline>)}
      </div></ScrollEdge> : <p>没有符合条件的整理任务。</p>}
      <AuditPager label="整理任务分页" page={page} total={data.total} move={setPage} />
    </>}
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    <ConfirmDialog open={!!current} title="允许再尝试一次？" confirmLabel="确认继续" pending={pending}
      message={current && <><p>{scope(current)}</p>
        <p>已尝试 {current.attempts} 次，原有次数会保留。再次整理可能调用模型并产生费用。</p></>}
      onCancel={() => setSelected(undefined)} onConfirm={confirm} />
  </section>
}
