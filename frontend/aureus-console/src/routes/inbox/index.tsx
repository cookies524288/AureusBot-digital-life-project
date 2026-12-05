import { Button } from '../../ui'
import { SessionSettingsPanel } from './session-settings'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { useConsoleLive } from '../../lib/console-live'
import { formatRecordTime } from '../timeline-data'
import InboxCatalog from './InboxCatalog'
import { InboxActivity } from './inbox-activity'
import { catalogKey, conversationId, initialThreadKeys, queryErrorMessage, scopeId, threadMessageKey } from './inbox-data'
import type { ConversationEntry, MessageComponent, ThreadMessage } from './inbox-data'
import { InboxMedia, makeMediaSession, mediaPath } from './inbox-media'
import { InboxRetention } from './inbox-retention'
import { useInboxThread } from './use-inbox-thread'
import QQSettings from './qq-settings'
import './inbox-thread.css'

const olderThreshold = 120
const latestThreshold = 80

function MessageRow({ message, entry, media, onDenied }: {
  message: ThreadMessage; entry: ConversationEntry; media: ReturnType<typeof makeMediaSession>; onDenied: (error: unknown) => void
}) {
  const avatar = mediaPath(entry, message, 'avatar')
  function renderPart(part: MessageComponent, index: number) {
    const recipient = part.target_account_id ? `QQ ${part.target_account_id}` : '未知'
    if (part.kind === 'text') return <span key={index}>{part.text}</span>
    if (part.kind === 'at') return <span key={index}>{part.all_members ? '@全体成员' : `@${recipient}`}</span>
    if (part.kind === 'reply') return <span key={index}>引用消息 {part.target_message_id || '编号未知'} · 原发件人：{recipient}</span>
    if (part.kind === 'poke') return <span key={index}>{message.event_type === 'poke_notice'
      ? message.conversation?.kind === 'group' ? '群戳' : '私聊戳' : '窗口抖动'}：{message.sender_id ?? '未知'} → {recipient}
      {[part.action, part.suffix].filter(Boolean).map(value => ` · ${value}`)}</span>
    if (part.kind === 'image') {
      const position = part.attachment_index ?? undefined
      const path = mediaPath(entry, message, 'image', position)
      return path && position !== undefined ? <InboxMedia key={index} path={path} kind="image" label={`图片 ${position + 1}`}
        media={media} onDenied={onDenied} /> : <span key={index}>图片原件未保存</span>
    }
    return <span key={index}>{part.kind === 'record' ? '语音消息' : '未支持的消息组件'}</span>
  }
  const parts: MessageComponent[] = message.components.length ? message.components : [
    ...(message.quoted_message_id ? [{ kind: 'reply', target_message_id: message.quoted_message_id }] : []),
    ...(message.mentioned ? [{ kind: 'at' }] : []),
    ...(message.content ? [{ kind: 'text', text: message.content }] : []),
    ...message.attachments.map((attachment, index) => ({ kind: attachment.kind, attachment_index: index })),
  ]
  return <article className="inbox-message" data-message-key={threadMessageKey(message)} data-direction={message.direction ?? 'unknown'}>
    <header><strong>{message.sender_name || message.sender_id || '未知发件人'}</strong>
      {message.sender_id && message.sender_id !== message.sender_name && <span>QQ {message.sender_id}</span>}
      {!message.direction && <span>方向未知</span>}
      {message.source !== 'inbox' && <span>{message.source === 'timeline' ? '旧收件' : '迁入原件'}</span>}
      {message.timestamp ? <time dateTime={message.timestamp}>{formatRecordTime(message.timestamp)}</time> : <span>时间未知</span>}
      {message.conversation && message.components.some(part => ['at', 'reply', 'poke'].includes(part.kind)) &&
        <span>收发账号 {message.conversation.account_id} · 会话 {message.conversation.recipient_id}
          {message.platform_message_id && ` · 消息 ${message.platform_message_id}`}</span>}
    </header>
    <div className="inbox-message-body">
      {avatar ? <InboxMedia path={avatar} kind="avatar" label="头像" media={media} onDenied={onDenied} />
        : <span className="inbox-avatar" aria-hidden="true">•</span>}
      <div className="inbox-message-bubble">{parts.map(renderPart)}</div>
    </div>
  </article>
}

export function InboxThread({ entry, backToList, live }: {
  entry: ConversationEntry; backToList: () => void; live: ReturnType<typeof useConsoleLive>
}) {
  const thread = useInboxThread(entry, live)
  const [media] = useState(makeMediaSession)
  const [typing, setTyping] = useState(false)
  const [replaced, setReplaced] = useState(false)
  const previousNewest = useRef<string | undefined>(undefined)
  const scroll = useRef<HTMLDivElement>(null)
  const position = useRef<{ top: number; nearLatest: boolean } | undefined>(undefined)
  const before = useRef<{ top: number; height: number } | undefined>(undefined)
  const busy = thread.loadingOlder || thread.loading
  const newest = thread.data?.messages.at(-1)
  const latestMessage = newest ? threadMessageKey(newest) : undefined
  useEffect(() => () => media.clear(), [media])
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
      list.scrollTop = before.current.top + list.scrollHeight - before.current.height
      before.current = undefined
    } else {
      const selection = document.getSelection()
      const selecting = selection && !selection.isCollapsed && (list.contains(selection.anchorNode) || list.contains(selection.focusNode))
      if (!position.current) {
        const latestRow = list.querySelector('[data-message-key]:last-of-type')
        if (latestRow) list.scrollTop += latestRow.getBoundingClientRect().top - list.getBoundingClientRect().top
      } else if (position.current.nearLatest && !selecting && !list.contains(document.activeElement)) list.scrollTop = list.scrollHeight
      else list.scrollTop = position.current.top
    }
    position.current = { top: list.scrollTop, nearLatest: list.scrollHeight - list.clientHeight - list.scrollTop <= latestThreshold }
  }, [thread.data, typing, replaced])

  function readOlder() {
    void thread.readOlder(() => {
      if (scroll.current) before.current = { top: scroll.current.scrollTop, height: scroll.current.scrollHeight }
    })
  }

  return <div className="inbox-thread">
    <header className="inbox-thread-heading"><h2 title={entry.name}>{entry.name}</h2><Button type="button" onClick={backToList}>返回会话列表</Button></header>
    {thread.error && <div role="alert"><p>{queryErrorMessage(thread.error)}</p>
      <Button type="button" disabled={busy} onClick={thread.olderFailed ? readOlder : () => void thread.refresh()}>重试</Button></div>}
    {thread.loading && <p role="status">正在加载消息…</p>}
    {!thread.accessDenied && <>
      {!('archive' in entry) && <SessionSettingsPanel conversation={entry.key} />}
      {!('archive' in entry) && entry.key.platform === 'qq' && <InboxRetention entry={entry} refreshThread={thread.refresh} />}
      <div className="inbox-message-scroll" tabIndex={0} role="region" aria-label="会话消息" ref={scroll} aria-busy={busy}
        onScroll={event => {
          const element = event.currentTarget
          position.current = { top: element.scrollTop, nearLatest: element.scrollHeight - element.clientHeight - element.scrollTop <= latestThreshold }
          if (thread.error || busy) return
          if (element.scrollTop <= olderThreshold) readOlder()
          else if (element.scrollTop <= element.clientHeight * 1.5) void thread.warmOlder()
        }}>
        {thread.data?.older && <Button type="button" className="inbox-load-older" size="sm" disabled={busy} onClick={readOlder}>
          {thread.loadingOlder ? '正在加载更早的消息…' : '加载更早的消息'}</Button>}
        {thread.data?.messages.length === 0 && <p>没有可查看的消息。</p>}
        {thread.data?.messages.map(message => <MessageRow key={threadMessageKey(message)} message={message} entry={entry}
          media={media} onDenied={onDenied} />)}
        {typing && !replaced && <p role="status">正在输入…</p>}
      </div>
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
  const [settingsOpen, setSettingsOpen] = useState(false)
  return settingsOpen ? <QQSettings onBack={() => setSettingsOpen(false)} />
    : <InboxCandidate openPlatformSettings={() => setSettingsOpen(true)} />
}
