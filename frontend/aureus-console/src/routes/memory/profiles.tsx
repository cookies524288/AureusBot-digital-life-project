import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { LoadingDots, Badge, Checkbox, FixedToolbar, IconButton, RegionFeedback, SearchField, SearchForm, Stack, Text, Timestamp } from '../../ui'
import { PreviewCard, PreviewList } from '../../ui/PreviewCard'
import { usePageQuery } from '../../lib/pagination'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { useReadingPosition } from '../../ui/reading'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { EmptyState } from '../../ui/EmptyState'
import { Pager } from '../../ui/Pager'
import { MemoryPanel } from './memory-page'
import { ProfileEditor } from './profile-editor'
import { browseProfiles, profilePageSize, profileQueryKey, profileTime, profileTitle, readableProfile, type ProfileEntry } from './profile-data'

export { PROFILE_MAINTENANCE_PATH } from './paths'

export default function ProfileMaintenanceView({ focusSearch = true }: { focusSearch?: boolean }) {
  const client = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState('')
  const [selection, setSelection] = useState({ search: '', includeVersions: true, page: 0 })
  const [editing, setEditing] = useState<ProfileEntry>()
  const queryKey = [...profileQueryKey, selection] as const
  const { query: result, page: shownPage } = usePageQuery({ queryKey, queryFn: ({ signal }) => browseProfiles(selection, signal) })
  const denied = result.error instanceof ApiError && [401, 403, 404, 503].includes(result.error.status)
  useReadingPosition(list, denied ? undefined : JSON.stringify(queryKey))
  const loading = result.isPending || result.isPlaceholderData
  const data = denied ? undefined : result.data
  const pages = Math.ceil((data?.total ?? 0) / profilePageSize)
  useEffect(() => {
    if (focusSearch && input.current) return focusAfterRouteEntrance(input.current)
  }, [focusSearch])
  useEffect(() => {
    if (!denied) return
    setEditing(undefined)
    const active = client.getQueryCache().find({ queryKey, exact: true })
    client.removeQueries({ queryKey: profileQueryKey, predicate: query => query !== active })
    active?.setState({ data: undefined, dataUpdatedAt: 0 })
  }, [client, denied, result.error])

  useEffect(() => {
    if (data && !data.enabled) setEditing(undefined)
  }, [data])

  function select(search: string, includeVersions: boolean, page: number) {
    setEditing(undefined)
    const next = { search: search.trim(), includeVersions, page }
    if (next.search === selection.search && next.includeVersions === selection.includeVersions && next.page === selection.page) {
      void result.refetch()
    } else setSelection(next)
  }

  const toolbar = <Stack gap="xs">
    <SearchForm label="筛选人物画像" onSubmit={() => select(draft, selection.includeVersions, 0)}>
      <SearchField ref={input} value={draft} maxLength={200} aria-label="搜索人物画像"
        placeholder="搜索名称、群名片或人物 ID" onChange={event => setDraft(event.currentTarget.value)} />
      <IconButton type="submit" variant="primary" icon="search" label="查询人物画像" />
      <Checkbox label="显示最近三份画像" checked={selection.includeVersions} onCheckedChange={checked => select(draft, checked, 0)} />
    </SearchForm>
    <RegionFeedback compact operation="人物画像" announcement={result.error ? 'alert' : 'status'}
      phase={result.error ? data ? 'stale' : 'error' : loading ? 'pending' : 'idle'}
      message={result.error?.message ?? (result.isPlaceholderData ? <LoadingDots inline label="正在读取人物画像…" /> : '')}
      action={result.error ? { label: '重新读取', pending: result.isFetching, onClick: () => void result.refetch() } : undefined} />
  </Stack>
  const paging = (result.isPending || (data?.enabled && pages > 0)) && <Pager unknownPages={result.isPending} jumpLabel="人物画像分页" page={shownPage + 1} disabled={result.isPlaceholderData}
    totalPages={pages} hasPrev={shownPage > 0} hasNext={data?.next_offset != null}
    onPageChange={page => select(selection.search, selection.includeVersions, page - 1)} />
  return <MemoryPanel title="维护人物画像">
    <FixedToolbar label="人物画像结果" toolbar={toolbar} fill bodyRef={list} busy={result.isFetching} footer={paging}>
      {result.isPending && <LoadingDots label="正在读取人物画像…" />}
      {data && !data.enabled && <Text>人物资料当前关闭。</Text>}
      {data?.enabled && !data.items.length && <EmptyState title={selection.search ? '没有符合条件的人物画像' : '还没有人物画像'} />}
      {data?.enabled && !!data.items.length && <PreviewList cards label="人物画像">
        {data.items.map(item => <ProfileCard key={item.entry_type === 'profile' ? `profile-${item.id}` : `person-${item.person_id}`}
          item={item} disabled={result.isPlaceholderData} onOpen={() => setEditing(item)} />)}
      </PreviewList>}
    </FixedToolbar>
    {data?.enabled && editing && <ProfileEditor item={editing} close={() => setEditing(undefined)}
      changed={() => {
        void client.invalidateQueries({ queryKey: profileQueryKey })
        void client.invalidateQueries({ queryKey: queryKeys.people, refetchType: 'none' })
      }} />}
  </MemoryPanel>
}

function ProfileCard({ item, onOpen, disabled }: { disabled: boolean; item: ProfileEntry; onOpen: () => void }) {
  const title = profileTitle(item)
  if (item.entry_type === 'person') return <PreviewCard disabled={disabled} title={title} aria-haspopup="dialog" onOpen={onOpen}
    badges={<Badge data-type="person">暂无画像</Badge>}
    details={item.first_seen && <Timestamp value={item.first_seen} label={profileTime(item.first_seen)} />} />

  const profile = item.record
  const card = profile.group_cardname ?? profile.original?.group_cardname
  const version = profile.profile_version == null ? '暂无版本' : `v${profile.profile_version}`
  return <PreviewCard disabled={disabled} title={title} label={title + ' ' + version} aria-haspopup="dialog" onOpen={onOpen}
    badges={<>
      <Badge tone="accent" data-type="profile">画像</Badge>
      {item.pending_reason && <Badge tone="warn">待关联</Badge>}
    </>}
    body={profile.summary || profile.impression || '暂无画像正文'}
    details={<>
      <Badge truncate>{version}</Badge>
      {card != null && card !== '' && <Badge truncate>群名片 {readableProfile(card)}</Badge>}
      {profile.occurred_at != null && <Badge truncate>更新 {profileTime(profile.occurred_at)}</Badge>}
    </>} />
}
