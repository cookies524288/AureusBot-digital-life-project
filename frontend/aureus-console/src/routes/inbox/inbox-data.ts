import { queryOptions } from '@tanstack/react-query'
import type { QueryClient } from '@tanstack/react-query'

import { apiData, ApiError } from '../../lib/api'
import type { components } from '../../lib/generated/api-types'
import type { LiveEvent } from '../../lib/ws'

export type Conversation = components['schemas']['InboxConversationResponse']
export type ConversationKey = Conversation['key']
export const mediaOrigins: Record<components['schemas']['InboxSentMediaResponse']['origin'], string> = {
  catalog: '表情资料库', direct: '视觉模型识别', exact: '相同原图的说明',
  legacy: '历史说明（来源未核实）', labels: '仅有标签', none: '暂无说明',
}

export interface Archive {
  archive: 'timeline' | 'imported'
  name: string
}

export type ConversationEntry = Conversation | Archive
export type InboxView = 'desktop' | 'qq' | 'archive'

export interface ConversationCatalog {
  enabled: boolean
  conversations: Conversation[]
  archives?: Archive[]
}

const inboxRoot = ['inbox'] as const
export const catalogKey = [...inboxRoot, 'catalog'] as const
const pageSize = 50

export const catalogOptions = queryOptions({
  queryKey: catalogKey,
  queryFn: ({ signal }) => apiData<ConversationCatalog>('/api/inbox/conversations', { signal }),
})

export function conversationId(entry: ConversationEntry): string {
  if ('archive' in entry) return `archive:${entry.archive}`
  return scopeId(entry.key)!
}

export function conversationGroups(catalog: ConversationCatalog, view: Exclude<InboxView, 'desktop'>) {
  const groups: { title: string; entries: ConversationEntry[] }[] = view === 'archive'
    ? [{ title: '原件', entries: catalog.archives ?? [] }]
    : [{ title: '群聊', entries: catalog.conversations.filter(entry => entry.key.platform === view && entry.key.kind === 'group') },
      { title: '私聊', entries: catalog.conversations.filter(entry => entry.key.platform === view && entry.key.kind !== 'group') }]
  return groups.filter(group => group.entries.length > 0)
}

export function selectedConversation(catalog: ConversationCatalog, view: Exclude<InboxView, 'desktop'>, selected: string | null) {
  const entries = conversationGroups(catalog, view).flatMap(group => group.entries)
  return selected === null ? entries[0] : entries.find(entry => conversationId(entry) === selected)
}

export function conversationScope(key: ConversationKey): URLSearchParams {
  const { platform, account_id, kind, recipient_id, temporary_group_id } = key
  const scope = new URLSearchParams({ platform, account_id, kind, recipient_id })
  if (temporary_group_id !== null) scope.set('temporary_group_id', temporary_group_id)
  return scope
}

export type MessageSource = 'inbox' | 'timeline' | 'imported'
export type CursorSource = Exclude<MessageSource, 'imported'>

export interface MessageComponent {
  kind: string
  position?: number
  text?: string
  attachment_index?: number | null
  attachment_indices?: number[]
  target_name?: string | null
  target_account_id?: string | null
  target_message_id?: string | null
  all_members?: boolean
  action?: string
  suffix?: string
}

export interface ThreadMessage {
  id: number
  source: MessageSource
  platform: string | null
  conversation?: ConversationKey
  sender_id: string | null
  sender_name: string | null
  sender_group_title?: string | null
  sender_group_level?: string | null
  direction?: 'incoming' | 'outgoing'
  event_type?: 'message' | 'poke_notice'
  platform_message_id: string | null
  visibility: string | null
  quoted_message_id?: string | null
  mentioned?: boolean
  timestamp: string
  received_at?: string | null
  source_reference?: string
  content: string
  attachments: { kind: string; is_emoji?: boolean }[]
  components: MessageComponent[]
  sent_media?: components['schemas']['InboxSentMediaResponse'][]
}

export interface ThreadPage {
  messages: ThreadMessage[]
  next_before_id: number | null
  next_before_source?: CursorSource
}

export type PageRequest = { page: number } | { beforeId: number; beforeSource?: CursorSource }

export function threadMessageKey(message: Pick<ThreadMessage, 'source' | 'id'>): string {
  return `${message.source}:${message.id}`
}

export function threadPagePath(entry: ConversationEntry, request?: PageRequest): string {
  const archive = 'archive' in entry
  const path = archive ? '/api/inbox/uncategorized' : '/api/inbox/messages'
  const params = archive ? new URLSearchParams({ source: entry.archive }) : conversationScope(entry.key)
  params.set('limit', String(pageSize))
  if (request && 'page' in request) params.set('page', String(request.page))
  else if (request) {
    params.set('before_id', String(request.beforeId))
    if (!archive && request.beforeSource === 'timeline') params.set('before_source', 'timeline')
  }
  return `${path}?${params}`
}

export const initialThreadKeys = [...inboxRoot, 'initial-thread'] as const
export const inboxPageSize = pageSize

export interface InitialThread {
  messages: ThreadMessage[]
  older: { beforeId: number; beforeSource?: CursorSource } | null
  secondPageError: Error | null
}

export function threadCursor(page: ThreadPage): InitialThread['older'] {
  return page.next_before_id === null ? null : { beforeId: page.next_before_id, beforeSource: page.next_before_source }
}

export function mergeOlder(current: InitialThread, page: ThreadPage): InitialThread {
  const existing = new Set(current.messages.map(threadMessageKey))
  return { ...current, older: threadCursor(page), messages: [
    ...page.messages.slice().reverse().filter(message => {
      const key = threadMessageKey(message)
      if (existing.has(key)) return false
      existing.add(key)
      return true
    }), ...current.messages,
  ] }
}

export function mergeLatest(current: InitialThread, page: ThreadPage): InitialThread | null {
  if (!page.messages.length && page.next_before_id === null) {
    return { messages: [], older: null, secondPageError: null }
  }
  const newest = current.messages.at(-1)
  const last = page.messages.at(-1)
  if (newest && last && page.messages.length >= pageSize &&
      (newest.source === last.source ? last.id > newest.id :
        !page.messages.some(message => threadMessageKey(message) === threadMessageKey(newest)))) return null
  const positions = new Map(current.messages.map(message => [threadMessageKey(message), message]))
  for (const message of page.messages.slice().reverse()) positions.set(threadMessageKey(message), message)
  return { ...current, messages: [...positions.values()], older: current.messages.length ? current.older : threadCursor(page) }
}

export function scopeId(value: unknown): string | null {
  if (!value || typeof value !== 'object') return null
  const other = value as Partial<ConversationKey>
  const fields = [other.platform, other.account_id, other.kind, other.recipient_id]
  if (!fields.every(field => typeof field === 'string' && field.length > 0) ||
      (other.temporary_group_id != null && typeof other.temporary_group_id !== 'string')) return null
  return JSON.stringify([...fields, other.temporary_group_id ?? null])
}

export function entryMatches(entry: ConversationEntry, value: unknown): boolean {
  return !('archive' in entry) && conversationId(entry) === scopeId(value)
}

export function removeConversationQueries(client: QueryClient, identity: string, includeThread: boolean) {
  client.removeQueries({ queryKey: inboxRoot, predicate: query => query.queryKey[2] === identity &&
    (includeThread || query.queryKey[1] !== 'initial-thread') })
}

export function threadChanges(entry: ConversationEntry, event: LiveEvent): boolean {
  if (event.topic === 'resync') return true
  if (event.topic === 'resources') return mediaChanges(entry, event)
  const data = event.data as { conversation?: unknown; event_type?: string } | undefined
  if (event.topic === 'inbox') return !data?.conversation || entryMatches(entry, data.conversation)
  return !('archive' in entry) && event.topic === 'timeline' && data?.event_type === 'reply_delivered'
}

export function mediaChanges(entry: ConversationEntry, event: LiveEvent): boolean {
  if ('archive' in entry || entry.key.platform !== 'qq') return false
  if (event.topic === 'resync') return true
  const data = event.data as { conversation?: unknown; media_changed?: boolean; resource?: string } | undefined
  if (event.topic === 'resources') return data?.resource === 'emoji' || data?.resource === 'images'
  return event.topic === 'inbox' && data?.media_changed === true && entryMatches(entry, data.conversation)
}

export function initialThreadOptions(entry: ConversationEntry) {
  const key = conversationId(entry)
  return queryOptions({
    queryKey: [...initialThreadKeys, key],
    queryFn: async ({ signal, client, queryKey }): Promise<InitialThread> => {
      const latestPath = threadPagePath(entry)
      const secondPath = threadPagePath(entry, { page: 2 })
      const [latest, second] = await Promise.allSettled([
        apiData<ThreadPage>(latestPath, { signal }), apiData<ThreadPage>(secondPath, { signal }),
      ])
      if (second.status === 'rejected' && (signal.aborted || isAccessDenied(second.reason))) throw second.reason
      if (latest.status === 'rejected') throw latest.reason
      const firstPage = latest.value
      if (!firstPage.messages.length && firstPage.next_before_id === null) {
        return { messages: [], older: null, secondPageError: null }
      }
      if (second.status === 'rejected' && client.getQueryData(queryKey) !== undefined) throw second.reason
      const secondPage = second.status === 'fulfilled' ? second.value : null
      const messages = new Map<string, ThreadMessage>()
      for (const message of firstPage.messages) messages.set(threadMessageKey(message), message)
      for (const message of secondPage?.messages ?? []) {
        const key = threadMessageKey(message)
        if (!messages.has(key)) messages.set(key, message)
      }
      const last = secondPage ?? firstPage
      let refreshed: InitialThread = {
        messages: [...messages.values()].reverse(),
        older: threadCursor(last),
        secondPageError: second.status === 'rejected' ? new Error(queryErrorMessage(second.reason), { cause: second.reason }) : null,
      }
      // A note or catalog update can affect a resend anywhere in the open history.
      // Reuse the authorized cursor, bounded by the number of pages already loaded.
      const previous = client.getQueryData<InitialThread>(queryKey)
      const loaded = previous?.messages.length ?? 0
      for (let offset = 2 * pageSize; offset < loaded && refreshed.older; offset += pageSize) {
        const path = threadPagePath(entry, refreshed.older)
        refreshed = mergeOlder(refreshed, await apiData<ThreadPage>(path, { signal }))
      }
      return refreshed
    },
  })
}

export function queryErrorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '读取失败。'
}

export function isAccessDenied(error: unknown): boolean {
  return error instanceof ApiError && [401, 403, 404].includes(error.status)
}
