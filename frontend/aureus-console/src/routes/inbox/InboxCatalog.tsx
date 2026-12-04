import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData } from '../../lib/api'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import { catalogOptions, conversationGroups, conversationId, isAccessDenied, queryErrorMessage, removeConversationQueries, selectedConversation } from './inbox-data'
import type { ConversationEntry, InboxView } from './inbox-data'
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
  const [showSpace, setShowSpace] = useState(false)
  const space = useQuery({ queryKey: ['qzone', 'status'], enabled: showSpace,
    queryFn: ({ signal }) => apiData<{
      enabled: boolean; connected: boolean; browse_cooldown_seconds?: number
      feeds: { feed_id: string; author_name: string; content: string }[]
      actions: { action_kind: string; detail: string; recorded_at: string }[]
    }>('/api/qzone/status', { signal }) })
  const client = useQueryClient()
  const catalog = isAccessDenied(query.error) ? undefined : query.data
  useInitialReadWait(query.isFetching, catalog !== undefined)

  const [view, setView] = useState<InboxView>('desktop')
  const [chosen, setChosen] = useState<string | null>(null)
  const [threadOpen, setThreadOpen] = useState(false)
  const [selectionLost, setSelectionLost] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const activeButton = useRef<HTMLButtonElement>(null)
  const configured = useRef(false)
  const previousCatalog = useRef(new Set<string>())
  const press = useRef<{ timer: ReturnType<typeof setTimeout>; left: number; top: number; ready: boolean } | null>(null)
  const groups = catalog && view !== 'desktop' ? conversationGroups(catalog, view) : []
  const selected = catalog && view !== 'desktop' ? selectedConversation(catalog, view, chosen) : undefined
  const selectedId = selected ? conversationId(selected) : null
  const missingSelection = chosen !== null && !selected && (catalog !== undefined || isAccessDenied(query.error))
  const showing = missingSelection ? 'desktop' : view

  useEffect(() => {
    if (!catalog && !isAccessDenied(query.error)) return
    const identities = new Set([...(catalog?.conversations ?? []), ...(catalog?.archives ?? [])].map(conversationId))
    for (const id of previousCatalog.current) if (!identities.has(id)) removeConversationQueries(client, id, true)
    previousCatalog.current = identities
  }, [catalog, client, query.error])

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
    <header className="inbox-catalog-header">
      <h1 id="inbox-catalog-title" ref={heading} tabIndex={-1}>{titles[showing]}</h1>
      {showing !== 'desktop' && <button className="inbox-home" type="button" aria-label="返回平台桌面" title="返回平台桌面" onClick={() => enter('desktop')}><svg viewBox="0 0 16 16" width="16" height="16" fill="currentColor" shapeRendering="crispEdges" aria-hidden="true"><path transform="rotate(-90 8 8)" d="M7 2h2v1h1v1h1v1h1v1h1v2h-2V7h-1V6H9v8H7V6H6v1H5v1H3V6h1V5h1V4h1V3h1z"/></svg></button>}
    </header>
    {query.isPending && <p role="status">正在读取平台会话…</p>}
    {query.error && <div role="alert"><p>{queryErrorMessage(query.error)}</p>
      <button type="button" disabled={query.isFetching} onClick={() => void runActiveRequest(() => query.refetch())}>重试</button>
    </div>}
    {(missingSelection || selectionLost) && <p role="status">原来的平台会话已不存在，已返回平台桌面。</p>}
    {catalog && showing === 'desktop' && <>
      <div className="inbox-catalog-tiles">
      <p>点击图标进入会话；右键图标打开平台设置。</p>
      <button type="button" aria-expanded={showSpace} onClick={() => setShowSpace(value => !value)}>QQ 空间</button>
      {showSpace && <section aria-label="QQ 空间状态">
        {space.isPending && <p role="status">正在读取 QQ 空间状态…</p>}
        {space.error && <p role="alert">{queryErrorMessage(space.error)}</p>}
        {space.data && <>
          <p>{space.data.enabled ? (space.data.connected ? '已连接' : '等待 QQ 连接') : '未启用'}</p>
          {space.data.browse_cooldown_seconds && <p>浏览冷却 {space.data.browse_cooldown_seconds} 秒</p>}
          {space.data.feeds.map(feed => <article key={feed.feed_id}><strong>{feed.author_name}</strong><p>{feed.content}</p></article>)}
          {space.data.actions.map((action, index) => <p key={`${action.recorded_at}-${index}`}>{action.detail}</p>)}
        </>}
      </section>}
      <button type="button" aria-label="进入 QQ 会话" title="右键配置" aria-description="右键配置" onClick={platformClick}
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
        }}><svg aria-hidden="true" viewBox="0 0 16 16" fill="currentColor" shapeRendering="crispEdges"><path d="M5 1h6v1h2v2h1v5h1v3h-2v2h1v1H9v-1H7v1H2v-1h1v-2H1V9h1V4h1V2h2z"/><path fill="var(--surface,#fff)" d="M5 5h2v2H5zm4 0h2v2H9zm-4 5h6v3H5z"/><path fill="#d17b33" d="M6 8h4v1H6z"/></svg>QQ</button>
      {Boolean(catalog.archives?.length) && <button type="button" onClick={() => enter('archive')}><ShellIcon name="inbox" />未归类历史</button>}
      </div>
    </>}
    {catalog && showing !== 'desktop' && !groups.length && <p role="status">{showing === 'qq' && !catalog.enabled
      ? 'QQ 收件箱未启用。可返回平台桌面，右键 QQ 图标打开平台设置。' : '暂无可查看的消息。'}</p>}
    {showing !== 'desktop' && groups.length > 0 && <div className="inbox-catalog-layout" data-thread-open={threadOpen}>
      <nav id="inbox-catalog-conversations" className="inbox-catalog-list" aria-label="收件箱会话">
        {groups.map(group => <section key={group.title} aria-label={group.title}>
          <h2>{group.title}</h2><ul>{group.entries.map(entry => {
            const id = conversationId(entry)
            const unread = 'unread_count' in entry ? entry.unread_count : 0
            return <li key={id}><button type="button" ref={id === selectedId ? activeButton : undefined}
              aria-pressed={id === selectedId} onClick={() => choose(entry)}>
              <span>{entry.name}</span>{unread > 0 && <span className="inbox-catalog-unread" aria-label={`${unread} 条未读消息`}>
                {unread > 99 ? '99+' : unread}</span>}
            </button></li>
          })}</ul>
        </section>)}
      </nav>
      {selected && <section aria-label={selected.name} className="inbox-catalog-thread" key={selectedId}>
        {readThread(selected, backToList)}
      </section>}
    </div>}
  </section>
}
