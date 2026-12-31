import { LoadingDots, CardHeading, ConversationPage, IconButton, Panel, RecordList, RegionFeedback, Stack, Text,
  Timestamp } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { runActiveRequest } from '../../lib/wait'
import { catalogOptions, conversationGroups, conversationId, isAccessDenied, queryErrorMessage, removeConversationQueries, selectedConversation } from './inbox-data'
import type { ConversationEntry, InboxView } from './inbox-data'
import { inboxTime } from './inbox-display'
import { InboxAvatar, inboxMediaSession } from './inbox-media'
import { qzoneStatusOptions, QzoneStatusPanel } from './qzone-status'
import { SessionSettingsDialog } from './session-settings'
import { TemporaryConversationBadge } from './temporary-conversation-badge'
import { QQMark } from '../../ui/icons/marks'
import { DirectoryItem, DesktopIcon, ShortcutGrid, ThreadLayout } from '../../ui/threads'

const titles = { desktop: '平台桌面', qq: 'QQ 会话', archive: '未归类历史' } as const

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

  const [view, setView] = useState<InboxView>('desktop')
  const [chosen, setChosen] = useState<string | null>(null)
  const [threadOpen, setThreadOpen] = useState(false)
  const [selectionLost, setSelectionLost] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const activeButton = useRef<HTMLButtonElement>(null)
  const previousCatalog = useRef(new Map<string, ConversationEntry>())
  const groups = catalog && view !== 'desktop' ? conversationGroups(catalog, view) : []
  const selected = catalog && view !== 'desktop' ? selectedConversation(catalog, view, chosen) : undefined
  const selectedId = selected ? conversationId(selected) : null
  const missingSelection = chosen !== null && !selected && (catalog !== undefined || isAccessDenied(query.error))
  const showing = missingSelection ? 'desktop' : view
  const space = useQuery({ ...qzoneStatusOptions, enabled: showSpace && showing === 'desktop' && !!catalog })

  useEffect(() => { if (isAccessDenied(query.error)) media.clear() }, [media, query.error])
  useEffect(() => { if (!settings) setSettingsId(null) }, [settings])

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

  const problem = query.error ? queryErrorMessage(query.error) : undefined
  const lost = missingSelection || selectionLost
  return <ConversationPage mode="workspace" title={titles[showing]} headingId="inbox-catalog-title" headingRef={heading}
    actions={<>
      <RegionFeedback compact operation="平台会话" announcement={problem ? 'alert' : 'status'}
        phase={problem ? 'error' : query.isPending ? 'pending' : lost ? 'stale' : 'idle'}
        message={problem ? '读取失败' : lost ? '会话已移除' : undefined}
        detail={problem ?? (lost ? '原来的平台会话已不存在，已返回平台桌面。' : undefined)}
        action={problem ? { label: '重试', pending: query.isFetching,
          onClick: () => void runActiveRequest(() => query.refetch()) } : undefined} />
      {showing !== 'desktop'
        ? <IconButton icon="home" label="返回平台桌面" onClick={() => enter('desktop')} />
        : !isAccessDenied(query.error) && <IconButton icon="settings" label="QQ 设置" disabled={!catalog} onClick={openPlatformSettings} />}
    </>}
    dialogs={settings && <SessionSettingsDialog key={settingsId} open conversation={settings.key}
      title={'会话设置（' + settings.name + '）'} onOpenChange={() => setSettingsId(null)} />}>
    {query.isPending && <LoadingDots label="正在读取平台会话…" />}
    {catalog && showing === 'desktop' && <>
      <ShortcutGrid layoutKey="aureus.inbox.desktop.v1">
        <DesktopIcon name="qq" label="进入 QQ 会话" hint="右键或长按打开平台设置" onOpen={() => enter('qq')}
          onAlternate={openPlatformSettings}><QQMark />QQ</DesktopIcon>
        <DesktopIcon name="qzone" label="QQ 空间" expanded={showSpace} onOpen={() => setShowSpace(value => !value)}>
          <Icon name="star" />QQ 空间
        </DesktopIcon>
        {Boolean(catalog.archives?.length) && <DesktopIcon name="archive" label="未归类历史"
          onOpen={() => enter('archive')}><Icon name="archive" />未归类历史</DesktopIcon>}
      </ShortcutGrid>
      {showSpace && <Panel role="region" aria-label="QQ 空间状态">
        <CardHeading level={2} title="QQ 空间状态" />
        {space.isPending && <LoadingDots label="正在读取 QQ 空间状态…" />}
        {space.error && <Text role="alert">{queryErrorMessage(space.error)}</Text>}
        {space.data && !space.error && <QzoneStatusPanel status={space.data} />}
      </Panel>}
    </>}
    {catalog && showing !== 'desktop' && !groups.length && <Text role="status">{showing === 'qq' && !catalog.enabled
      ? 'QQ 收件箱未启用，请返回平台桌面打开 QQ 设置。' : '暂无可查看的消息。'}</Text>}
    {showing !== 'desktop' && groups.length > 0 && <ThreadLayout active={selected?.name} showThread={threadOpen}
      wheelSwitch={showing !== 'qq'}
      label="收件箱会话" directory={groups.map(group => <Stack key={group.title} gap="xs" role="region" aria-label={group.title}>
        <CardHeading level={2} title={group.title} />
        <RecordList label={group.title} layout="entries">{group.entries.map(entry => {
          const id = conversationId(entry)
          const conversation = 'key' in entry ? entry : undefined
          const time = conversation ? inboxTime(conversation.last_timestamp) : ''
          return <DirectoryItem key={id} selected={id === selectedId} ref={id === selectedId ? activeButton : undefined}
            name={entry.name} preview={conversation?.last_message_preview ?? undefined} onSelect={() => choose(entry)}
            avatar={<InboxAvatar entry={entry} name={entry.name} />}
            time={time && conversation?.last_timestamp && <Timestamp value={conversation.last_timestamp} label={time} />}
            badge={<TemporaryConversationBadge entry={entry} />} unread={conversation?.unread_count}
            actions={conversation && <IconButton icon="settings" variant="ghost" circular aria-haspopup="dialog"
              label={'打开「' + entry.name + '」会话设置'} title="会话设置" onClick={() => setSettingsId(id)} />} />
        })}</RecordList>
      </Stack>)}>
      {selected && readThread(selected, backToList)}
    </ThreadLayout>}
  </ConversationPage>
}
