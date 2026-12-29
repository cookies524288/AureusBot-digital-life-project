import { useThreadAnchor } from '../../ui/useThreadAnchor'
import { Message, MessageFeed, MessageTime, Typing } from '../../ui/streams'
import { InteractionNotice, ThreadActions, ThreadHeading } from '../../ui/threads'
import { LoadingDots, Badge, FixedToolbar, ReceiptAction, RegionFeedback, Text } from '../../ui'
import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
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

function PokeText({ message, part }: { message: ThreadMessage; part: MessageComponent }) {
  const sender = message.sender_name || message.sender_id || '未知发件人'
  const action = part.action?.trim() || '戳了戳'
  const target = part.target_name || part.target_account_id || '对方'
  const suffix = part.suffix?.trim() || ''
  const text = message.content && message.content !== '[戳一戳]' ? message.content : `${sender}${action}${target}${suffix}`
  const actionIndex = text.indexOf(action)
  if (actionIndex < 1 || !text.startsWith(target, actionIndex + action.length)) return text
  const targetEnd = actionIndex + action.length + target.length
  return <InteractionNotice actor={text.slice(0, actionIndex)} action={action} target={target} suffix={text.slice(targetEnd)} />
}

export function MessageRow({ message, entry, media, onDenied, mediaRevision }: {
  message: ThreadMessage; entry: ConversationEntry; media: MediaSession; onDenied: (error: unknown) => void; mediaRevision?: number
}) {
  const sentImages = message.direction === 'outgoing' && message.source === 'inbox' &&
    (message.sent_media !== undefined || !message.attachments.length)
  function renderImage(position: number | undefined, key: number, label: string) {
    const path = mediaPath(entry, message, 'image', position)
    return path && position !== undefined ? <InboxMedia key={key} path={path} kind="image" label={`${label} ${position + 1}`}
      revision={mediaRevision} media={media} onDenied={onDenied} /> : <Fragment key={key}>{label}原件未保存</Fragment>
  }
  function renderPart(part: MessageComponent, index: number) {
    const recipient = part.target_account_id ? `QQ ${part.target_account_id}` : '未知'
    if (part.kind === 'text') return <Fragment key={index}>{part.text}</Fragment>
    if (part.kind === 'at') return <Fragment key={index}>{part.all_members ? '@全体成员' : `@${recipient}`}</Fragment>
    if (part.kind === 'reply') return <Fragment key={index}><Text>引用消息 {part.target_message_id || '编号未知'}</Text><Text>原发件人 {recipient}</Text></Fragment>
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
        {part.text || '[合并转发]'}
        {part.attachment_indices?.map(position => renderImage(position, position, '转发图片'))}
      </Fragment>
    }
    return <Fragment key={index}>{part.kind === 'record' ? '语音消息' : '未支持的消息组件'}</Fragment>
  }
  const parts: MessageComponent[] = message.components.length ? message.components : [
    ...(message.quoted_message_id ? [{ kind: 'reply', target_message_id: message.quoted_message_id }] : []),
    ...(message.mentioned ? [{ kind: 'at' }] : []),
    ...(message.content ? [{ kind: 'text', text: message.content }] : []),
    ...message.attachments.map((attachment, index) => ({ kind: attachment.kind, attachment_index: index })),
  ]
  const poke = parts.find(part => part.kind === 'poke')
  const notice = message.event_type === 'poke_notice' || (poke && parts.length === 1)
  if (notice) return <Message direction="notice" entry={threadMessageKey(message)}>
    {poke ? <PokeText message={message} part={poke} /> : message.content || '戳一戳'}
  </Message>

  const name = message.sender_name || message.sender_id || '未知发件人'
  const title = groupTitle(message)
  return <Message entry={threadMessageKey(message)} direction={message.direction ?? 'unknown'} author={name}
    avatar={<InboxAvatar entry={entry} name={name} message={message} />}
    prefix={title && <Badge truncate>{title}</Badge>}
    meta={<>
      {!message.direction && <Badge>方向未知</Badge>}
      {message.source !== 'inbox' && <Badge>{message.source === 'timeline' ? '旧收件' : '迁入原件'}</Badge>}
    </>}
    mediaOnly={!sentImages && parts.length === 1 && parts[0].kind === 'image'}>
    {parts.map(renderPart)}
  </Message>
}

export function InboxThread({ entry, backToList, live }: {
  entry: ConversationEntry; backToList: () => void; live: ReturnType<typeof useConsoleLive>
}) {
  const thread = useInboxThread(entry, live)
  const media = inboxMediaSession
  const [typing, setTyping] = useState(false)
  const [replaced, setReplaced] = useState(false)
  const previousNewest = useRef<string | undefined>(undefined)
  const busy = thread.loadingOlder || thread.loading
  const anchor = useThreadAnchor(thread.data, typing && !replaced, busy || thread.error ? undefined : thread.warmOlder)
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
  function readOlder() {
    void thread.readOlder(anchor.beforePrepend)
  }

  const failure = thread.error ? queryErrorMessage(thread.error) : undefined
  const current = !thread.accessDenied && !('archive' in entry)
  return <FixedToolbar fill label="会话消息" bodyRef={anchor.bodyRef} busy={busy}
    toolbar={<>
      <ThreadHeading title={entry.name} onBack={backToList} badge={<TemporaryConversationBadge entry={entry} />}
        detail={'key' in entry && entry.key.platform === 'qq' ? '会话亲和度 ' + entry.conversation_affinity : undefined} />
      <ThreadActions>
        <RegionFeedback compact operation="消息读取" phase={failure ? 'error' : thread.loading ? 'pending' : 'idle'}
          announcement={failure ? 'alert' : 'status'} message={failure}
          action={failure ? { label: '重试', pending: busy, onClick: thread.olderFailed ? readOlder : () => void thread.refresh() } : undefined} />
        {current && entry.key.platform === 'qq' && <InboxRetention entry={entry} refreshThread={thread.refresh} />}
      </ThreadActions>
    </>}
    footer={current && <InboxActivity entry={entry} live={live} setTyping={onTyping} onDenied={onDenied} />}
    onScroll={anchor.onScroll}>
    {!thread.accessDenied && <MessageFeed ref={anchor.feedRef}>
      {thread.loading && <LoadingDots label="正在加载消息…" />}
      {thread.data?.older && <ReceiptAction icon="history" operation="加载更早的消息" label="加载更早的消息"
        phase={thread.loadingOlder ? 'pending' : 'idle'} loadingLabel="正在加载…" disabled={thread.loading} onClick={readOlder} />}
      {thread.data?.messages.length === 0 && <Text>没有可查看的消息。</Text>}
      {thread.data?.messages.map((message, index, messages) => {
        const time = Date.parse(message.timestamp ?? '')
        const previous = Date.parse(messages[index - 1]?.timestamp ?? '')
        const separator = Number.isFinite(time) && (index === 0 || (Number.isFinite(previous) && time - previous > 300_000))
        return <Fragment key={threadMessageKey(message)}>
          {separator && <MessageTime dateTime={message.timestamp}>{inboxTime(message.timestamp)}</MessageTime>}
          <MessageRow message={message} entry={entry} media={media} onDenied={onDenied} mediaRevision={thread.mediaRevision} />
        </Fragment>
      })}
      {typing && !replaced && <Typing label="正在输入…" />}
    </MessageFeed>}
  </FixedToolbar>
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
