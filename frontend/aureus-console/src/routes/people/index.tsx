import { CollectionFeedback, CollectionNotice } from '../../ui/Collection'
import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useRouterState } from '@tanstack/react-router'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { LoadingDots, Destination, Dialog, EmptyState, FixedToolbar, IconButton, Inline, Pager, ResourcePage,
  SearchField, Select, Stack, Tabs, Text } from '../../ui'
import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { queryKeys } from '../../lib/query'
import { beginActiveRequest, runActiveRequest } from '../../lib/wait'
import { dismissNotices, pushToast } from '../../notices/toast'
import { PROFILE_MAINTENANCE_PATH } from '../memory/paths'
import { AccountForm, PersonEditor, PeopleCard } from './people-view'
import { canEditPeople, changePerson, filterPeople, peopleGroups, peopleKeys, readPeople, readPerson,
  type PeopleChange } from './people-data'
import { PreviewList } from '../../ui/PreviewCard'
import { useReadingPosition } from '../../ui/reading'

const SAMPLE_INTERVAL_MS = 15_000
const searchKey = [...queryKeys.people, 'search'] as const

type Selection = { kind: 'person'; personId: number } | { kind: 'register' }

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

function denied(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403)
}

function PeopleEditor({ selection, editing, close }: {
  selection: Selection; editing: boolean; close: () => void;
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
        pushToast(receipt.reason ?? '已保存。', 'ok', 'people')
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
  // A retry with no cached record clears the query error while it is pending.
  const showRetry = detail.isError || (detail.isPending && detail.errorUpdateCount > 0)
  const feedback = <CollectionFeedback change={{
    operation: '保存人物', phase: error ? 'error' : pending ? 'pending' : 'idle', message: error,
  }} read={{
    operation: '人物详情', phase: detail.error ? 'error' : detail.isPending ? 'pending' : 'idle',
    message: detail.error ? errorText(detail.error) : undefined,
    action: showRetry ? { label: '重试', onClick: retry, pending: detail.isFetching } : undefined,
  }} />
  const title = selection.kind === 'register' ? '登记并锁定机器人' : person?.name ?? '人物详情'
  return <Dialog open title={title} bodyLabel={title} onOpenChange={close}
    headerAction={<>
      {person && feedback}
      <IconButton icon="close" label="关闭人物详情" onClick={close} />
    </>}>
    <Stack>
      {!person && feedback}
      {detail.isPending && !showRetry && personId !== null && <LoadingDots label="正在读取人物详情…" />}
      {selection.kind === 'register' ? editing && <>
        <Text>登记后锁定标记、移出特别关心并停止主动联系。解除后须手动加回特别关心。</Text>
        <AccountForm action="register" defaultPlatform="qq" disabled={pending}
          onAddress={address => save({ kind: 'register', address })} />
      </> : person && <>
        <PersonEditor person={person} editing={editing && !detail.isError} pending={pending || detail.isFetching} save={save} />
        <Destination to={PROFILE_MAINTENANCE_PATH}>查看长期记忆</Destination>
      </>}
    </Stack>
  </Dialog>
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
  const overview = useQuery({ queryKey: peopleKeys.overview, queryFn: ({ signal }) => readPeople(signal),
    staleTime: SAMPLE_INTERVAL_MS, refetchInterval: query => denied(query.state.error) ? false : SAMPLE_INTERVAL_MS })
  const accessDenied = denied(overview.error)
  const data = accessDenied ? undefined : overview.data
  const list = useRef<HTMLDivElement>(null)
  const [initialGroup, setInitialGroup] = useState<typeof peopleGroups[number][0]>()
  const populated = peopleGroups.find(([id]) => data?.[id].length)?.[0]
  // Choose a populated default once. Polling can add people to an earlier tab.
  useLayoutEffect(() => {
    if (!data?.enabled) setInitialGroup(undefined)
    else if (!initialGroup && populated) setInitialGroup(populated)
  }, [data?.enabled, initialGroup, populated])
  const group = peopleGroups.find(([id]) => id === tabValue)?.[0]
    ?? initialGroup ?? populated ?? peopleGroups[0][0]
  const editing = data !== undefined && canEditPeople(data)
  const close = () => setSelection(null)

  useEffect(() => () => dismissNotices('people'), [])
  useEffect(() => {
    if (!denied(overview.error)) return
    setSelection(null)
    dismissNotices('people')
    client.removeQueries({ queryKey: ['people', 'detail'] })
  }, [client, overview.error])

  useLayoutEffect(() => setPage(1), [group, search])
  const cards = data ? filterPeople(data[group], search) : []
  const totalPages = Math.max(1, Math.ceil(cards.length / pageSize))
  const currentPage = Math.min(page, totalPages)
  useReadingPosition(list, data?.enabled ? 'people:' + group : undefined)
  useLayoutEffect(() => {
    if (list.current) list.current.scrollTop = 0
  }, [search, currentPage, pageSize])
  useEffect(() => setPage(value => Math.min(value, totalPages)), [totalPages])
  const refresh = () => { void runActiveRequest(() => overview.refetch()) }
  return <ResourcePage workbench title="人际" headingId="people-heading"
    actions={<Inline gap="sm">
      <SearchField aria-label="搜索人物或账号" placeholder="搜索人物或账号"
        value={searchDraft} onChange={event => client.setQueryData(searchKey, event.target.value)} />
      <IconButton icon="refresh" label="刷新人物列表" aria-disabled={overview.isFetching}
        onClick={overview.isFetching ? undefined : refresh} />
      <IconButton icon="robot" label="登记并锁定机器人" type="button" aria-haspopup="dialog" inert={accessDenied || Boolean(data && !editing)}
        disabled={!editing}
        onClick={editing ? () => setSelection({ kind: 'register' }) : undefined} />
    </Inline>}
    feedback={<CollectionNotice operation="人物概览" phase={overview.error ? 'error' : 'idle'}
      message={overview.error ? errorText(overview.error) : undefined} />}
    panel={data && !data.enabled ? <Text>人物资料当前关闭。</Text> : !accessDenied && <Tabs data-fill data-counted aria-label="人物分类" value={group} onValueChange={value => {
      void navigate({ to: '/people', search: (previous: Record<string, unknown>) => ({ ...previous, peopleTab: value }) })
    }}
    footer={<Inline justify="between" gap="sm">
      <Select aria-label="每页条数" value={pageSize} onChange={event => {
        setPageSize(Number(event.target.value)); setPage(1)
      }} options={[12, 24, 48].map(size => ({ value: String(size), label: `每页 ${size} 位` }))} />
      <Pager page={currentPage} unknownPages={!data} totalPages={totalPages} onPageChange={setPage} jumpLabel="跳转人物页码" />
    </Inline>}
    items={peopleGroups.map(([id, heading]) => ({ id,
      label: `${heading} · ${data ? filterPeople(data[id], search).length : '—'}`,
      content: id === group ? <FixedToolbar fill toolbar={null} label={heading} bodyRef={list} busy={overview.isFetching}>
        {overview.isPending ? <LoadingDots label="正在读取人物概览…" /> : cards.length ? <PreviewList label={heading} cards>{cards.slice((currentPage - 1) * pageSize, currentPage * pageSize).map(card =>
          <PeopleCard key={card.person_id} card={card} open={() => setSelection({ kind: 'person', personId: card.person_id })} />)}</PreviewList>
          : data && <EmptyState title="没有符合条件的人物。" />}
      </FixedToolbar> : null,
    }))} />}
    dialogs={data?.enabled && selection && (selection.kind !== 'register' || editing) && <PeopleEditor
      key={selection.kind === 'register' ? 'register' : selection.personId} selection={selection}
      editing={editing} close={close} />}
  />
}
