import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useEffect, useRef, useState } from 'react'

import { Button, Inline } from '../../ui'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { beginActiveRequest, useInitialReadWait } from '../../lib/wait'
import { ConfirmDialog } from '../../ui/ConfirmDialog'
import { EmptyState } from '../../ui/EmptyState'
import { auditPageSize, readCorrections, readRemovals, rollBackCorrection } from './audit-data'
import { AuditPager } from './audit-pager'
import { CurationReports } from './curation-reports'
import { MemoryPageHeader } from './memory-page'
import { TEXT_MEMORY_PATH } from './paths'
import { profileTime } from './profile-data'

function CorrectionOperations() {
  const client = useQueryClient()
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState<string>()
  const [notice, setNotice] = useState<{ message: string; error: boolean }>()
  const [pending, setPending] = useState(false)
  const request = useRef<AbortController>(null)
  const result = useQuery({
    queryKey: [...queryKeys.memoryOperations, 'corrections', page],
    queryFn: ({ signal }) => readCorrections(page, signal),
  })
  const data = result.error ? undefined : result.data
  useEffect(() => () => request.current?.abort(), [])

  async function confirm() {
    if (!selected || request.current) return
    const controller = new AbortController()
    request.current = controller
    const done = beginActiveRequest('save')
    controller.signal.addEventListener('abort', done, { once: true })
    setPending(true)
    setNotice(undefined)
    try {
      await rollBackCorrection(selected, controller.signal)
      if (!controller.signal.aborted) {
        setNotice({ message: '已回滚纠错，旧事实已恢复。', error: false })
        void client.invalidateQueries({ queryKey: queryKeys.textMemory })
        void client.invalidateQueries({ queryKey: queryKeys.memoryFlow })
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        setNotice({ message: error instanceof Error ? error.message : '未确认纠错已回滚。', error: true })
      }
    } finally {
      done()
      request.current = null
      if (!controller.signal.aborted) {
        setPending(false)
        setSelected(undefined)
        void result.refetch()
      }
    }
  }

  return <section className="console-audit" aria-labelledby="corrections-title">
    <h2 id="corrections-title">自动纠错记录</h2>
    <p>回滚会恢复更正前的事实，并保留本次更正的审计记录。</p>
    {result.isPending && <p role="status">正在读取纠错记录…</p>}
    {result.error && <div role="alert">{result.error.message} <Button type="button" onClick={() => { void result.refetch() }}>重新读取</Button></div>}
    {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
    {data?.enabled && <>
      {data.items.length ? <div className="console-audit-list" aria-label="自动纠错操作" role="region" aria-busy={result.isFetching}>
        {data.items.map(item => <Inline className="console-audit-record" justify="between" key={item.operation_id}>
          <code>{item.operation_id}</code>
          <time dateTime={item.created_at}>{profileTime(item.created_at)}</time>
          {item.can_rollback ? <Button type="button" disabled={pending} onClick={() => { setNotice(undefined); setSelected(item.operation_id) }}>回滚</Button>
            : <span>{item.status === 'rolled_back' ? '已回滚' : '有后续更正或状态已变更'}</span>}
        </Inline>)}
      </div> : <p>没有可见的纠错记录。</p>}
      <AuditPager label="纠错记录分页" page={page} total={data.total} move={setPage} />
    </>}
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.message}</p>}
    <ConfirmDialog open={selected !== undefined && data !== undefined} title="回滚这项纠错？"
      message={<p className="console-audit-operation-message">操作 ID <code>{selected}</code></p>}
      confirmLabel="确认回滚" pending={pending} onConfirm={confirm} onCancel={() => setSelected(undefined)} />
  </section>
}

export default function MemoryOperationsView() {
  const client = useQueryClient()
  const [page, setPage] = useState(0)
  const key = [...queryKeys.memoryOperations, page] as const
  const result = useQuery({ queryKey: key, queryFn: ({ signal }) => readRemovals(page, signal) })
  const denied = result.error instanceof ApiError && [401, 403].includes(result.error.status)
  const data = denied ? undefined : result.data
  useInitialReadWait(result.isFetching, data !== undefined)
  useEffect(() => {
    if (!denied) return
    const active = client.getQueryCache().find({ queryKey: key, exact: true })
    client.removeQueries({ queryKey: queryKeys.memoryOperations, predicate: query => query !== active })
  }, [client, denied, result.error])
  useEffect(() => {
    if (data && page > 0 && page * auditPageSize >= data.total) setPage(Math.max(0, Math.ceil(data.total / auditPageSize) - 1))
  }, [data, page])

  return <section className="console-memory-home console-memory-subpage" aria-label="记忆移除">
    <MemoryPageHeader current="operations" subtitle="记忆移除" />
    <section className="console-audit" aria-labelledby="removal-title">
      <h2 id="removal-title">移除记录</h2>
      <p>在文字查询中选中本页记录后移除，或查看已移除记录并恢复。不永久删除原件。</p>
      <div className="console-audit-actions"><Link className="ui-btn" to={TEXT_MEMORY_PATH}>选择文字记忆</Link></div>
      <p>仅显示启用后成功移除或恢复的、在当前可见范围内的本地文字记忆。不含迁入记录或旧历史。</p>
      {result.isPending && <p role="status">正在读取移除记录…</p>}
      {result.error && <div role="alert">{result.error.message} <Button type="button" onClick={() => { void result.refetch() }}>重新读取</Button></div>}
      {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
      {data?.enabled && <>
        {!data.items.length ? <EmptyState
          title="没有可见的移除或恢复记录"
          description="在文字查询中选中记录并移除后，操作会记录在这里。"
        /> : <div className="console-audit-list" role="region" aria-label="记忆移除记录" aria-busy={result.isFetching} tabIndex={0}>
          {data.items.map((item, index) => <Inline className="console-audit-record" justify="between" key={`${item.occurred_at}:${index}`}>
            <span>{item.kind === 'remove' ? '移除' : '恢复'} {item.changed} 条</span>
            <time dateTime={item.occurred_at}>{profileTime(item.occurred_at)}</time>
          </Inline>)}
        </div>}
        <AuditPager label="移除记录分页" page={page} total={data.total} move={setPage} />
      </>}
    </section>
    <CorrectionOperations />
    <CurationReports />
  </section>
}
