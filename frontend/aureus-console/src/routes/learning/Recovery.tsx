import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData, jsonPost } from '../../lib/api'
import { learningResourceKeys } from '../../lib/query'
import { Button, Dialog, Inline, NoticeSurface, Pager, Stack } from '../../ui'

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
    <Button size="sm" aria-haspopup="dialog" onClick={() => setOpen(true)}>回收站</Button>
    {open && <RecoveryDialog kind={kind} close={() => setOpen(false)} />}
  </>
}

function RecoveryDialog({ kind, close }: { kind: Kind; close: () => void }) {
  const [page, setPage] = useState(1)
  const client = useQueryClient()
  const queryKey = learningResourceKeys[kind]
  const list = useQuery({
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
  const error = restore.error ?? list.error
  return <Dialog open title={`${names[kind]}回收站`} dismissible={!restore.isPending} onOpenChange={close}
    actions={<Button onClick={close} disabled={restore.isPending}>关闭</Button>}>
    <Stack>
      <p>{kind === 'emoji' ? '恢复保留审批、封禁和原登记。名额已满时，请先取消其他表情的登记，再重试。' : '恢复后保留原来的启用或停用状态。'}</p>
      {error && <NoticeSurface tone="danger">{error.message}</NoticeSurface>}
      {list.isPending && <p role="status">正在读取回收站…</p>}
      {restore.isSuccess && <p role="status">已恢复。</p>}
      {list.data?.total === 0 && <p>回收站为空。</p>}
      {list.data?.data.map(item => <Inline key={item.entry_key} justify="between">
        <span>#{item.id} · {item.style ?? item.content ?? item.description} {item.situation ?? item.meaning ?? item.emotion}
          {' · '}{kind === 'emoji' ? (item.is_banned ? '已封禁' : item.is_registered ? '原已登记' : '未登记') : item.is_enabled ? '原已启用' : '原已停用'}</span>
        <Button aria-label={`恢复${names[kind]} #${item.id}`} disabled={restore.isPending} onClick={() => restore.mutate(item.entry_key)}>恢复</Button>
      </Inline>)}
      {list.data && list.data.total > size && <Pager page={page} totalPages={Math.ceil(list.data.total / size)}
        label={`共 ${list.data.total} 项`} disabled={restore.isPending} onPageChange={setPage} />}
    </Stack>
  </Dialog>
}
