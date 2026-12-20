import { Badge, Button, IconButton, Panel, ScrollEdge } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import { catalogKey, catalogOptions, conversationGroups, conversationId, isAccessDenied, queryErrorMessage, removeConversationQueries, selectedConversation } from './inbox-data'
import type { ConversationEntry, InboxView } from './inbox-data'
import { inboxTime } from './inbox-display'
import { InboxAvatar, inboxMediaSession } from './inbox-media'
import { qzoneStatusOptions, QzoneStatusPanel } from './qzone-status'
import { SessionSettingsDialog } from './session-settings'
import { TemporaryConversationBadge } from './temporary-conversation-badge'
import './inbox-catalog.css'

const titles = { desktop: '平台桌面', qq: 'QQ 会话', archive: '未归类历史' } as const
const longPressMs = 500
const maxMovePixels = 10

interface CatalogProps {
  readThread: (entry: ConversationEntry, backToList: () => void) => ReactNode
  openPlatformSettings: () => void
}

export default function InboxCatalog({ readThread, openPlatformSettings }: CatalogProps) {
  const query = useQuery(catalogOptions)
  const client = useQueryClient()
  const media = inboxMediaSession
  const [settingsId, setSettingsId] = useState<string | null>(null)
  const [showSpace, setShowSpace] = useState(false)
  const catalog = isAccessDenied(query.error) ? undefined : query.data
  const settings = catalog?.conversations.find(entry => conversationId(entry) === settingsId)
  useInitialReadWait(query.isFetching, catalog !== undefined)

  const [view, setView] = useState<InboxView>('desktop')
  const [chosen, setChosen] = useState<string | null>(null)
  const [threadOpen, setThreadOpen] = useState(false)
  const [selectionLost, setSelectionLost] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const activeButton = useRef<HTMLButtonElement>(null)
  const configured = useRef(false)
  const previousCatalog = useRef(new Map<string, ConversationEntry>())
  const press = useRef<{ timer: ReturnType<typeof setTimeout>; left: number; top: number; ready: boolean } | null>(null)
  const groups = catalog && view !== 'desktop' ? conversationGroups(catalog, view) : []
  const selected = catalog && view !== 'desktop' ? selectedConversation(catalog, view, chosen) : undefined
  const selectedId = selected ? conversationId(selected) : null
  const missingSelection = chosen !== null && !selected && (catalog !== undefined || isAccessDenied(query.error))
  const showing = missingSelection ? 'desktop' : view
  const space = useQuery({ ...qzoneStatusOptions, enabled: showSpace && showing === 'desktop' && !!catalog })

  useEffect(() => { if (isAccessDenied(query.error)) media.clear() }, [media, query.error])
  useEffect(() => { if (!settings) setSettingsId(null) }, [settings])
  const refreshAfterAvatarDenied = useCallback(() => {
    media.clear()
    void client.invalidateQueries({ queryKey: catalogKey, exact: true })
  }, [client, media])

  useEffect(() => {
    if (!catalog && !isAccessDenied(query.error)) return
    const identities = new Map([...(catalog?.conversations ?? []), ...(catalog?.archives ?? [])].map(entry => [conversationId(entry), entry] as const))
    for (const [id, entry] of previousCatalog.current) if (!identities.has(id)) {
      if ('key' in entry) media.clear(entry.key)
      removeConversationQueries(client, id, true)
    }
    previousCatalog.current = identities
  }, [catalog, client, media, query.error])

  useEffect(() => {
    if (missingSelection) {
      setView('desktop')
      setChosen(null)
      setThreadOpen(false)
      setSelectionLost(true)
    } else if (selectedId && chosen === null) {
      setChosen(selectedId)
    }
  }, [chosen, missingSelection, selectedId])

  function cancelPress() {
    if (press.current) clearTimeout(press.current.timer)
    press.current = null
  }
  useEffect(() => cancelPress, [])

  function enter(next: InboxView) {
    setView(next)
    setChosen(null)
    setThreadOpen(next !== 'desktop')
    setSelectionLost(false)
    heading.current?.focus()
  }

  function choose(entry: ConversationEntry) {
    setChosen(conversationId(entry))
    setThreadOpen(true)
  }

  function backToList() {
    setThreadOpen(false)
    requestAnimationFrame(() => activeButton.current?.focus())
  }

  function openSettings() {
    configured.current = true
    cancelPress()
    openPlatformSettings()
  }

  function platformClick() {
    if (configured.current) {
      configured.current = false
      return
    }
    enter('qq')
  }

  return <section className="inbox-catalog" aria-labelledby="inbox-catalog-title">
    <header className="inbox-catalog-header ui-header-stitch">
      <h1 id="inbox-catalog-title" ref={heading} tabIndex={-1}>{titles[showing]}</h1>
      {catalog && showing === 'desktop' && <Button onClick={openSettings}><Icon name="settings" />QQ 设置</Button>}
      {showing !== 'desktop' && <IconButton icon="home" label="返回平台桌面" onClick={() => enter('desktop')} />}
    </header>
    {query.isPending && <p role="status">正在读取平台会话…</p>}
    {query.error && <div role="alert"><p>{queryErrorMessage(query.error)}</p>
      <Button type="button" disabled={query.isFetching} onClick={() => void runActiveRequest(() => query.refetch())}>重试</Button>
    </div>}
    {(missingSelection || selectionLost) && <p role="status">原来的平台会话已不存在，已返回平台桌面。</p>}
    {catalog && showing === 'desktop' && <>
      <div className="inbox-catalog-tiles">
        <p>点击 QQ 进入会话。可用「QQ 设置」按钮，也可右键或长按 QQ。</p>
        <Button type="button" aria-label="进入 QQ 会话" title="右键或长按打开平台设置" aria-description="右键或长按打开平台设置" onClick={platformClick}
          onPointerDown={event => {
            configured.current = false
            if (event.pointerType !== 'touch') return
            cancelPress()
            press.current = { left: event.clientX, top: event.clientY, ready: false, timer: setTimeout(() => {
              if (press.current) press.current.ready = true
            }, longPressMs) }
          }} onPointerMove={event => {
            if (press.current && Math.hypot(event.clientX - press.current.left, event.clientY - press.current.top) > maxMovePixels) cancelPress()
          }} onPointerUp={event => { if (event.pointerType !== 'touch') cancelPress() }}
          onPointerCancel={cancelPress} onPointerLeave={event => { if (event.pointerType !== 'touch') cancelPress() }}
          onTouchEnd={event => {
            const ready = press.current?.ready
            cancelPress()
            if (ready) { event.preventDefault(); openSettings() }
          }}
          onContextMenu={event => {
            event.preventDefault()
            if (press.current) return
            if (!configured.current) openSettings()
          }} onKeyDown={event => {
            if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
              event.preventDefault()
              openSettings()
              configured.current = false
            }
          }}><svg aria-hidden="true" viewBox="0 0 16 16" fill="currentColor" shapeRendering="crispEdges"><path d="M5 1h6v1h2v2h1v5h1v3h-2v2h1v1H9v-1H7v1H2v-1h1v-2H1V9h1V4h1V2h2z"/><path fill="var(--surface,#fff)" d="M5 5h2v2H5zm4 0h2v2H9zm-4 5h6v3H5z"/><path fill="#d17b33" d="M6 8h4v1H6z"/></svg>QQ</Button>
        <Button aria-expanded={showSpace} onClick={() => setShowSpace(value => !value)}>
          <Icon name="timeline" />QQ 空间
        </Button>
        {Boolean(catalog.archives?.length) && <Button type="button" onClick={() => enter('archive')}><ShellIcon name="inbox" />未归类历史</Button>}
      </div>
      {showSpace && <Panel className="inbox-space ui-anim-reveal" role="region" aria-label="QQ 空间状态">
        <h2>QQ 空间状态</h2>
        {space.isPending && <p role="status">正在读取 QQ 空间状态…</p>}
        {space.error && <p role="alert">{queryErrorMessage(space.error)}</p>}
        {space.data && !space.error && <QzoneStatusPanel status={space.data} />}
      </Panel>}
    </>}
    {catalog && showing !== 'desktop' && !groups.length && <p role="status">{showing === 'qq' && !catalog.enabled
      ? 'QQ 收件箱未启用。可返回平台桌面，右键 QQ 图标打开平台设置。' : '暂无可查看的消息。'}</p>}
    {showing !== 'desktop' && groups.length > 0 && <div className="inbox-catalog-layout" data-thread-open={threadOpen}>
      <ScrollEdge className="inbox-catalog-viewport"><nav id="inbox-catalog-conversations" className="inbox-catalog-list" aria-label="收件箱会话">
        {groups.map(group => <section key={group.title} aria-label={group.title}>
          <h2>{group.title}</h2><ul>{group.entries.map(entry => {
            const id = conversationId(entry)
            const conversation = 'key' in entry ? entry : undefined
            const unread = conversation?.unread_count ?? 0
            const time = conversation ? inboxTime(conversation.last_timestamp) : ''
            return <li key={id} className="inbox-conversation-row" data-selected={id === selectedId}>
              <Button type="button" variant="ghost" className="inbox-conversation-open" ref={id === selectedId ? activeButton : undefined}
                aria-pressed={id === selectedId} onClick={() => choose(entry)}>
                <InboxAvatar entry={entry} name={entry.name} media={media} onDenied={refreshAfterAvatarDenied} />
                <span className="inbox-conversation-copy">
                  <span className="inbox-conversation-name" title={entry.name}>{entry.name}</span>
                  {conversation?.last_message_preview && <span className="inbox-conversation-preview" title={conversation.last_message_preview}>
                    {conversation.last_message_preview}</span>}
                </span>
                {(time || unread > 0 || conversation?.key.temporary_group_id) && <span className="inbox-conversation-details">
                  {time && <time dateTime={conversation?.last_timestamp}>{time}</time>}
                  <TemporaryConversationBadge entry={entry} />
                  {unread > 0 && <Badge className="inbox-catalog-unread" tone="danger" aria-label={`${unread} 条未读消息`}>
                    {unread > 99 ? '99+' : unread}</Badge>}
                </span>}
              </Button>
              {conversation && <IconButton icon="settings" variant="ghost" className="inbox-conversation-settings" aria-haspopup="dialog"
                label={`打开「${entry.name}」会话设置`} title="会话设置" onClick={() => setSettingsId(id)} />}
            </li>
          })}</ul>
        </section>)}
      </nav></ScrollEdge>
      {selected && <section aria-label={selected.name} className="inbox-catalog-thread" key={selectedId}>
        {readThread(selected, backToList)}
      </section>}
    </div>}
    {settings && <SessionSettingsDialog key={settingsId} open conversation={settings.key} title={`会话设置 · ${settings.name}`} onOpenChange={() => setSettingsId(null)} />}
  </section>
}
