import { useEffect, useId, useRef, useState } from 'react'

import { apiData, apiFile, ApiError } from '../../lib/api'
import { ShellIcon } from '../../shell-icons'
import { conversationScope, entryMatches, queryErrorMessage } from './inbox-data'
import type { ConversationEntry, ThreadMessage } from './inbox-data'

const mediaLifetime = 30_000
const mediaBudgets = { avatar: [128, 8 * 1024 * 1024], image: [40, 32 * 1024 * 1024] } as const
type MediaKind = keyof typeof mediaBudgets
type Description = { description: string | null; source: 'vlm' | 'emoji_catalog' | null; reason: string | null; vlm_available?: boolean }
const imageTypes = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp'])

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

export function mediaPath(entry: ConversationEntry, message: ThreadMessage, kind: MediaKind, position?: number) {
  const key = message.conversation
  if (message.source !== 'inbox' || !key || !entryMatches(entry, key) || !Number.isSafeInteger(message.id) || message.id < 1) return null
  if (kind === 'avatar' && (key.platform !== 'qq' || !message.sender_id || key.temporary_group_id || message.event_type === 'poke_notice')) return null
  if (kind === 'image' && (position === undefined || !Number.isInteger(position) || message.attachments[position]?.kind !== 'image')) return null
  return `/api/inbox/messages/${message.id}/${kind === 'avatar' ? 'avatar' : `images/${position}`}?${conversationScope(key)}`
}

export function makeMediaSession() {
  const cache = new Map<string, { kind: MediaKind; blob: Blob; expires: number }>()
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
          queue.splice(queue.indexOf(start), 1)
          reject(signal.reason)
        }
        queue.push(start)
        signal.addEventListener('abort', cancel, { once: true })
      })
    }
    try {
      signal.throwIfAborted()
      const blob = await apiFile(path, { signal }).catch((error: unknown) => {
        signal.throwIfAborted()
        if (error instanceof ApiError && error.status > 0) {
          const message = kind === 'avatar' ? '这个头像暂不可读取。' : '这个会话中的图片暂不可读取。'
          throw new ApiError(error.status, message, error.retryAfter, { cause: error })
        }
        throw error
      })
      signal.throwIfAborted()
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
      active -= 1
      queue.shift()?.()
    }
  }
  return { load, clear: () => cache.clear() }
}

export type MediaSession = ReturnType<typeof makeMediaSession>

export function InboxMedia({ path, kind, label, media, onDenied }: {
  path: string; kind: MediaKind; label: string; media: MediaSession; onDenied: (error: unknown) => void
}) {
  const target = useRef<HTMLElement>(null)
  const picture = useRef<HTMLDialogElement>(null)
  const pictureTitle = useId()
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
      picture.current?.close()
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
    const controller = new AbortController()
    apiData<Description>(`${path}&view=description`, { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setDescription(result)
    }).catch(reason => {
      if (controller.signal.aborted) return
      if (reason instanceof ApiError && reason.status === 403) onDenied(reason)
      setDescription(new Error(queryErrorMessage(reason)))
    })
    return () => controller.abort()
  }, [showDescription, path, onDenied])

  if (kind === 'avatar') return <span className="inbox-avatar" ref={target} aria-hidden="true">
    {url && !error ? <img src={url} alt="" decoding="async" referrerPolicy="no-referrer" /> : '•'}
  </span>
  return <figure className="inbox-private-image" ref={target} aria-label={label}>
    <div className="inbox-image-preview">{url && !error ? <button type="button" onClick={() => { picture.current?.showModal(); setPreviewOpen(true) }} aria-label={`查看${label}`}>
      <img src={url} alt={label} decoding="async" referrerPolicy="no-referrer" />
    </button> : <p role="status">{error || `${label} · 等待加载`}</p>}
    {error && <button type="button" onClick={() => { setError(''); setAttempt(previous => previous + 1) }}>重试图片</button>}</div>
    <button type="button" aria-expanded={showDescription} onClick={() => { setDescription(null); setShowDescription(value => !value) }}>
      {showDescription ? '收起图片说明' : '查看图片说明'}</button>
    {showDescription && <p className="inbox-image-description" role="status">{description instanceof Error ? description.message : !description ? '正在读取说明…' :
      description.description && description.source && ['vlm', 'emoji_catalog'].includes(description.source)
        ? `来源：${description.source === 'vlm' ? '视觉模型（VLM）' : '表情资料库'}\n${description.description}`
        : '没有已保存的图片说明。'}</p>}
    {(url || previewOpen) && <dialog className="ui-dialog inbox-picture-dialog" ref={picture} onClose={() => setPreviewOpen(false)} aria-labelledby={pictureTitle} {...{ closedby: 'any' }}>
      <header><h3 id={pictureTitle}>{label}</h3><form method="dialog"><button className="ui-btn ui-btn-icon" aria-label="关闭图片预览"><ShellIcon name="close" /></button></form></header>
      <div className="inbox-picture-body">{url && <img src={url} alt={label} />}</div>
    </dialog>}
  </figure>
}
