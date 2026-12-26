import { useQuery } from '@tanstack/react-query'

import { memoCapacityKey } from '../../lib/query'
import { typedGet, type EndpointResponse } from '../../lib/typed-api'
import { Button, NoticeSurface } from '../../ui'
import { formatRecordTime } from '../timeline-data'
import { configError } from './config-data'

export type MemoCapacity = EndpointResponse<'POST /api/config/memos/preview'>

export function CapacityReview({ preview }: { preview: MemoCapacity }) {
  const { active_limit, saved_limit, target_limit, count, candidates } = preview
  return <section aria-label="备忘录清理清单">
    <strong>备忘录上限 · {active_limit} → {target_limit} 条</strong>
    {saved_limit !== active_limit && <p>文件已保存 {saved_limit} 条，当前生效 {active_limit} 条。</p>}
    <p>现有 {count} 条，保留 {count - candidates.length} 条，永久删除 {candidates.length} 条。</p>
    {!!candidates.length && <>
      <NoticeSurface tone="warn">以下备忘录将在确认后删除，调回上限也无法恢复。</NoticeSurface>
      <ol>{candidates.map(memo => <li key={memo.id}>
        #{memo.id} · 更新于 <time dateTime={memo.updated_at}>{formatRecordTime(memo.updated_at)}</time>
        <p className="config-memo-content">{memo.content}</p>
      </li>)}</ol>
    </>}
  </section>
}

export function useMemoCapacityStatus(enabled: boolean) {
  return useQuery({
    enabled,
    queryKey: memoCapacityKey,
    staleTime: 0,
    queryFn: async ({ signal }) => {
      const { over_capacity, max_items, enabled } = await typedGet('/api/memos', { signal })
      return { over_capacity, max_items, enabled }
    },
  })
}

export function MemoCleanup({ capacity, disabled, saved, preview }: {
  capacity: ReturnType<typeof useMemoCapacityStatus>; disabled: boolean; saved: number; preview: () => void
}) {
  if (capacity.error) return <p role="alert">
    读取备忘录上限失败。{configError(capacity.error)}
    <Button size="sm" disabled={capacity.isFetching} onClick={() => void capacity.refetch()}>重新读取</Button>
  </p>
  if (!capacity.data?.over_capacity) return null
  if (saved !== capacity.data.max_items) return <p>当前已超额。请先核对已保存和运行中的上限，再清理。</p>
  return <Button size="sm" disabled={disabled} onClick={preview}>预览超额备忘录</Button>
}
