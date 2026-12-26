import { Icon } from '../../ui/icons/Icon'
import { Badge, Button, ScrollEdge } from '../../ui'
import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useNavigate, useSearch } from '@tanstack/react-router'
import { useQueryClient } from '@tanstack/react-query'

import { useConsoleLive } from '../../lib/console-live'
import InboxCatalog from './InboxCatalog'
import { InboxActivity } from './inbox-activity'
import { catalogKey, conversationId, entryMatches, initialThreadKeys, queryErrorMessage, scopeId, threadMessageKey } from './inbox-data'
import type { ConversationEntry, MessageComponent, ThreadMessage } from './inbox-data'
import { groupTitle, inboxTime } from './inbox-display'
import { InboxAvatar, InboxMedia, inboxMediaSession, mediaPath, SentMediaDescription, type MediaSession } from './inbox-media'
import { InboxRetention } from './inbox-retention'
import { useInboxThread } from './use-inbox-thread'
import { TemporaryConversationBadge } from './temporary-conversation-badge'
import QQSettings from './qq-settings'
import './inbox-thread.css'

const olderThreshold = 4
const latestThreshold = 80

function PokeText({ message, part }: { message: ThreadMessage; part: MessageComponent }) {
  const sender = message.sender_name || message.sender_id || '未知发件人'
  const action = part.action?.trim() || '戳了戳'
  const target = part.target_name || part.target_account_id || '对方'
  const suffix = part.suffix?.trim() || ''
  const text = message.content && message.content !== '[戳一戳]' ? message.content : `${sender}${action}${target}${suffix}`
  const actionIndex = text.indexOf(action)
  if (actionIndex < 1 || !text.startsWith(target, actionIndex + action.length)) return text
  const targetEnd = actionIndex + action.length + target.length
  return <><strong>{text.slice(0, actionIndex)}</strong>{action}<strong>{target}</strong>{text.slice(targetEnd)}</>
}

export function MessageRow({ message, entry, media, onDenied, mediaRevision }: {
  message: ThreadMessage; entry: ConversationEntry; media: MediaSession; onDenied: (error: unknown) => void; mediaRevision?: number
}) {
  const sentImages = message.direction === 'outgoing' && message.source === 'inbox' &&
    (message.sent_media !== undefined || !message.attachments.length)
  function renderImage(position: number | undefined, key: number, label: string) {
    const path = mediaPath(entry, message, 'image', position)
    return path && position !== undefined ? <InboxMedia key={key} path={path} kind="image" label={`${label} ${position + 1}`}
      revision={mediaRevision} media={media} onDenied={onDenied} /> : <span key={key}>{label}原件未保存</span>
  }
  function renderPart(part: MessageComponent, index: number) {
    const recipient = part.target_account_id ? `QQ ${part.target_account_id}` : '未知'
    if (part.kind === 'text') return <span key={index}>{part.text}</span>
    if (part.kind === 'at') return <span key={index}>{part.all_members ? '@全体成员' : `@${recipient}`}</span>
    if (part.kind === 'reply') return <span key={index}>引用消息 {part.target_message_id || '编号未知'} · 原发件人：{recipient}</span>
    if (part.kind === 'poke') return <PokeText key={index} message={message} part={part} />
    if (part.kind === 'image') {
      if (sentImages) {
        const item = entryMatches(entry, message.conversation)
          ? message.sent_media?.find(media => media.position === part.position) : undefined
        return <SentMediaDescription key={index} item={item} />
      }
      return renderImage(part.attachment_index ?? undefined, index, '图片')
    }
    if (part.kind === 'forward') {
      return <Fragment key={index}>
        <span>{part.text || '[合并转发]'}</span>
        {part.attachment_indices?.map(position => renderImage(position, position, '转发图片'))}
      </Fragment>
    }
    return <span key={index}>{part.kind === 'record' ? '语音消息' : '未支持的消息组件'}</span>
  }
  const parts: MessageComponent[] = message.components.length ? message.components : [
    ...(message.quoted_message_id ? [{ kind: 'reply', target_message_id: message.quoted_message_id }] : []),
    ...(message.mentioned ? [{ kind: 'at' }] : []),
    ...(message.content ? [{ kind: 'text', text: message.content }] : []),
    ...message.attachments.map((attachment, index) => ({ kind: attachment.kind, attachment_index: index })),
  ]
  const poke = parts.find(part => part.kind === 'poke')
  const notice = message.event_type === 'poke_notice' || (poke && parts.length === 1)
  if (notice) return <article className="inbox-message-notice" data-message-key={threadMessageKey(message)}>
    {poke ? <PokeText message={message} part={poke} /> : message.content || '戳一戳'}
  </article>

  const name = message.sender_name || message.sender_id || '未知发件人'
  const title = groupTitle(message)
  return <article className="inbox-message" data-message-key={threadMessageKey(message)} data-direction={message.direction ?? 'unknown'}>
    <InboxAvatar entry={entry} name={name} message={message} media={media} onDenied={onDenied} />
    <div className="inbox-message-body">
      <header>{title && <Badge className="inbox-message-group-title">{title}</Badge>}<strong title={name}>{name}</strong>
        {!message.direction && <span>方向未知</span>}
        {message.source !== 'inbox' && <span>{message.source === 'timeline' ? '旧收件' : '迁入原件'}</span>}
      </header>
      <div className="inbox-message-bubble" data-image-only={!sentImages && parts.length === 1 && parts[0].kind === 'image'}>{parts.map(renderPart)}</div>
    </div>
  </article>
}

export function InboxThread({ entry, backToList, live }: {
  entry: ConversationEntry; backToList: () => void; live: ReturnType<typeof useConsoleLive>
}) {
  const thread = useInboxThread(entry, live)
  const media = inboxMediaSession
  const [typing, setTyping] = useState(false)
  const [replaced, setReplaced] = useState(false)
  const previousNewest = useRef<string | undefined>(undefined)
  const scroll = useRef<HTMLDivElement>(null)
  const contents = useRef<HTMLDivElement>(null)
  const [atTop, setAtTop] = useState(false)
  const position = useRef<{ top: number; nearLatest: boolean } | undefined>(undefined)
  const before = useRef<{ top: number; height: number } | undefined>(undefined)
  const busy = thread.loadingOlder || thread.loading
  const newest = thread.data?.messages.at(-1)
  const latestMessage = newest ? threadMessageKey(newest) : undefined
  useEffect(() => { if (thread.accessDenied && 'key' in entry) media.clear(entry.key) }, [entry, media, thread.accessDenied])
  const onDenied = useCallback((error: unknown) => { media.clear(); thread.rejectAccess(error) }, [media, thread.rejectAccess])
  const onTyping = useCallback((active: boolean) => {
    setTyping(active)
    if (!active) setReplaced(false)
  }, [])
  useEffect(() => {
    if (typing && previousNewest.current !== undefined && previousNewest.current !== latestMessage && newest?.direction === 'outgoing') setReplaced(true)
    previousNewest.current = latestMessage
  }, [latestMessage, newest?.direction, typing])
  useLayoutEffect(() => {
    const list = scroll.current
    if (!list || !thread.data) return
    if (before.current) {
      list.scrollTo({ top: before.current.top + list.scrollHeight - before.current.height, behavior: 'instant' })
      before.current = undefined
    } else {
      const selection = document.getSelection()
      const selecting = selection && !selection.isCollapsed && (list.contains(selection.anchorNode) || list.contains(selection.focusNode))
      if ((!position.current || position.current.nearLatest) && !selecting) list.scrollTo({ top: list.scrollHeight, behavior: 'instant' })
      else if (position.current) list.scrollTo({ top: position.current.top, behavior: 'instant' })
    }
    position.current = { top: list.scrollTop, nearLatest: list.scrollHeight - list.clientHeight - list.scrollTop <= latestThreshold }
  }, [thread.data, typing, replaced])

  useLayoutEffect(() => {
    const list = scroll.current
    const body = contents.current
    if (!list || !body) return
    const observer = new ResizeObserver(() => {
      const selection = document.getSelection()
      const selecting = selection && !selection.isCollapsed && (list.contains(selection.anchorNode) || list.contains(selection.focusNode))
      if (position.current?.nearLatest && !before.current && !selecting) list.scrollTo({ top: list.scrollHeight, behavior: 'instant' })
      setAtTop(list.scrollTop <= olderThreshold || list.scrollHeight <= list.clientHeight + olderThreshold)
    })
    observer.observe(list)
    observer.observe(body)
    return () => observer.disconnect()
  }, [thread.data !== undefined])

  function readOlder() {
    void thread.readOlder(() => {
      if (scroll.current) before.current = { top: scroll.current.scrollTop, height: scroll.current.scrollHeight }
    })
  }

  return <div className="inbox-thread">
    <header className="inbox-thread-heading">
      <Button className="inbox-thread-back" iconOnly variant="ghost" type="button" aria-label="返回会话列表" title="返回会话列表" onClick={backToList}>
        <Icon name="chevronRight" className="inbox-back-icon" />
      </Button>
      <h2 title={entry.name}>{entry.name}</h2>
      <TemporaryConversationBadge entry={entry} />
      {'key' in entry && entry.key.platform === 'qq' &&
        <span className="inbox-thread-affinity">会话亲和度 {entry.conversation_affinity}</span>}
    </header>
    {thread.error && <div role="alert"><p>{queryErrorMessage(thread.error)}</p>
      <Button type="button" disabled={busy} onClick={thread.olderFailed ? readOlder : () => void thread.refresh()}>重试</Button></div>}
    {thread.loading && <p role="status">正在加载消息…</p>}
    {!thread.accessDenied && <>
      {!('archive' in entry) && entry.key.platform === 'qq' && <InboxRetention entry={entry} refreshThread={thread.refresh} />}
      <ScrollEdge fill className="inbox-message-viewport"><div className="inbox-message-scroll" tabIndex={0} role="region" aria-label="会话消息" ref={scroll} aria-busy={busy}
        onScroll={event => {
          const element = event.currentTarget
          position.current = { top: element.scrollTop, nearLatest: element.scrollHeight - element.clientHeight - element.scrollTop <= latestThreshold }
          if (thread.error || busy) return
          setAtTop(element.scrollTop <= olderThreshold || element.scrollHeight <= element.clientHeight + olderThreshold)
          if (element.scrollTop <= element.clientHeight * 1.5) void thread.warmOlder()
        }}>
        <div className="inbox-message-content" ref={contents}>
        {thread.data?.older && atTop && <Button type="button" className="inbox-load-older" size="sm" disabled={busy} onClick={readOlder}>
          {thread.loadingOlder ? '正在加载更早的消息…' : '加载更早的消息'}</Button>}
        {thread.data?.messages.length === 0 && <p>没有可查看的消息。</p>}
        {thread.data?.messages.map((message, index, messages) => {
          const time = Date.parse(message.timestamp ?? '')
          const previous = Date.parse(messages[index - 1]?.timestamp ?? '')
          const separator = Number.isFinite(time) && (index === 0 || (Number.isFinite(previous) && time - previous > 300_000))
          return <Fragment key={threadMessageKey(message)}>
            {separator && <time className="inbox-time-separator" dateTime={message.timestamp}>{inboxTime(message.timestamp)}</time>}
            <MessageRow message={message} entry={entry} media={media} onDenied={onDenied} mediaRevision={thread.mediaRevision} />
          </Fragment>
        })}
        {typing && !replaced && <p role="status" className="ui-anim-shimmer-text">正在输入…</p>}
        </div>
      </div></ScrollEdge>
      {!('archive' in entry) && <InboxActivity entry={entry} live={live} setTyping={onTyping} onDenied={onDenied} />}
    </>}
  </div>
}

export default function InboxCandidate({ openPlatformSettings }: { openPlatformSettings: () => void }) {
  const live = useConsoleLive()
  const client = useQueryClient()
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    let queued = false
    function schedule() {
      queued = true
      if (document.hidden || !navigator.onLine || timer) return
      timer = setTimeout(() => {
        timer = undefined
        if (document.hidden || !navigator.onLine) return
        queued = false
        void client.refetchQueries({ queryKey: catalogKey, exact: true, type: 'active' }, { cancelRefetch: false })
      }, 200)
    }
    const visible = () => { if (queued) schedule() }
    const stop = live.subscribe({ onEvent(event) {
      if (!['inbox', 'timeline', 'resync'].includes(event.topic)) return
      if (event.topic !== 'timeline') {
        const route = (event.data as { conversation?: unknown } | undefined)?.conversation
        void client.invalidateQueries({ queryKey: initialThreadKeys, refetchType: 'none', predicate: query => {
          return !query.getObserversCount() && (route == null || query.queryKey[2] === scopeId(route))
        } })
      }
      void client.invalidateQueries({ queryKey: catalogKey, exact: true, refetchType: 'none' })
      schedule()
    } })
    document.addEventListener('visibilitychange', visible)
    window.addEventListener('online', visible)
    return () => { clearTimeout(timer); stop(); document.removeEventListener('visibilitychange', visible); window.removeEventListener('online', visible) }
  }, [client, live])
  return <InboxCatalog openPlatformSettings={openPlatformSettings}
    readThread={(entry, backToList) => <InboxThread entry={entry} key={conversationId(entry)} backToList={backToList} live={live} />} />
}

export function InboxBrowserCandidate() {
  const navigate = useNavigate()
  const focus = useSearch({ strict: false, select: search => search.platformSetting })
  return focus ? <QQSettings focusField={focus} onBack={() => void navigate({ to: '/inbox', search: {} })} />
    : <InboxCandidate openPlatformSettings={() => void navigate({ to: '/inbox', search: { platformSetting: 'qq' } })} />
}
