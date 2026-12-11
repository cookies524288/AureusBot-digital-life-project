import { apiData } from '../../lib/api'
import { conversationScope } from '../inbox/inbox-data'
import { queryKeys } from '../../lib/query'

export const pictureQueryKey = queryKeys.pictures
export const pictureSizes = { small: 88, medium: 126, large: 176 } as const
export type PictureSize = keyof typeof pictureSizes
export type PictureAvailability = '' | 'archived' | 'reference'

export interface PictureEntry {
  id: number
  kind?: 'archive' | 'inbox'
  text?: string | null
  conversation?: string | null
  timestamp?: string | null
  source?: { instance?: string; table?: string; kind?: string } | null
  status?: string | null
  attachment?: string | null
  message_id?: number
  position?: number | null
  platform?: string
  account_id?: string
  conversation_kind?: string
  recipient_id?: string
  temporary_group_id?: string | null
  digest?: string | null
  score?: number
}

export interface PictureSelection {
  search: string
  availability: PictureAvailability
  page: number
  limit: number
  similarTo: number | null
}

export interface PicturePage {
  enabled: boolean
  items: PictureEntry[]
  total?: number
  next_offset?: number | null
}

export function browsePictures(selection: PictureSelection, signal: AbortSignal) {
  const { search, availability, page, limit, similarTo } = selection
  const params = similarTo === null
    ? new URLSearchParams({ q: search.trim(), availability, offset: String(page * limit), limit: String(limit) })
    : new URLSearchParams({ similar_to: String(similarTo), limit: String(limit) })
  return apiData<PicturePage>(`/api/resources/${similarTo === null ? 'pictures' : 'images'}?${params}`, { signal })
}

export function pictureCapacity(width: number, height: number, tile: number, gap: number) {
  const columns = Math.max(1, Math.floor((width + gap) / (tile + gap)))
  const rows = Math.max(1, Math.floor((height + gap) / (tile + gap)))
  return Math.min(100, columns * rows)
}

export function pictureTitle(item: PictureEntry) {
  return item.text || item.conversation || '未填写描述'
}

export function pictureMedia(item: PictureEntry) {
  if (item.platform && item.account_id && item.conversation_kind && item.recipient_id && item.message_id && item.position != null) {
    const scope = conversationScope({ platform: item.platform, account_id: item.account_id, kind: item.conversation_kind,
      recipient_id: item.recipient_id, temporary_group_id: item.temporary_group_id ?? null })
    return `/api/inbox/messages/${item.message_id}/images/${item.position}?${scope}`
  }
  return item.digest ? `/api/resources/media/${encodeURIComponent(item.digest)}` : undefined
}

export function pictureSource(item: PictureEntry) {
  const source = item.source
  if (!source) return undefined
  const instances: Record<string, string> = { aureus: 'Aureus', 'a-memorix-bundle': '记忆包' }
  const kinds: Record<string, string> = { image_assets: '图片资产', images: '图片' }
  const kind = source.table ?? source.kind
  return [source.instance && (instances[source.instance] ?? source.instance), kind && (kinds[kind] ?? kind)]
    .filter(Boolean).join(' · ')
}

export function pictureStatus(status: string) {
  const names: Record<string, string> = { active: '有效', inactive: '已停用', conflicted: '有冲突',
    superseded: '已替代', retracted: '已撤回', deleted: '已删除', missing: '缺失' }
  return names[status] ?? status
}
