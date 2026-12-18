import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { Button, IconButton, Inline, Input, ScrollEdge, SearchField } from '../../ui'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { useInitialReadWait } from '../../lib/wait'
import { EmptyState } from '../../ui/EmptyState'
import { Pager } from '../../ui/Pager'
import { MemoryPageHeader } from './memory-page'
import { ProfileEditor } from './profile-editor'
import { browseProfiles, profilePageSize, profileQueryKey, profileTime, profileTitle, readableProfile, type ProfileEntry } from './profile-data'
import './profiles.css'

export { PROFILE_MAINTENANCE_PATH } from './paths'

export default function ProfileMaintenanceView({ focusSearch = true }: { focusSearch?: boolean }) {
  const client = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState('')
  const [selection, setSelection] = useState({ search: '', includeVersions: true, page: 0 })
  const [editing, setEditing] = useState<ProfileEntry>()
  const queryKey = [...profileQueryKey, selection] as const
  const result = useQuery({ queryKey, queryFn: ({ signal }) => browseProfiles(selection, signal) })
  const denied = result.error instanceof ApiError && [401, 403].includes(result.error.status)
  const data = denied ? undefined : result.data
  const pages = Math.ceil((data?.total ?? 0) / profilePageSize)
  useInitialReadWait(result.isFetching, data !== undefined)
  useEffect(() => {
    if (focusSearch && input.current) return focusAfterRouteEntrance(input.current)
  }, [focusSearch])
  useEffect(() => {
    if (!denied) return
    setEditing(undefined)
    const active = client.getQueryCache().find({ queryKey, exact: true })
    client.removeQueries({ queryKey: profileQueryKey, predicate: query => query !== active })
  }, [client, denied, result.error])

  function select(search: string, includeVersions: boolean, page: number) {
    setEditing(undefined)
    if (list.current) list.current.scrollTop = 0
    const next = { search: search.trim(), includeVersions, page }
    if (next.search === selection.search && next.includeVersions === selection.includeVersions && next.page === selection.page) {
      void result.refetch()
    } else setSelection(next)
  }

  return <section className="console-profiles" aria-label="维护人物画像">
    <MemoryPageHeader current="text" subtitle="维护人物画像" subnav="profiles" />
    <form className="console-profile-controls console-profile-filter" onSubmit={event => {
      event.preventDefault()
      select(draft, selection.includeVersions, 0)
    }}>
      <SearchField className="memory-search" ref={input} value={draft} maxLength={200} aria-label="搜索人物画像"
        placeholder="搜索名称、群名片或人物 ID" onChange={event => setDraft(event.currentTarget.value)} />
      <label><Input type="checkbox" checked={selection.includeVersions} onChange={event => {
        select(draft, event.currentTarget.checked, 0)
      }} />显示最近三份画像</label>
      <IconButton type="submit" variant="primary" icon="search" label="查询人物画像" />
    </form>
    {result.isPending && <p role="status">正在读取人物画像…</p>}
    {result.error && <div role="alert"><p>{result.error.message}</p>
      <Button type="button" onClick={() => void result.refetch()}>重新读取</Button></div>}
    {data && !data.enabled && <p>人物资料当前关闭。</p>}
    {data?.enabled && !data.items.length && <EmptyState
      title={selection.search ? '没有符合条件的人物画像' : '还没有人物画像'}
      description={selection.search ? '试试清空搜索。' : '人物在聊天中出现并被整理后会显示在这里。'}
    />}
    <ScrollEdge className="console-profile-viewport"><div ref={list} className="console-profile-list" aria-label="人物画像结果" aria-busy={result.isFetching}>
      {data?.items.map(item => {
        const profile = item.entry_type === 'profile' ? item.record : undefined
        const card = profile?.group_cardname ?? profile?.original?.group_cardname
        return <article className="ui-card" key={item.entry_type === 'profile' ? `profile-${item.id}` : `person-${item.person_id}`}>
          <Inline className="console-profile-actions">
            <span className="console-profile-type" data-type={item.entry_type}>{profile ? '画像' : '人物'}</span>
            <button className="ui-nav-item" type="button" onClick={() => setEditing(item)}>{profileTitle(item)}</button>
            {item.entry_type === 'person' ? <span>暂无画像</span> : item.pending_reason && <span>待关联</span>}
          </Inline>
          <p>{profile ? profile.summary || profile.impression || '暂无画像正文' : '人物档案已建立，画像会在聊天整理后出现。'}</p>
          <small>{item.entry_type === 'person' ? <><span className="console-profile-tag">人物档案</span>{item.first_seen && <time dateTime={item.first_seen}>{profileTime(item.first_seen)}</time>}</> : <>
            <span className="console-profile-tag">{profile?.profile_version == null ? '版本暂无' : `v${profile.profile_version}`}</span><span>更新 {profileTime(profile?.occurred_at)}</span>
            {card != null && card !== '' && <span className="console-profile-tag">群名片 {readableProfile(card)}</span>}
          </>}</small>
        </article>
      })}
    </div></ScrollEdge>
    {data?.enabled && pages > 0 && <Pager
      jumpLabel="人物画像分页"
      className="console-profile-pagination"
      page={selection.page + 1}
      totalPages={pages}
      hasPrev={selection.page > 0}
      hasNext={data.next_offset !== null}
      onPageChange={page => select(selection.search, selection.includeVersions, page - 1)}
    />}
    {!denied && editing && <ProfileEditor item={editing} close={() => setEditing(undefined)}
      changed={() => {
        void client.invalidateQueries({ queryKey: profileQueryKey })
        void client.invalidateQueries({ queryKey: queryKeys.people, refetchType: 'none' })
      }} />}
  </section>
}
