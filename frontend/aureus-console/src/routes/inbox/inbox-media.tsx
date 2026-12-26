import { useEffect, useRef, useState } from 'react'
import { getAuth, subscribeAuth } from '../../lib/auth'

import { Button, Dialog } from '../../ui'

import { apiData, apiFile, ApiError } from '../../lib/api'
import type { components } from '../../lib/generated/api-types'
import { ShellIcon } from '../../shell-icons'
import { conversationScope, entryMatches, queryErrorMessage } from './inbox-data'
import type { ConversationEntry, ConversationKey, ThreadMessage } from './inbox-data'

const mediaLifetime = 30_000
const mediaBudgets = { image: [40, 32 * 1024 * 1024] } as const
type MediaKind = keyof typeof mediaBudgets
type Description = components['schemas']['InboxImageDescriptionResponse']
type SentMedia = components['schemas']['InboxSentMediaResponse']
const imageTypes = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp'])

const origins: Record<SentMedia['origin'], string> = {
  catalog: '表情资料库', direct: '视觉模型识别', exact: '相同原图的说明',
  legacy: '历史说明（来源未核实）', labels: '仅有标签', none: '暂无说明',
}

export function SentMediaDescription({ item }: { item?: SentMedia }) {
  const kind = item?.kind === 'sticker' ? '表情包' : '图片'
  const available = item?.availability === 'ready' && item.origin !== 'none' && item.description
  const source = available ? origins[item.origin] : item?.availability === 'unavailable' ? '说明不可用' : '暂无说明'
  return <span className="inbox-sent-media">
    <span className="inbox-image-description">已发送{kind} · {source}</span>
    {available && <span>{item.description}</span>}
  </span>
}

export function imageDescription(result: Description | Error | null): string {
  if (result instanceof Error) return result.message
  if (!result) return '正在读取说明…'
  if (!result.description || !result.source || result.origin === 'none') {
    return result.reason === 'failed' ? '图片说明不可用。' : '没有已保存的图片说明。'
  }
  const label = result.origin ? origins[result.origin] : result.source === 'vlm' ? '视觉模型（VLM）' : '表情资料库'
  return `${label}\n${result.description}`
}

// 全页面共享单个 IntersectionObserver，避免每张头像/图片各自创建观察器。
const visibilityCallbacks = new WeakMap<Element, (visible: boolean) => void>()
let sharedObserver: IntersectionObserver | undefined

function observeMediaVisibility(element: Element, onChange: (visible: boolean) => void) {
  if (typeof IntersectionObserver === 'undefined') {
    onChange(true)
    return () => {}
  }
  sharedObserver ??= new IntersectionObserver(entries => {
    for (const entry of entries) visibilityCallbacks.get(entry.target)?.(entry.isIntersecting)
  }, { rootMargin: '400px' })
  visibilityCallbacks.set(element, onChange)
  sharedObserver.observe(element)
  return () => {
    visibilityCallbacks.delete(element)
    sharedObserver?.unobserve(element)
  }
}

export function mediaPath(entry: ConversationEntry, message: ThreadMessage, kind: MediaKind | 'avatar', position?: number) {
  const key = message.conversation
  if (message.source !== 'inbox' || !key || !entryMatches(entry, key) || !Number.isSafeInteger(message.id) || message.id < 1) return null
  if (kind === 'avatar' && (key.platform !== 'qq' || !message.sender_id || key.temporary_group_id || message.event_type === 'poke_notice')) return null
  if (kind === 'image' && (position === undefined || !Number.isInteger(position) || message.attachments[position]?.kind !== 'image')) return null
  return kind === 'avatar' ? avatarPath(key, message.sender_id!)
    : `/api/inbox/messages/${message.id}/images/${position}?${conversationScope(key)}`
}

function avatarPath(key: ConversationKey, senderId: string) {
  const scope = conversationScope(key)
  scope.set('sender_id', senderId)
  return `/api/inbox/conversations/avatar?${scope}`
}

export function InboxAvatar({ entry, name, message, media, onDenied }: {
  entry: ConversationEntry; name: string; message?: ThreadMessage; media: MediaSession; onDenied: (error: unknown) => void
}) {
  const initial = Array.from(name.trim())[0] || '•'
  const path = message ? mediaPath(entry, message, 'avatar') : catalogAvatarPath(entry)
  return path ? <InboxAvatarImage key={path} path={path} initial={initial} />
    : <span className="inbox-avatar" aria-hidden="true">{initial}</span>
}

function catalogAvatarPath(entry: ConversationEntry) {
  if (!('key' in entry) || entry.key.platform !== 'qq' || entry.key.temporary_group_id) return null
  if (entry.key.kind === 'group') return `/api/inbox/conversations/avatar?${conversationScope(entry.key)}`
  const identifier = entry.avatar_message_id
  return entry.key.kind === 'private' && typeof identifier === 'number' && Number.isSafeInteger(identifier) && identifier > 0
    ? avatarPath(entry.key, entry.key.recipient_id) : null
}

function InboxAvatarImage({ path, initial }: { path: string; initial: string }) {
  const [failed, setFailed] = useState(false)
  useEffect(() => setFailed(false), [path])
  return <span className="inbox-avatar" aria-hidden="true">
    {failed ? initial : <img src={path} alt="" decoding="async" referrerPolicy="same-origin" onError={() => setFailed(true)} />}
  </span>
}

export function makeMediaSession() {
  const cache = new Map<string, { kind: MediaKind; blob: Blob; expires: number }>()
  const pending = new Map<object, string>()
  let active = 0
  const queue: (() => void)[] = []

  async function load(path: string, kind: MediaKind, signal: AbortSignal) {
    signal.throwIfAborted()
    const cached = cache.get(path)
    cache.delete(path)
    if (cached && cached.expires > performance.now()) {
      cache.set(path, cached)
      return cached
    }
    const ticket = {}
    pending.set(ticket, path)
    if (active < 3) {
      active += 1
    } else {
      await new Promise<void>((resolve, reject) => {
        const start = () => {
          signal.removeEventListener('abort', cancel)
          active += 1
          resolve()
        }
        const cancel = () => {
          pending.delete(ticket)
          queue.splice(queue.indexOf(start), 1)
          reject(signal.reason)
        }
        queue.push(start)
        signal.addEventListener('abort', cancel, { once: true })
      })
    }
    try {
      signal.throwIfAborted()
      if (!pending.has(ticket)) throw new DOMException('缓存已失效', 'AbortError')
      const blob = await apiFile(path, { signal }).catch((error: unknown) => {
        signal.throwIfAborted()
        if (error instanceof ApiError && error.status > 0) {
          throw new ApiError(error.status, '这个会话中的图片暂不可读取。', error.retryAfter, { cause: error })
        }
        throw error
      })
      signal.throwIfAborted()
      if (!pending.has(ticket)) throw new DOMException('缓存已失效', 'AbortError')
      if (!imageTypes.has(blob.type)) throw new Error('服务未返回支持的图片。')
      const [maxEntries, maxBytes] = mediaBudgets[kind]
      const item = { kind, blob, expires: performance.now() + mediaLifetime }
      if (blob.size <= maxBytes) {
        const entries = [...cache].filter(([, value]) => value.kind === kind)
        let bytes = blob.size + entries.reduce((total, [, value]) => total + value.blob.size, 0)
        while (entries.length >= maxEntries || bytes > maxBytes) {
          const oldest = entries.shift()!
          cache.delete(oldest[0]); bytes -= oldest[1].blob.size
        }
        cache.set(path, item)
      }
      return item
    } finally {
      pending.delete(ticket)
      active -= 1
      queue.shift()?.()
    }
  }
  function clear(scope?: ConversationKey) {
    if (!scope) {
      cache.clear()
      pending.clear()
      return
    }
    const suffix = `?${conversationScope(scope)}`
    for (const path of cache.keys()) if (path.endsWith(suffix)) cache.delete(path)
    for (const [ticket, path] of pending) if (path.endsWith(suffix)) pending.delete(ticket)
  }
  return { load, clear }
}

export type MediaSession = ReturnType<typeof makeMediaSession>

export const inboxMediaSession = makeMediaSession()
subscribeAuth(() => {
  if (getAuth().mode !== 'ready') inboxMediaSession.clear()
})

export function InboxMedia({ path, kind, label, media, onDenied, revision = 0 }: {
  path: string; kind: MediaKind; label: string; media: MediaSession; onDenied: (error: unknown) => void; revision?: number
}) {
  const target = useRef<HTMLElement>(null)
  const [near, setNear] = useState(false)
  const [previewOpen, setPreviewOpen] = useState(false)
  const needsImage = near || previewOpen
  const [attempt, setAttempt] = useState(0)
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [showDescription, setShowDescription] = useState(false)
  const [description, setDescription] = useState<Description | Error | null>(null)

  useEffect(() => {
    if (!target.current) return
    return observeMediaVisibility(target.current, setNear)
  }, [])

  useEffect(() => {
    if (!needsImage) return
    const controller = new AbortController()
    let objectUrl = ''
    setError('')
    media.load(path, kind, controller.signal).then(({ blob }) => {
      if (controller.signal.aborted) return
      objectUrl = URL.createObjectURL(blob)
      setUrl(objectUrl)
    }).catch(reason => {
      if (controller.signal.aborted) return
      setPreviewOpen(false)
      // 401 已由公共请求层按会话处理，当前会话只在收到 403 时撤掉内容。
      if (reason instanceof ApiError && reason.status === 403) onDenied(reason)
      setError(queryErrorMessage(reason))
    })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
      setUrl('')
    }
  }, [needsImage, attempt, path, kind, media, onDenied])

  useEffect(() => {
    if (!showDescription) return
    setDescription(null)
    const controller = new AbortController()
    apiData<Description>(`${path}&view=description`, { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setDescription(result)
    }).catch(reason => {
      if (controller.signal.aborted) return
      if (reason instanceof ApiError && reason.status === 403) onDenied(reason)
      setDescription(new Error(queryErrorMessage(reason)))
    })
    return () => controller.abort()
  }, [showDescription, path, onDenied, revision])

  return <figure className="inbox-private-image" ref={target} aria-label={label}>
    <div className="inbox-image-preview">{url && !error ? <button type="button" onClick={() => setPreviewOpen(true)} aria-label={`查看${label}`}>
      <img src={url} alt={label} decoding="async" referrerPolicy="no-referrer" />
    </button> : <p role="status">{error || `${label} · 等待加载`}</p>}
    {error && <Button onClick={() => { setError(''); setAttempt(previous => previous + 1) }}>重试图片</Button>}</div>
    <Button size="sm" aria-expanded={showDescription} onClick={() => { setDescription(null); setShowDescription(value => !value) }}>
      {showDescription ? '收起图片说明' : '查看图片说明'}</Button>
    {showDescription && <p className="inbox-image-description ui-anim-reveal" role="status">{imageDescription(description)}</p>}
    {(url || previewOpen) && <Dialog className="inbox-picture-dialog" open={previewOpen} onOpenChange={setPreviewOpen} title={label}
      headerAction={<Button iconOnly onClick={() => setPreviewOpen(false)} aria-label="关闭图片预览"><ShellIcon name="close" /></Button>}>
      <div className="inbox-picture-body">{url && <img src={url} alt={label} />}</div>
    </Dialog>}
  </figure>
}
