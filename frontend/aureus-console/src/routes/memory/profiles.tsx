import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'

import { ApiError } from '../../lib/api'
import { useInitialReadWait } from '../../lib/wait'
import { ProfileEditor } from './profile-editor'
import { GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, TEXT_MEMORY_PATH } from './paths'
import { browseProfiles, profilePageSize, profileQueryKey, profileTime, profileTitle, readableProfile, type ProfileEntry } from './profile-data'
import './profiles.css'

export { PROFILE_MAINTENANCE_PATH } from './paths'

export default function ProfileMaintenanceView({ focusSearch = true }: { focusSearch?: boolean }) {
  const client = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState('')
  const [jump, setJump] = useState('')
  const [selection, setSelection] = useState({ search: '', includeVersions: false, page: 0 })
  const [editing, setEditing] = useState<ProfileEntry>()
  const queryKey = [...profileQueryKey, selection] as const
  const result = useQuery({ queryKey, queryFn: ({ signal }) => browseProfiles(selection, signal) })
  const denied = result.error instanceof ApiError && [401, 403].includes(result.error.status)
  const data = denied ? undefined : result.data
  const pages = Math.ceil((data?.total ?? 0) / profilePageSize)
  useInitialReadWait(result.isFetching, data !== undefined)
  useEffect(() => { if (focusSearch) input.current?.focus() }, [focusSearch])
  useEffect(() => {
    if (!denied) return
    setEditing(undefined)
    const active = client.getQueryCache().find({ queryKey, exact: true })
    client.removeQueries({ queryKey: profileQueryKey, predicate: query => query !== active })
  }, [client, denied, result.error])

  function select(search: string, includeVersions: boolean, page: number) {
    setEditing(undefined)
    setJump('')
    if (list.current) list.current.scrollTop = 0
    const next = { search: search.trim(), includeVersions, page }
    if (next.search === selection.search && next.includeVersions === selection.includeVersions && next.page === selection.page) {
      void result.refetch()
    } else setSelection(next)
  }

  return <section className="console-profiles" aria-labelledby="console-profiles-title">
    <header className="console-profiles-head"><h1 id="console-profiles-title">维护人物画像</h1></header>
    <nav className="console-profiles-workbench" aria-label="长期记忆工作台">
      <Link preload={false} to={MEMORY_HOME_PATH} className="current">记忆查询</Link>
      <Link preload={false} to={PICTURE_MEMORY_PATH}>图片记忆</Link>
      <Link preload={false} to={MEMORY_FLOW_PATH}>记忆流</Link>
      <Link preload={false} to={MEMORY_TRANSFER_PATH}>导入导出</Link>
      <div role="group" aria-label="记忆维护"><Link preload={false} to={MEMORY_INSPECTION_PATH}>记忆检修</Link>
        <Link preload={false} to={MEMORY_OPERATIONS_PATH}>记忆移除</Link></div>
    </nav>
    <nav className="console-profiles-subnav" aria-label="查询内容">
      <Link preload={false} to={TEXT_MEMORY_PATH}>文字记录</Link>
      <span aria-current="page" className="current">人物画像</span>
      <Link preload={false} to={GRAPH_MEMORY_PATH}>关系图</Link>
    </nav>
    <form className="console-profile-controls console-profile-filter" onSubmit={event => {
      event.preventDefault()
      select(draft, selection.includeVersions, 0)
    }}>
      <input ref={input} value={draft} type="search" maxLength={200} aria-label="搜索人物画像"
        placeholder="搜索名称、群名片或人物 ID" onChange={event => setDraft(event.currentTarget.value)} />
      <label><input type="checkbox" checked={selection.includeVersions} onChange={event => {
        select(draft, event.currentTarget.checked, 0)
      }} />显示历史版本</label>
      <button type="submit" className="console-primary">搜索</button>
    </form>
    {result.isPending && <p role="status">正在读取人物画像…</p>}
    {result.error && <div role="alert"><p>{result.error.message}</p>
      <button type="button" onClick={() => void result.refetch()}>重新读取</button></div>}
    {data && !data.enabled && <p>人物资料当前关闭。</p>}
    {data?.enabled && !data.items.length && <p>{selection.search ? '没有符合条件的人物画像，试试清空搜索。'
      : '还没有人物画像。人物在聊天中出现并被整理后会显示在这里。'}</p>}
    <div ref={list} className="console-profile-list" aria-label="人物画像结果" aria-busy={result.isFetching}>
      {data?.items.map(item => {
        const profile = item.entry_type === 'profile' ? item.record : undefined
        const card = profile?.group_cardname ?? profile?.original?.group_cardname
        return <article key={item.entry_type === 'profile' ? `profile-${item.id}` : `person-${item.person_id}`}>
          <div className="console-profile-actions">
            <span className="console-profile-type" data-type={item.entry_type}>{profile ? '画像' : '人物'}</span>
            <button type="button" onClick={() => setEditing(item)}>{profileTitle(item)}</button>
            {item.entry_type === 'person' ? <span>暂无画像</span> : item.pending_reason && <span>待关联</span>}
          </div>
          <p>{profile ? profile.summary || profile.impression || '暂无画像正文' : '人物档案已建立，画像会在聊天整理后出现。'}</p>
          <small>{item.entry_type === 'person' ? <><span className="console-profile-tag">人物档案</span>{item.first_seen && <time dateTime={item.first_seen}>{profileTime(item.first_seen)}</time>}</> : <>
            <span className="console-profile-tag">{profile?.profile_version == null ? '版本暂无' : `v${profile.profile_version}`}</span><span>更新 {profileTime(profile?.occurred_at)}</span>
            {card != null && card !== '' && <span className="console-profile-tag">群名片 {readableProfile(card)}</span>}
          </>}</small>
        </article>
      })}
    </div>
    {data?.enabled && <form className="console-profile-controls console-profile-pagination" aria-label="人物画像分页" onSubmit={event => {
      event.preventDefault()
      if (/^\d+$/.test(jump.trim()) && Number(jump) >= 1 && Number(jump) <= pages) {
        select(selection.search, selection.includeVersions, Number(jump) - 1)
      }
    }}>
      <button type="button" disabled={selection.page === 0} onClick={() => select(selection.search, selection.includeVersions, selection.page - 1)}>上一页</button>
      <span role="status">第 {pages ? selection.page + 1 : 0} / {pages} 页</span>
      <input type="text" inputMode="numeric" enterKeyHint="go" pattern="[0-9]+" aria-label="跳转页码（输入后按回车）"
        placeholder="跳页" disabled={pages <= 1} value={jump} onChange={event => {
          const field = event.currentTarget
          const value = field.value
          field.setCustomValidity(value && (Number(value) < 1 || Number(value) > pages) ? `请输入 1 到 ${pages} 之间的页码。` : '')
          setJump(value)
        }} />
      <button type="button" disabled={data.next_offset === null} onClick={() => select(selection.search, selection.includeVersions, selection.page + 1)}>下一页</button>
    </form>}
    {!denied && editing && <ProfileEditor item={editing} close={() => setEditing(undefined)}
      changed={() => { void client.invalidateQueries({ queryKey: profileQueryKey }) }} />}
  </section>
}
