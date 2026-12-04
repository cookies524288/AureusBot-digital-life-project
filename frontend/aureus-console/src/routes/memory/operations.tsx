import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useEffect, useState } from 'react'

import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { useInitialReadWait } from '../../lib/wait'
import { EmptyState } from '../../ui/EmptyState'
import { auditPageSize, readRemovals } from './audit-data'
import { AuditPager } from './audit-pager'
import { MemoryPageHeader } from './memory-page'
import { TEXT_MEMORY_PATH } from './paths'
import { profileTime } from './profile-data'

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
      <div className="console-audit-actions"><Link to={TEXT_MEMORY_PATH}>选择文字记忆</Link></div>
      <p>仅显示启用后成功移除或恢复的、在当前可见范围内的本地文字记忆。不含迁入记录或旧历史。</p>
      {result.isPending && <p role="status">正在读取移除记录…</p>}
      {result.error && <div role="alert">{result.error.message} <button type="button" onClick={() => { void result.refetch() }}>重新读取</button></div>}
      {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
      {data?.enabled && <>
        {!data.items.length ? <EmptyState
          title="没有可见的移除或恢复记录"
          description="在文字查询中选中记录并移除后，操作会记录在这里。"
        /> : <div className="console-audit-list" role="region" aria-label="记忆移除记录" aria-busy={result.isFetching} tabIndex={0}>
          {data.items.map((item, index) => <div className="console-audit-record" key={`${item.occurred_at}:${index}`}>
            <span>{item.kind === 'remove' ? '移除' : '恢复'} {item.changed} 条</span>
            <time dateTime={item.occurred_at}>{profileTime(item.occurred_at)}</time>
          </div>)}
        </div>}
        <AuditPager label="移除记录分页" page={page} total={data.total} move={setPage} />
      </>}
    </section>
  </section>
}
