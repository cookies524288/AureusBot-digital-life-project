import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'

import { usePageQuery } from '../../lib/pagination'
import { CollectionFeedback } from '../../ui/Collection'
import { accessRevoked } from './api'
import { apiData, jsonPost } from '../../lib/api'
import { learningResourceKeys } from '../../lib/query'
import { LoadingDots, Badge, IconButton, Dialog, Inline, Pager, Stack, Text } from '../../ui'

type Kind = keyof typeof learningResourceKeys
type Removed = {
  id: number; entry_key: string; style?: string; situation?: string; content?: string; meaning?: string; is_enabled?: boolean
  description?: string; emotion?: string; is_registered?: boolean; is_banned?: boolean
}

const names = { expression: '表达方式', jargon: '黑话', emoji: '表情包' }
const size = 20

export function removedRecords(kind: Kind, page: number, signal: AbortSignal) {
  return apiData<{ data: Removed[]; total: number }>(
    `/api/webui/${kind}/list?removed=true&page=${page}&page_size=${size}`, { signal })
}

export function restoreRecord(kind: Kind, key: string) {
  return apiData(`/api/resources/${kind === 'emoji' ? 'emoji' : 'learning'}/batch`, {
    ...jsonPost({ entry_keys: [key], removed: false, ...(kind !== 'emoji' && { kind }) }), method: 'PATCH',
  })
}

export function Recovery({ kind }: { kind: Kind }) {
  const [open, setOpen] = useState(false)
  return <>
    <IconButton icon="archive" label="回收站" size="sm" aria-haspopup="dialog" onClick={() => setOpen(true)} />
    {open && <RecoveryDialog kind={kind} close={() => setOpen(false)} />}
  </>
}

function RecoveryDialog({ kind, close }: { kind: Kind; close: () => void }) {
  const [page, setPage] = useState(1)
  const client = useQueryClient()
  const queryKey = learningResourceKeys[kind]
  const { query: list, page: shownPage } = usePageQuery({
    queryKey: [...queryKey, 'removed', page],
    queryFn: ({ signal }) => removedRecords(kind, page, signal),
  })
  const restore = useMutation({
    mutationFn: (key: string) => restoreRecord(kind, key),
    onSuccess: async () => {
      if (page > 1 && list.data?.data.length === 1) setPage(page - 1)
      await client.invalidateQueries({ queryKey })
    },
  })
  const records = accessRevoked(list.error) || accessRevoked(restore.error) ? undefined : list.data
  return <Dialog open title={`${names[kind]}回收站`} dismissible={!restore.isPending} onOpenChange={close}
    actions={<Inline gap="sm">
      <CollectionFeedback change={{
        operation: '恢复记录',
        phase: restore.error ? 'error' : restore.isSuccess ? 'success' : restore.isPending ? 'pending' : 'idle',
        message: restore.error?.message ?? (restore.isSuccess ? '已恢复。' : undefined),
      }} read={{
        operation: '回收站', phase: list.error ? 'error' : list.isPending || list.isPlaceholderData ? 'pending' : 'idle',
        message: list.error?.message ?? (list.isPlaceholderData ? <LoadingDots inline label="正在读取回收站…" /> : undefined),
        action: list.error ? { label: '重试', onClick: () => void list.refetch(), pending: list.isFetching } : undefined,
      }} />
      <IconButton icon="close" label="关闭" onClick={close} disabled={restore.isPending} />
    </Inline>}>
    <Stack>
      <Text>{kind === 'emoji' ? '恢复保留审批、封禁和原登记。名额已满时，请先取消其他表情的登记，再重试。' : '恢复后保留原来的启用或停用状态。'}</Text>
      {list.isPending && <LoadingDots label="正在读取回收站…" />}
      {records?.total === 0 && <Text>回收站为空。</Text>}
      {records?.data.map(item => <Inline key={item.entry_key} justify="between">
        <Stack gap="xs"><Badge>#{item.id}</Badge><Text>{item.style ?? item.content ?? item.description}</Text><Text>{item.situation ?? item.meaning ?? item.emotion}
          </Text><Badge>{kind === 'emoji' ? (item.is_banned ? '已封禁' : item.is_registered ? '原已登记' : '未登记') : item.is_enabled ? '原已启用' : '原已停用'}</Badge></Stack>
        <IconButton icon="undo" label={`恢复${names[kind]} #${item.id}`} disabled={restore.isPending || list.isError || list.isPlaceholderData} onClick={() => restore.mutate(item.entry_key)} />
      </Inline>)}
      {records && records.total > size && <Pager page={shownPage} totalPages={Math.ceil(records.total / size)}
        label={`共 ${records.total} 项`} disabled={restore.isPending || list.isPlaceholderData} onPageChange={setPage} />}
    </Stack>
  </Dialog>
}
