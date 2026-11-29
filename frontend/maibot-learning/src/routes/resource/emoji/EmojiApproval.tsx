import { useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { reviewEmoji } from '@/lib/emoji-api'
import { ApiError } from '@/lib/http'
import type { Emoji, EmojiVerdict } from '@/types/emoji'

const labels = { unreviewed: '未审', approved: '已通过', rejected: '已拒绝' }

interface EmojiPage {
  items: Emoji[]
  total: number
}

/** 当前可见的表情页；审批只改这些页里的这一张，避免动到预取的相邻页。 */
function activePages(client: QueryClient) {
  return client.getQueryCache().findAll({ queryKey: ['emoji', 'list'], type: 'active' })
}

function replaceEmoji(client: QueryClient, id: number, update: (emoji: Emoji) => Emoji) {
  for (const query of activePages(client)) {
    client.setQueryData<EmojiPage>(query.queryKey, (current) =>
      current
        ? { ...current, items: current.items.map((row) => (row.id === id ? update(row) : row)) }
        : current
    )
  }
}

/** 网络层失败没有状态码；服务端原因按原样显示。 */
function failureReason(error: Error): string {
  if (error instanceof ApiError && error.status === undefined) return '连不上服务'
  return error.message
}

export function EmojiApproval({ emoji, onApproved }: { emoji: Emoji; onApproved: () => void }) {
  const client = useQueryClient()
  const mutation = useMutation({
    mutationFn: (verdict: EmojiVerdict) => reviewEmoji(emoji.id, verdict),
    onMutate: async (verdict) => {
      const pages = activePages(client)
      await Promise.all(
        pages.map((query) => client.cancelQueries({ queryKey: query.queryKey, exact: true }))
      )
      // 只记这一张的旧值：同一页其它卡可能在这期间审批成功，不能整页覆盖回去。
      const previous = pages.map(
        (query) =>
          [
            query.queryKey,
            (query.state.data as EmojiPage | undefined)?.items.find((row) => row.id === emoji.id),
          ] as const
      )
      replaceEmoji(client, emoji.id, (row) => ({ ...row, review: verdict }))
      return { previous }
    },
    onSuccess: (response) => {
      replaceEmoji(client, response.data.id, () => response.data)
      onApproved()
    },
    onError: (_error, _verdict, context) => {
      for (const [queryKey, previousRow] of context?.previous ?? []) {
        if (!previousRow) continue
        client.setQueryData<EmojiPage>(queryKey, (current) =>
          current
            ? {
                ...current,
                items: current.items.map((row) =>
                  row.id === previousRow.id ? previousRow : row
                ),
              }
            : current
        )
      }
    },
  })
  const status = labels[emoji.review ?? 'unreviewed']
  return (
    <>
      {mutation.isError && (
        <div
          role="alert"
          className="bg-destructive text-destructive-foreground absolute inset-x-1 top-1 z-20 space-y-1 p-1.5 text-[11px] leading-tight"
        >
          <p className="break-all">审批失败：{failureReason(mutation.error)}</p>
          <Button
            size="xs"
            variant="secondary"
            className="h-5 px-1.5 text-[10px]"
            onClick={() => mutation.reset()}
          >
            关闭
          </Button>
        </div>
      )}
      <Popover>
        <PopoverTrigger asChild>
          <Button type="button" size="xs" variant="outline" className="absolute right-1 bottom-1 z-10"
            aria-label={`表情审批 · ${status} · ${emoji.description || emoji.emoji_hash}`}>
            {status}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="end" className="w-44 space-y-2 p-2">
          <p className="text-xs">审批独立于登记与禁用</p>
          <div className="flex gap-2">
            <Button size="xs" disabled={mutation.isPending} onClick={() => mutation.mutate('approved')}>通过</Button>
            <Button size="xs" variant="outline" disabled={mutation.isPending} onClick={() => mutation.mutate('rejected')}>拒绝</Button>
          </div>
          {mutation.data?.message && <p role="status" className="text-xs">{mutation.data.message}</p>}
        </PopoverContent>
      </Popover>
    </>
  )
}
