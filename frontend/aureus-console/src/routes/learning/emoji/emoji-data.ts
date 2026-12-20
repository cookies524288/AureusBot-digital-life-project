import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from 'react'
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'

import { pushToast } from '../../../notices/toast'
import { coverageKeys, learningResourceKeys } from '../../../lib/query'
import { useLearningSearchParams } from '../learning-search'
import { batchDelete, deleteEmoji, editEmoji, emojiCoverage, emojiDetail, emojiImage, emojiStats, listEmojis,
  reviews, reviewEmoji, setEmojiStatus, sorts, statuses, uploadEmoji, uploadEmojis,
  type Emoji, type Filters, type SingleUploadReceipt, type Status, type Verdict } from './emoji-api'

export const emojiKey = learningResourceKeys.emoji
const listKey = [...emojiKey, 'list'] as const
const statsKey = [...emojiKey, 'stats'] as const
const refreshInterval = 30_000
const approvalStatsDelay = 1500
export const pageSizes = [24, 48, 72, 96]
export type EmojiView = 'auto' | 'list' | 'grid'
export const gridSizes = { small: '小', medium: '中', large: '大' }
export type GridSize = keyof typeof gridSizes

function filterValue<Options extends Record<string, string>, Default extends string>(
  value: string | null, options: Options, fallback: Default,
): Extract<keyof Options, string> | Default {
  return value && Object.hasOwn(options, value) ? value as Extract<keyof Options, string> : fallback
}

export function readEmojiFilters(params: URLSearchParams): Filters {
  const page = Number(params.get('emojiPage'))
  const size = Number(params.get('emojiSize'))
  return {
    page: Number.isSafeInteger(page) && page > 0 ? page : 1,
    size: pageSizes.includes(size) ? size : pageSizes[0],
    search: params.get('emojiSearch') ?? '',
    status: params.get('emojiStatus') === 'all' ? 'all' : filterValue(params.get('emojiStatus'), statuses, 'adopted'),
    review: filterValue(params.get('emojiReview'), reviews, 'all'),
    format: params.get('emojiFormat') ?? 'all',
    sort: filterValue(params.get('emojiSort'), sorts, 'recent'),
    order: params.get('emojiOrder') === 'asc' ? 'asc' : 'desc',
  }
}

const filterKeys = {
  page: 'emojiPage', size: 'emojiSize', search: 'emojiSearch', status: 'emojiStatus', review: 'emojiReview',
  format: 'emojiFormat', sort: 'emojiSort', order: 'emojiOrder',
} satisfies Record<keyof Filters, string>

// CSS owns the card dimensions. Measure the remaining space after the toolbar and pager.
export function emojiPageLayout(columns: number, height: number, rowHeight: number, gap: number) {
  const rows = Math.max(1, Math.floor((height + gap) / (rowHeight + gap)))
  return { rows, capacity: Math.min(100, columns * rows) }
}

export function useEmojiCatalog() {
  const [params, updateSearch] = useLearningSearchParams()
  const filters = readEmojiFilters(params)
  const viewParam = params.get('emojiView')
  const view: EmojiView = viewParam === 'list' || viewParam === 'grid' ? viewParam : 'auto'
  const gridSize = filterValue(params.get('emojiGridSize'), gridSizes, 'medium')
  const automatic = !pageSizes.includes(Number(params.get('emojiSize')))
  const page = filters.page
  const grid = useRef<HTMLDivElement>(null)
  const [layout, setLayout] = useState<ReturnType<typeof emojiPageLayout>>()
  useLayoutEffect(() => {
    const element = grid.current
    if (!automatic || !element) {
      setLayout(undefined)
      return
    }
    let previousCapacity = 0
    const observer = new ResizeObserver(([entry]) => {
      if (!entry.contentRect.width) return
      const style = getComputedStyle(element)
      const columns = style.gridTemplateColumns.split(' ').length
      const next = emojiPageLayout(columns, entry.contentRect.height, parseFloat(style.gridAutoRows), parseFloat(style.rowGap))
      // Keep the first visible result on screen when a resize changes the number of rows.
      if (previousCapacity && previousCapacity !== next.capacity && page > 1) {
        const target = Math.floor((page - 1) * previousCapacity / next.capacity) + 1
        updateSearch(params => params.set('emojiPage', String(target)), true)
      }
      previousCapacity = next.capacity
      setLayout(current => current?.capacity === next.capacity && current.rows === next.rows ? current : next)
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [automatic, view, gridSize, page, updateSearch])
  if (automatic && layout) filters.size = layout.capacity
  const setFilter = <Key extends keyof Filters>(key: Key, value: Filters[Key]) => updateSearch(next => {
    if (key !== 'page') next.delete('emojiPage')
    if (value === '' || (key === 'size' && value === 0)) next.delete(filterKeys[key])
    else next.set(filterKeys[key], String(value))
  }, key === 'search')
  const [search, setSearch] = useState(filters.search)
  const [savedSearch, setSavedSearch] = useState(filters.search)
  if (savedSearch !== filters.search) {
    setSavedSearch(filters.search)
    setSearch(filters.search)
  }
  useEffect(() => {
    if (search === filters.search) return
    const timer = window.setTimeout(() => setFilter('search', search), 300)
    return () => window.clearTimeout(timer)
  }, [search, filters.search, setFilter])
  const list = useQuery({
    queryKey: [...listKey, filters], enabled: !automatic || !!layout,
    queryFn: ({ signal }) => listEmojis(filters, signal), refetchInterval: refreshInterval,
  })
  const stats = useQuery({ queryKey: statsKey, queryFn: ({ signal }) => emojiStats(signal), refetchInterval: refreshInterval })
  const [coverageRequested, setCoverageRequested] = useState(false)
  const coverage = useQuery({
    queryKey: coverageKeys.emoji, queryFn: ({ signal }) => emojiCoverage(signal), enabled: coverageRequested, staleTime: 0, gcTime: 0,
  })
  const rows = list.data?.data ?? []
  const pages = Math.max(1, Math.ceil((list.data?.total ?? 0) / filters.size))
  useEffect(() => {
    if (list.isSuccess && !list.isFetching && filters.page > pages) setFilter('page', pages)
  }, [filters.page, list.isSuccess, list.isFetching, pages, setFilter])
  const [selected, setSelected] = useState<Map<number, string>>(() => new Map())
  function select(rows: Emoji[], checked: boolean) {
    setSelected(previous => {
      const next = new Map(previous)
      for (const row of rows) {
        if (checked) next.set(row.id, row.entry_key)
        else next.delete(row.id)
      }
      return next
    })
  }
  return {
    grid, automatic, layout, filters, setFilter, search, setSearch, list, stats, rows, pages, selected, select, view, gridSize,
    setView: (next: EmojiView) => updateSearch(params => { params.set('emojiView', next); params.delete('emojiPage') }, true),
    setGridSize: (next: GridSize) => updateSearch(params => { params.set('emojiGridSize', next); params.delete('emojiPage') }, true),
    removeSelection: (ids: number[]) => setSelected(previous => new Map([...previous].filter(([id]) => !ids.includes(id)))),
    clearSelection: () => setSelected(new Map()),
    refresh: () => { void list.refetch(); void stats.refetch() }, coverage, coverageRequested,
    loadCoverage: () => { if (coverageRequested) void coverage.refetch(); else setCoverageRequested(true) },
  }
}

export type EmojiCatalog = ReturnType<typeof useEmojiCatalog>
export const refreshEmojis = (client: QueryClient) => client.invalidateQueries({ queryKey: emojiKey })

export function useEmojiReview(emoji: Emoji, refreshStats: () => void, notify = false) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (verdict: Verdict) => reviewEmoji(emoji.id, verdict),
    onSuccess: result => {
      if (notify && result.message) pushToast(`#${emoji.id} · ${result.message}`, 'ok')
      const next = result.data
      client.setQueryData([...emojiKey, 'detail', emoji.id], result)
      client.setQueriesData<Awaited<ReturnType<typeof listEmojis>>>({ queryKey: listKey }, page => page && {
        ...page, data: page.data.map(row => row.id === next.id ? next : row),
      })
      void client.invalidateQueries({ queryKey: listKey })
      refreshStats()
    },
    onError: error => { if (notify) pushToast(`#${emoji.id} · ${error.message}`, 'error') },
  })
}

export function useApprovalStatsRefresh() {
  const client = useQueryClient()
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => {
    if (timer.current === undefined) return
    window.clearTimeout(timer.current)
    void client.invalidateQueries({ queryKey: statsKey })
  }, [client])
  return () => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      timer.current = undefined
      void client.invalidateQueries({ queryKey: statsKey })
    }, approvalStatsDelay)
  }
}

export function useEmojiDetail(id: number) {
  return useQuery({ queryKey: [...emojiKey, 'detail', id], queryFn: ({ signal }) => emojiDetail(id, signal) })
}

export type CatalogAction =
  | { kind: 'delete'; id: number }
  | { kind: 'batchDelete'; ids: number[] }
  | { kind: 'register' | 'ban' | 'restore'; ids: number[] }

export const actionLabels = { delete: '删除', batchDelete: '批量删除', register: '登记', ban: '封禁', restore: '恢复' }
export const selectionLimit = 100

export function useCatalogMaintenance(catalog: EmojiCatalog, onDelete: () => void) {
  const client = useQueryClient()
  const [confirmation, setConfirmation] = useState<CatalogAction>()
  const action = useMutation({ mutationFn: maintainCatalog, onSuccess: (result, request) => {
    setConfirmation(undefined)
    catalog.removeSelection(result.succeeded)
    if (result.succeeded.length) void refreshEmojis(client)
    if (request.kind === 'delete') onDelete()
  }, onError: () => setConfirmation(undefined) })
  return {
    action, confirmation,
    maintain: (next: CatalogAction) => { action.reset(); setConfirmation(next) },
    cancel: () => setConfirmation(undefined),
  }
}

export async function maintainCatalog(action: CatalogAction) {
  if (action.kind === 'delete') return { message: (await deleteEmoji(action.id)).message, succeeded: [action.id], failed: [] }
  if (action.kind === 'batchDelete') return { message: (await batchDelete(action.ids)).message, succeeded: action.ids, failed: [] }
  const results = await Promise.allSettled(action.ids.map(id => setEmojiStatus(id, action.kind)))
  const succeeded = results.flatMap((result, index) => result.status === 'fulfilled' ? [action.ids[index]] : [])
  const failed = results.flatMap((result, index) => result.status === 'rejected' ? [{ id: action.ids[index], message: String(result.reason instanceof Error ? result.reason.message : result.reason) }] : [])
  return { message: `${actionLabels[action.kind]}完成 ${succeeded.length} 项`, succeeded, failed }
}

export function normalizeTags(tags: string) {
  return tags.split(/[，,]/).map(tag => tag.trim()).filter(Boolean).join(',')
}

export function makeEmojiPatch(emoji: Emoji, description: string, tags: string, status: Status) {
  return {
    ...(description !== emoji.description && { description }),
    emotion: status !== emoji.status && status === 'unknown' ? '' : normalizeTags(tags),
    ...(status !== emoji.status && {
      ...(status !== 'discarded' && { is_registered: status === 'adopted' }),
      is_banned: status === 'discarded',
    }),
  }
}

export function useEmojiEditor(emoji: Emoji, onSuccess: () => void) {
  const client = useQueryClient()
  const [description, setDescription] = useState(emoji.description)
  const [tags, setTags] = useState(emoji.emotion ?? '')
  const [status, setStatus] = useState(emoji.status)
  const save = useMutation({
    mutationFn: () => editEmoji(emoji.id, makeEmojiPatch(emoji, description, tags, status)),
    onSuccess: result => {
      client.setQueryData([...emojiKey, 'detail', emoji.id], result)
      void refreshEmojis(client)
      onSuccess()
    },
  })
  return { description, setDescription, tags, setTags, status, setStatus, save }
}

const imageFormats = /\.(gif|jpe?g|png|webp)$/iu
const uploadLimit = 20
const imageBytes = 6 * 1024 * 1024
export const imageAccept = '.gif,.jpg,.jpeg,.png,.webp'

export function uploadProblem(files: File[]) {
  if (!files.length) return '请选择要上传的表情图片。'
  if (files.length > uploadLimit) return `一次最多上传 ${uploadLimit} 张图片。`
  for (const file of files) {
    if (!imageFormats.test(file.name)) return `${file.name} 的图片格式不受支持。`
    if (!file.size || file.size > imageBytes) return `${file.name} 必须是非空图片，且不超过 6 MiB。`
  }
  return null
}

export type UploadRow = { file: File; tags: string }
export type UploadResult = { uploaded: number; count: number; details: { name: string; message: string; failed?: boolean }[] }

function uploadMessage(receipt: Pick<SingleUploadReceipt, 'created' | 'registered'>) {
  return `${receipt.created ? '已上传' : '图片已存在'} · ${receipt.registered ? '已登记' : '未登记'}`
}

export async function submitUploads(rows: UploadRow[], mode: 'individual' | 'shared', sharedTags: string, register: boolean): Promise<UploadResult> {
  const problem = uploadProblem(rows.map(row => row.file))
  if (problem) throw new Error(problem)
  if (mode === 'shared') {
    const reply = await uploadEmojis(rows.map(row => row.file), normalizeTags(sharedTags), register)
    return { uploaded: reply.uploaded, count: reply.total, details: reply.details.map(detail => detail.success
      ? { name: detail.filename, message: uploadMessage({ created: !detail.existed, registered: detail.registered }) }
      : { name: detail.filename, message: detail.error, failed: true }) }
  }
  if (rows.some(row => !normalizeTags(row.tags))) throw new Error('请为每张图片填写情绪标签。')
  const results = await Promise.allSettled(rows.map(({ file, tags }) => uploadEmoji(file, normalizeTags(tags))))
  return {
    uploaded: results.filter(result => result.status === 'fulfilled').length,
    count: rows.length,
    details: results.map((result, index) => result.status === 'fulfilled'
      ? { name: rows[index].file.name, message: uploadMessage(result.value) }
      : { name: rows[index].file.name, message: result.reason instanceof Error ? result.reason.message : String(result.reason), failed: true }),
  }
}

/** 服务端用空 202 表示缩略图正在生成，沿用 D211 的有限次数重取。 */
class ThumbnailPending extends Error {}

export function useImageObjectUrl(blob: Blob | undefined) {
  const [preview, setPreview] = useState<{ blob: Blob; url: string }>()
  useEffect(() => {
    if (!blob) return
    const url = URL.createObjectURL(blob)
    setPreview({ blob, url })
    return () => URL.revokeObjectURL(url)
  }, [blob])
  return preview && preview.blob === blob ? preview.url : undefined
}

export function useEmojiImage(emoji: Emoji, original: boolean) {
  const container = useRef<HTMLElement>(null)
  const [visible, setVisible] = useState(original || typeof IntersectionObserver === 'undefined')
  useEffect(() => {
    if (visible || !container.current) return
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) setVisible(true)
    }, { rootMargin: '100px' })
    observer.observe(container.current)
    return () => observer.disconnect()
  }, [visible])
  const image = useQuery({
    queryKey: ['learning-emoji-image', original, emoji.id], enabled: visible && !!emoji.emoji_hash,
    queryFn: async ({ signal }) => {
      const blob = await emojiImage(emoji.id, original, signal)
      if (!original && !blob.size) throw new ThumbnailPending('缩略图仍在生成。')
      return blob
    },
    retry: (count, error) => error instanceof ThumbnailPending && count < 5,
    retryDelay: 1500, staleTime: 300_000,
  })
  const objectUrl = useImageObjectUrl(image.data)
  return { container, objectUrl, error: image.error, refetch: image.refetch }
}

const longPressDelay = 450
const longPressTolerance = 10

export function useEmojiLongPress(onSelect: () => void, onOpen: () => void) {
  const press = useRef<{ timer: number; x: number; y: number; selected: boolean } | undefined>(undefined)
  function clearTimer() {
    if (press.current) window.clearTimeout(press.current.timer)
  }
  useEffect(() => clearTimer, [])
  return {
    onPointerDown: (event: PointerEvent<HTMLButtonElement>) => {
      clearTimer()
      if (event.pointerType === 'mouse') return
      const state = { timer: 0, x: event.clientX, y: event.clientY, selected: false }
      state.timer = window.setTimeout(() => { state.selected = true; onSelect() }, longPressDelay)
      press.current = state
    },
    onPointerMove: (event: PointerEvent<HTMLButtonElement>) => {
      const state = press.current
      if (state && (Math.abs(state.x - event.clientX) > longPressTolerance || Math.abs(state.y - event.clientY) > longPressTolerance)) clearTimer()
    },
    onPointerCancel: clearTimer,
    onPointerUp: clearTimer,
    onClick: () => {
      const selected = press.current?.selected
      clearTimer()
      press.current = undefined
      if (!selected) onOpen()
    },
    onContextMenu: (event: React.MouseEvent<HTMLButtonElement>) => {
      if (press.current) event.preventDefault()
    },
  }
}
