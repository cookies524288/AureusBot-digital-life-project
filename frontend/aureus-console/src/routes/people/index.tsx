import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useRouterState } from '@tanstack/react-router'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { Button, IconButton, Dialog, EmptyState, Field, NoticeSurface, PageHeader, Pager, ScrollEdge, SearchField, Select, Tabs } from '../../ui'
import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { queryKeys } from '../../lib/query'
import { beginActiveRequest, runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { PROFILE_MAINTENANCE_PATH } from '../memory/paths'
import { AccountForm, PersonEditor, PeopleCard } from './people-view'
import { canEditPeople, changePerson, filterPeople, peopleGroups, peopleKeys, readPeople, readPerson,
  type PeopleChange } from './people-data'
import './people.css'

const SAMPLE_INTERVAL_MS = 15_000
const searchKey = [...queryKeys.people, 'search'] as const

type Selection = { kind: 'person'; personId: number } | { kind: 'register' }

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

function denied(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403)
}

function PeopleDialog({ heading, children, close }: { heading: string; children: ReactNode; close: () => void }) {
  return <Dialog open className="people-dialog" title={heading} onOpenChange={close}
    headerAction={<IconButton icon="close" label="关闭人物详情" onClick={close} />}>
    {children}
  </Dialog>
}

function PeopleEditor({ selection, editing, close, onReceipt }: {
  selection: Selection; editing: boolean; close: () => void; onReceipt: (message: string) => void;
}) {
  const client = useQueryClient()
  const personId = selection.kind === 'person' ? selection.personId : null
  const detail = useQuery({ queryKey: personId === null ? ['people-registration'] : peopleKeys.detail(personId),
    queryFn: ({ signal }) => readPerson(personId!, signal), enabled: personId !== null })
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const mounted = useRef(false)
  const inFlight = useRef(false)
  const finishSaveWait = useRef<(() => void) | undefined>(undefined)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; finishSaveWait.current?.() }
  }, [])
  const person = denied(detail.error) ? undefined : detail.data
  useInitialReadWait(detail.isFetching, person !== undefined)

  async function save(change: PeopleChange) {
    if ((!editing && change.kind !== 'profile-refresh') || inFlight.current) return false
    const auth = getAuth()
    const current = () => mounted.current && auth === getAuth()
    inFlight.current = true
    const finish = beginActiveRequest('save')
    finishSaveWait.current = finish
    setPending(true)
    setError('')
    try {
      const receipt = await changePerson(change)
      if (auth !== getAuth()) return false
      if (!receipt.changed) {
        if (current()) setError('关联没有变化。')
        return false
      }
      await client.invalidateQueries({ queryKey: peopleKeys.root, refetchType: 'none' })
      await client.invalidateQueries({ queryKey: queryKeys.profiles, refetchType: 'none' })
      await client.invalidateQueries({ queryKey: queryKeys.overview, refetchType: 'none' })
      if (auth !== getAuth()) return false
      if (current()) {
        onReceipt(receipt.reason ?? '已保存。')
        if (change.kind === 'link' || change.kind === 'unlink' || change.kind === 'profile-refresh') void detail.refetch()
        else close()
      }
      void client.refetchQueries({ queryKey: peopleKeys.overview, type: 'active' })
      return true
    } catch (failure) {
      if (current()) setError(errorText(failure))
      return false
    } finally {
      finish()
      finishSaveWait.current = undefined
      inFlight.current = false
      if (current()) setPending(false)
    }
  }

  const retry = () => { void runActiveRequest(() => detail.refetch()) }
  return <PeopleDialog heading={selection.kind === 'register' ? '登记并锁定机器人' : person?.name ?? '人物详情'} close={close}>
    {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}
    {selection.kind === 'register' ? editing && <>
      <p>登记后锁定标记，阻止系统自动取消。已有的特别关心会移除，主动联系会停止，解除标记后须手动加回特别关心。</p>
      <AccountForm label="确认登记" defaultPlatform="qq" disabled={pending}
      onAddress={address => save({ kind: 'register', address })} /></> : <>
      {detail.error && <NoticeSurface tone="danger">{errorText(detail.error)}
        <Button onClick={retry}>重试</Button></NoticeSurface>}
      {detail.isPending && <p role="status">正在读取人物详情…</p>}
      {person && <>
        <PersonEditor person={person} editing={editing && !detail.isError} pending={pending || detail.isFetching} save={save} />
        <Link to={PROFILE_MAINTENANCE_PATH}>查看长期记忆</Link>
      </>}
    </>}
  </PeopleDialog>
}

export default function PeoplePage() {
  const client = useQueryClient()
  const navigate = useNavigate()
  const tabValue = useRouterState({ select: state => state.location.search as Record<string, unknown> }).peopleTab
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(12)
  const { data: searchDraft = '' } = useQuery<string>({ queryKey: searchKey, queryFn: skipToken, gcTime: Infinity })
  const [search, setSearch] = useState(searchDraft)
  useEffect(() => {
    const timer = setTimeout(() => setSearch(searchDraft), 150)
    return () => clearTimeout(timer)
  }, [searchDraft])
  const [selection, setSelection] = useState<Selection | null>(null)
  const [receipt, setReceipt] = useState('')
  const overview = useQuery({ queryKey: peopleKeys.overview, queryFn: ({ signal }) => readPeople(signal),
    staleTime: SAMPLE_INTERVAL_MS, refetchInterval: query => denied(query.state.error) ? false : SAMPLE_INTERVAL_MS })
  const data = denied(overview.error) ? undefined : overview.data
  const group = peopleGroups.find(([id]) => id === tabValue)?.[0]
    ?? peopleGroups.find(([id]) => data?.[id].length)?.[0]
    ?? peopleGroups[0][0]
  const editing = data !== undefined && canEditPeople(data)
  const close = () => setSelection(null)
  useInitialReadWait(overview.isFetching, data !== undefined)

  useEffect(() => {
    if (!denied(overview.error)) return
    setSelection(null)
    setReceipt('')
    client.removeQueries({ queryKey: ['people', 'detail'] })
  }, [client, overview.error])

  useEffect(() => setPage(1), [group, search])
  const cards = data ? filterPeople(data[group], search) : []
  const totalPages = Math.max(1, Math.ceil(cards.length / pageSize))
  const currentPage = Math.min(page, totalPages)
  useEffect(() => setPage(value => Math.min(value, totalPages)), [totalPages])
  const refresh = () => { void runActiveRequest(() => overview.refetch()) }
  return <section aria-labelledby="people-heading" className="people-page" data-route-ready={data !== undefined ? '' : undefined}>
    <PageHeader headingId="people-heading" title="人际"
      actions={<div className="people-actions">
        <SearchField className="people-search" aria-label="搜索人物或账号" placeholder="搜索人物或账号"
          value={searchDraft} onChange={event => client.setQueryData(searchKey, event.target.value)} />
        <IconButton icon="refresh" label="刷新人物列表" onClick={refresh} disabled={overview.isFetching} />
        {editing && <Button type="button" aria-haspopup="dialog" onClick={() => setSelection({ kind: 'register' })}>登记并锁定机器人</Button>}
      </div>} />
    {receipt && <NoticeSurface tone="ok">{receipt}</NoticeSurface>}
    {overview.error && <NoticeSurface tone="danger">{errorText(overview.error)}</NoticeSurface>}
    {overview.isPending && <p role="status">正在读取人物概览…</p>}
    {data && !data.enabled && <p>人物资料当前关闭。</p>}
    {data?.enabled && <Tabs className="people-tabs" aria-label="人物分类" value={group} onValueChange={value => {
      void navigate({ to: '/people', search: (previous: Record<string, unknown>) => ({ ...previous, peopleTab: value }) })
    }} items={peopleGroups.map(([id, heading]) => ({ id,
      label: `${heading} · ${filterPeople(data[id], search).length}`,
      content: id === group ? <section className="people-group" aria-label={heading}>
        {cards.length ? <ScrollEdge fill><ul className="people-directory" key={`${group}-${currentPage}-${search}`}>{cards.slice((currentPage - 1) * pageSize, currentPage * pageSize).map(card =>
          <PeopleCard key={card.person_id} card={card} open={() => setSelection({ kind: 'person', personId: card.person_id })} />)}</ul></ScrollEdge>
          : <EmptyState title="没有符合条件的人物。" description="可切换分类或调整搜索词。" />}
        <div className="people-footer">
          <div className="people-actions"><p>{cards.length} 位人物</p><Field label="每页条数"><Select value={pageSize} onChange={event => {
            setPageSize(Number(event.target.value)); setPage(1)
          }}>{[12, 24, 48].map(size => <option key={size} value={size}>{size} 位</option>)}</Select></Field></div>
          <Pager page={currentPage} totalPages={totalPages} onPageChange={setPage} jumpLabel="跳转人物页码" />
        </div>
      </section> : null,
    }))} />}
    {data?.enabled && selection && (selection.kind !== 'register' || editing) && <PeopleEditor
      key={selection.kind === 'register' ? 'register' : selection.personId} selection={selection}
      editing={editing} close={close} onReceipt={setReceipt} />}
  </section>
}
