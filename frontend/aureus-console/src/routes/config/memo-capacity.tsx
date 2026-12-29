import { useQuery } from '@tanstack/react-query'

import { memoCapacityKey } from '../../lib/query'
import { typedGet, type EndpointResponse } from '../../lib/typed-api'
import { Badge, IconButton, CardHeading, Facts, Inline, ListRow, NoticeSurface, RecordList, Stack, Text, Timestamp } from '../../ui'
import { formatRecordTime } from '../timeline-data'
import { configError } from './config-data'

export type MemoCapacity = EndpointResponse<'POST /api/config/memos/preview'>

export function CapacityReview({ preview }: { preview: MemoCapacity }) {
  const { active_limit, saved_limit, target_limit, count, candidates } = preview
  return <Stack role="region" aria-label="备忘录清理清单">
    <CardHeading title={`备忘录上限 ${active_limit} → ${target_limit} 条`} />
    {saved_limit !== active_limit && <Text>文件已保存 {saved_limit} 条，当前生效 {active_limit} 条。</Text>}
    <Facts items={[
      { label: '现有', value: count + ' 条' },
      { label: '保留', value: (count - candidates.length) + ' 条' },
      { label: '永久删除', value: candidates.length + ' 条' },
    ]} />
    {!!candidates.length && <>
      <NoticeSurface tone="warn">以下备忘录将在确认后删除，调回上限也无法恢复。</NoticeSurface>
      <RecordList label="将删除的备忘录">{candidates.map(memo => <ListRow key={memo.id}>
        <Inline><Badge>#{memo.id}</Badge><Timestamp value={memo.updated_at} label={formatRecordTime(memo.updated_at)} /></Inline>
        <Text preserve>{memo.content}</Text>
      </ListRow>)}</RecordList>
    </>}
  </Stack>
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
  if (capacity.error) return <Text role="alert">
    读取备忘录上限失败。{configError(capacity.error)}
    <IconButton icon="refresh" label="重新读取" size="sm" disabled={capacity.isFetching} onClick={() => void capacity.refetch()} />
  </Text>
  if (!capacity.data?.over_capacity) return null
  if (saved !== capacity.data.max_items) return <Text>当前已超额。请先核对已保存和运行中的上限，再清理。</Text>
  return <IconButton icon="eye" label="预览超额备忘录" size="sm" disabled={disabled} onClick={preview} />
}
