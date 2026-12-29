import { downloadBlob } from '../../../ui/download'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { usePageQuery } from '../../../lib/pagination'
import { learningSorts } from '../api'
import { useLearningSearchParams } from '../learning-search'
import {
  type Chat, type Expression, type Filters, type LegacyGroup, type LegacyMapping,
  deleteExpressions, editExpression, exportSelected, expressionKey, getChats,
  getStatistics, listExpressions, pageSizes,
} from './expression-api'

import { useExpressionRequest } from './expression-request'

const prefix = 'expression'
const filterName = { page: `${prefix}Page`, size: `${prefix}Size`, search: `${prefix}Search`, scope: `${prefix}Scope`, sort: `${prefix}Sort` } as const
export type ExpressionView = 'list' | 'quality' | 'clusters'
export type ExpressionDialog = { kind: 'create' | 'legacy' | 'package' | 'selected-import' }
  | { kind: 'edit'; id: number } | { kind: 'delete'; ids: number[] }

export function readFilters(params: URLSearchParams): Filters {
  const page = Number(params.get(filterName.page))
  const size = pageSizes.find(value => value === Number(params.get(filterName.size))) ?? 20
  const sort = Object.keys(learningSorts).find(value => value === params.get(filterName.sort)) as Filters['sort'] | undefined
  const scope = params.get(filterName.scope) ?? ''
  return {
    page: Number.isSafeInteger(page) && page > 0 ? page : 1, size, sort: sort ?? 'time',
    search: (params.get(filterName.search) ?? '').slice(0, 200),
    scope: /^chat:.+/.test(scope) ? scope : '',
  }
}

export function expressionPageCorrection(filters: Filters, total: number) {
  const lastPage = Math.max(1, Math.ceil(total / filters.size))
  return filters.page > lastPage ? lastPage : undefined
}

export function validateExpression(situation: string, style: string) {
  const body = { situation: situation.trim(), style: style.trim() }
  if (!body.situation || !body.style) throw new Error('请填写情境和表达方式。')
  return body
}

export function chatLabel(chat: Chat) {
  const badges = [chat.account_id, chat.is_legacy ? '历史来源' : undefined, chat.is_other_account ? '其他账号' : undefined]
  return [chat.chat_name || chat.chat_id, ...badges].filter(Boolean).join(' · ')
}

export function expressionDate(timestamp: number | null) {
  return timestamp ? new Date(timestamp * 1000).toLocaleString('zh-CN') : '未知'
}

const allMatched = 'matched:'
export const legacyMatchedOption = allMatched

export function legacyDefaults(groups: LegacyGroup[]): Record<string, string> {
  return Object.fromEntries(groups.map(group => [group.old_chat_id,
    group.matched_sessions.length > 1 ? allMatched : group.matched_session_id ?? group.matched_sessions[0]?.session_id ?? '',
  ]))
}

export function legacyMappings(groups: LegacyGroup[], targets: Record<string, string>): LegacyMapping[] {
  return groups.flatMap(group => {
    const target = targets[group.old_chat_id]
    if (!target) return []
    return [{ old_chat_id: group.old_chat_id, target_chat_id: target === allMatched ? null : target,
      target_chat_ids: target === allMatched ? group.matched_sessions.map(match => match.session_id) : [],
    }]
  })
}

export function parseSelectedPackage(text: string) {
  const data: unknown = JSON.parse(text)
  const rows = data && typeof data === 'object' && 'expressions' in data ? data.expressions : data
  if (!Array.isArray(rows) || !rows.length) throw new Error('JSON 中没有可导入的表达方式。')
  return rows as unknown[]
}

export function useExpressionRefresh() {
  const client = useQueryClient()
  return () => client.invalidateQueries({ queryKey: expressionKey })
}

export function useExpressionModel() {
  const [params, updateSearch] = useLearningSearchParams()
  const filters = readFilters(params)
  const activeView = params.get('expressionView')
  const view: ExpressionView = activeView === 'clusters' || activeView === 'quality' ? activeView : 'list'
  const [receipt, setReceipt] = useState('')
  const [dialog, setDialog] = useState<ExpressionDialog>()
  const [checked, setChecked] = useState<{ scope: string; ids: ReadonlySet<number> }>({ scope: '', ids: new Set() })
  const selected = checked.scope === filters.scope ? checked.ids : new Set<number>()
  const browsing = view === 'list'
  const refresh = useExpressionRefresh()

  const chats = useQuery({ queryKey: [...expressionKey, 'chats'], queryFn: ({ signal }) => getChats(signal), enabled: browsing })
  const stats = useQuery({ queryKey: [...expressionKey, 'stats'], queryFn: ({ signal }) => getStatistics(signal), enabled: browsing })
  const chatId = filters.scope.startsWith('chat:') ? filters.scope.slice('chat:'.length) : undefined
  const chat = chats.data?.find(item => item.chat_id === chatId)
  const { query: list, page: shownPage } = usePageQuery({
    queryKey: [...expressionKey, 'list', filters],
    queryFn: ({ signal }) => listExpressions(filters, signal),
    enabled: browsing,
  })
  const correctedPage = browsing && list.isSuccess && !list.isPlaceholderData && !list.isFetching
    ? expressionPageCorrection(filters, list.data.total) : undefined
  useEffect(() => {
    if (correctedPage !== undefined) {
      updateSearch(search => search.set(filterName.page, String(correctedPage)), true)
    }
  }, [correctedPage, updateSearch])
  const clear = () => setChecked({ scope: filters.scope, ids: new Set() })
  const move = (change: Partial<Filters>) => {
    if (change.scope !== undefined) clear()
    updateSearch(search => {
      search.delete('expressionBrowse')
      if (!filters.scope) search.delete(filterName.scope)
      for (const [key, value] of Object.entries({ page: 1, ...change })) {
        const name = filterName[key as keyof Filters]
        if (value === '') search.delete(name)
        else search.set(name, String(value))
      }
    })
  }
  const toggle = (ids: number[], add: boolean) => setChecked(current => {
    const next = new Set(current.scope === filters.scope ? current.ids : [])
    for (const id of ids) {
      if (add) next.add(id)
      else next.delete(id)
    }
    return { scope: filters.scope, ids: next }
  })
  const deletion = useMutation({ mutationFn: deleteExpressions, onSuccess: () => {
    setDialog(undefined)
    clear()
    setReceipt('已移入回收站。')
    return refresh()
  } })
  const enable = useMutation({ mutationFn: (entry: Expression) => editExpression(entry.id, { is_enabled: !entry.is_enabled }), onSuccess: (_, item) => {
    setReceipt(item.is_enabled ? '已停用表达。' : '已启用表达。')
    return refresh()
  } })
  const requestExport = useExpressionRequest()
  const exportRows = useMutation({ mutationFn: () => requestExport(signal => exportSelected([...selected], chatId, signal)),
    onSuccess: blob => downloadBlob('expressions-selected.json', blob),
  })
  function showDialog(next: ExpressionDialog | undefined) {
    if (next) setReceipt('')
    deletion.reset()
    setDialog(next)
  }
  function openView(next: string) {
    updateSearch(search => search.set('expressionView', next))
  }
  function openTextLearning() {
    updateSearch(search => {
      search.set('tab', 'overview')
      search.set('learningKind', 'expression')
    })
  }

  return { filters, move, view, openView, openTextLearning, dialog, showDialog, chats, stats,
    list, shownPage, chat, chatId, selected, toggle, clear, deletion, enable, exportRows, receipt, setReceipt }
}
