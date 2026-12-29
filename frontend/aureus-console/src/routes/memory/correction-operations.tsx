import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { LoadingDots, IconButton, Inline, ScrollEdge } from '../../ui'
import { queryKeys } from '../../lib/query'
import { beginActiveRequest } from '../../lib/wait'
import { ConfirmDialog } from '../../ui/ConfirmDialog'
import { readCorrections, rollBackCorrection } from './audit-data'
import { AuditPager } from './audit-pager'
import { profileTime } from './profile-data'

export function CorrectionOperations() {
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
    {result.isPending && <LoadingDots label="正在读取纠错记录…" />}
    {result.error && <div role="alert">{result.error.message} <IconButton icon="refresh" label="重新读取" type="button" onClick={() => { void result.refetch() }} /></div>}
    {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
    {data?.enabled && <>
      {data.items.length ? <ScrollEdge><div className="console-audit-list" aria-label="自动纠错操作" role="region" aria-busy={result.isFetching}>
        {data.items.map(item => <Inline className="console-audit-record" justify="between" key={item.operation_id}>
          <code>{item.operation_id}</code>
          <time dateTime={item.created_at}>{profileTime(item.created_at)}</time>
          {item.can_rollback ? <IconButton icon="undo" label="回滚" type="button" disabled={pending} onClick={() => { setNotice(undefined); setSelected(item.operation_id) }} />
            : <span>{item.status === 'rolled_back' ? '已回滚' : '有后续更正或状态已变更'}</span>}
        </Inline>)}
      </div></ScrollEdge> : <p>没有可见的纠错记录。</p>}
      <AuditPager label="纠错记录分页" page={page} total={data.total} move={setPage} />
    </>}
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.message}</p>}
    <ConfirmDialog open={selected !== undefined && data !== undefined} title="回滚这项纠错？"
      message={<p className="console-audit-operation-message">操作 ID <code>{selected}</code></p>}
      confirmLabel="确认回滚" pending={pending} onConfirm={confirm} onCancel={() => setSelected(undefined)} />
  </section>
}
