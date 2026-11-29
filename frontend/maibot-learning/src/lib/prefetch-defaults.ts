/**
 * 启动预热（D206）：把学习工作台三个页签的默认首页和表情统计放进 React Query 缓存。
 *
 * 只做 prefetchQuery，不发写请求。queryKey 必须与各页面的 useDataList / useQuery 完全一致，
 * 否则页面挂载后会重新请求；tests/web/test_startup_warmup.py 与浏览器用例校验这一点。
 */
import type { QueryClient } from '@tanstack/react-query'

import { getEmojiList, getEmojiStats } from '@/lib/emoji-api'
import { getExpressionList } from '@/lib/expression-api'
import { getJargonList } from '@/lib/jargon-api'
import { workbenchGlobalScope } from '@/lib/workbench-scope'

// 各页默认每页条数：表达和黑话为 20；表情页的 24 在桌面和手机列数下都对齐为整行。
const LIST_PAGE_SIZE = 20
const EMOJI_PAGE_SIZE = 24

const EXPRESSION_FILTERS = {
  browseMode: workbenchGlobalScope ? 'all' : 'chat',
  selectedChatId: '',
  selectedGroupIndex: null,
  sortBy: 'time',
}

const JARGON_FILTERS = {
  summary: 'total',
  chatId: 'all',
  browseMode: 'all',
  groupIndex: null,
  sortBy: 'time',
}

const EMOJI_FILTERS = {
  status: 'adopted',
  review: 'all',
  format: 'all',
  sortBy: 'recent',
  sortOrder: 'desc',
}

/** prefetchQuery 不抛错；查询落成错误状态时把原始错误抛给启动遮罩（D206）。 */
async function requirePrefetched(
  queryClient: QueryClient,
  queryKey: readonly unknown[]
): Promise<void> {
  const state = queryClient.getQueryState(queryKey)
  if (state?.status === 'error') throw state.error
}

/** 预热三个默认列表和表情统计；任一失败以原始错误 reject。 */
export async function prefetchLearningDefaults(queryClient: QueryClient): Promise<void> {
  const expressionKey = [
    'expression',
    'list',
    { page: 1, pageSize: LIST_PAGE_SIZE, search: '', filters: EXPRESSION_FILTERS },
  ]
  const jargonKey = [
    'jargon',
    'list',
    { page: 1, pageSize: LIST_PAGE_SIZE, search: '', filters: JARGON_FILTERS },
  ]
  const emojiKey = [
    'emoji',
    'list',
    { page: 1, pageSize: EMOJI_PAGE_SIZE, search: '', filters: EMOJI_FILTERS },
  ]
  const emojiStatsKey = ['emoji', 'stats']

  await Promise.all([
    queryClient.prefetchQuery({
      queryKey: expressionKey,
      staleTime: 60_000,
      queryFn: async ({ signal }) => {
        const result = await getExpressionList(
          { page: 1, page_size: LIST_PAGE_SIZE, include_legacy: true, sort_by: 'time' },
          signal
        )
        return { items: result.data, total: result.total }
      },
    }),
    queryClient.prefetchQuery({
      queryKey: jargonKey,
      staleTime: 60_000,
      queryFn: async ({ signal }) => {
        const result = await getJargonList(
          { page: 1, page_size: LIST_PAGE_SIZE, sort_by: 'time' },
          signal
        )
        return { items: result.data, total: result.total }
      },
    }),
    queryClient.prefetchQuery({
      queryKey: emojiKey,
      staleTime: 60_000,
      queryFn: async ({ signal }) => {
        const result = await getEmojiList(
          {
            page: 1,
            page_size: EMOJI_PAGE_SIZE,
            status: 'adopted',
            sort_by: 'recent',
            sort_order: 'desc',
          },
          signal
        )
        return { items: result.data, total: result.total }
      },
    }),
    queryClient.prefetchQuery({ queryKey: emojiStatsKey, queryFn: getEmojiStats }),
  ])

  await Promise.all(
    [expressionKey, jargonKey, emojiKey, emojiStatsKey].map((key) =>
      requirePrefetched(queryClient, key)
    )
  )
}