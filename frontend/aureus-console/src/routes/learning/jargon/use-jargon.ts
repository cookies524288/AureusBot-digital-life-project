import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { learningResourceKeys } from '../../../lib/query'
import { disableSessionLanguage, learningError, saveLearningFile } from '../api'
import { useLearningSearchParams } from '../learning-search'
import { exportJargons, importJargons, jargonBatchLimit, jargonFilters, jargonKey, listJargons, markJargons,
  patchJargon, readJargon, readJargonChats, readJargonEvidence, readJargonStats, removeJargons, saveJargon,
  type Jargon, type JargonDraft } from './jargon-data'

type DialogState = { kind: 'create' | 'import' | 'export' }
  | { kind: 'detail'; id: number }
  | { kind: 'delete'; ids: number[]; title: string }
  | { kind: 'disable-session'; scope: string; name: string }
type Action = { kind: 'save'; draft: JargonDraft; id?: number }
  | { kind: 'delete'; ids: number[] }
  | { kind: 'disable-session'; scope: string }
  | { kind: 'mark'; ids: number[]; value: boolean }
  | { kind: 'enable'; item: Jargon }
  | { kind: 'export'; ids?: number[]; includeChatInfo: boolean }
  | { kind: 'import'; records: object[]; sources: string[]; conflict: 'skip' | 'overwrite'; global: boolean }

async function runAction(action: Action) {
  switch (action.kind) {
    case 'save':
      await saveJargon(action.draft, action.id)
      return '已保存黑话。'
    case 'delete': {
      const result = await removeJargons(action.ids)
      return `已移除 ${result.deleted_count} 条黑话。`
    }
    case 'disable-session': {
      const result = await disableSessionLanguage(action.scope)
      return result.message
    }
    case 'mark': {
      const result = await markJargons(action.ids, action.value)
      return `已更新 ${result.changed} 条黑话的定性。`
    }
    case 'enable':
      await patchJargon(action.item.id, { is_enabled: !action.item.is_enabled })
      return action.item.is_enabled ? '已停用黑话。' : '已恢复黑话。'
    case 'export':
      saveLearningFile('aureus-jargon.json', await exportJargons(action.ids, action.includeChatInfo))
      return '已导出黑话。'
    case 'import': {
      const result = await importJargons(action.records, action.sources, action.conflict, action.global)
      if (!result.success) throw new Error(result.message)
      return `已导入 ${result.imported_count} 条，跳过 ${result.skipped_count} 条，失败 ${result.failed_count} 条。`
    }
  }
}

export function useJargon() {
  const [params, update] = useLearningSearchParams()
  const client = useQueryClient()
  const filters = jargonFilters(params)
  const [draftSearch, setDraftSearch] = useState(filters.search)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [dialog, setDialog] = useState<DialogState>()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const chats = useQuery({ queryKey: [...jargonKey, 'chats'], queryFn: ({ signal }) => readJargonChats(signal) })
  const stats = useQuery({ queryKey: [...jargonKey, 'stats'], queryFn: ({ signal }) => readJargonStats(signal) })
  const list = useQuery({ queryKey: [...jargonKey, 'list', filters], queryFn: ({ signal }) => listJargons(filters, signal) })
  const totalPages = Math.max(1, Math.ceil((list.data?.total ?? 0) / filters.pageSize))
  const detailId = dialog?.kind === 'detail' ? dialog.id : undefined
  const detail = useQuery({ queryKey: [...jargonKey, 'detail', detailId],
    queryFn: ({ signal }) => readJargon(detailId!, signal), enabled: detailId !== undefined })
  const detailItem = detail.data?.data
  const evidence = useQuery({ queryKey: [...jargonKey, 'evidence', detailItem?.entry_key, detailItem?.content],
    queryFn: ({ signal }) => readJargonEvidence(detailItem!, signal), enabled: Boolean(detailItem?.entry_key) })

  function setFilter(key: string, value: string, resetPage = true) {
    update(search => {
      if (value) search.set(key, value)
      else search.delete(key)
      if (resetPage) search.delete('jargonPage')
    })
  }

  useEffect(() => { setDraftSearch(filters.search) }, [filters.search])
  useEffect(() => {
    if (list.data && filters.page > totalPages) update(search => search.set('jargonPage', String(totalPages)), true)
  }, [filters.page, list.data, totalPages, update])

  const mutation = useMutation({ mutationFn: runAction,
    onSuccess(next, action) {
      setMessage(next)
      if (action.kind !== 'export') void client.invalidateQueries({ queryKey: jargonKey })
      if (action.kind === 'disable-session') void client.invalidateQueries({ queryKey: learningResourceKeys.expression })
      if (action.kind === 'delete' || action.kind === 'mark' || action.kind === 'disable-session') setSelected(new Set())
      if (action.kind === 'save' || action.kind === 'delete' || action.kind === 'disable-session' || action.kind === 'export' || action.kind === 'import') setDialog(undefined)
    },
    onError(cause) { setError(learningError(cause)) },
  })

  return {
    filters, draftSearch, setDraftSearch, setFilter, chats, stats, list, totalPages, selected, dialog, detail, evidence, message, error,
    busy: mutation.isPending,
    toggleSelection(ids: number[], value: boolean) {
      setSelected(previous => {
        const next = new Set(previous)
        for (const id of ids) {
          if (value) {
            if (next.size < jargonBatchLimit) next.add(id)
          } else next.delete(id)
        }
        return next
      })
    },
    clearSelection() { setSelected(new Set()) },
    showDialog(value?: DialogState) { setError(''); setDialog(value) },
    act(action: Action) {
      if (mutation.isPending) return
      setMessage(''); setError(''); mutation.mutate(action)
    },
    learnText() {
      update(search => {
        search.set('tab', 'overview')
        search.set('learningKind', 'jargon')
      })
    },
  }
}

export type JargonBrowser = ReturnType<typeof useJargon>
