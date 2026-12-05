import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { Button, Dialog, EmptyState, Field, NoticeSurface, PageHeader, SearchField } from '../../ui'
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
    headerAction={<Button onClick={close}>关闭</Button>}>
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
  return <PeopleDialog heading={selection.kind === 'register' ? '登记已验证机器人' : person?.name ?? '人物详情'} close={close}>
    {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}
    {selection.kind === 'register' ? editing && <AccountForm label="确认登记" defaultPlatform="qq" disabled={pending}
      onAddress={address => save({ kind: 'register', address })} /> : <>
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
  const editing = data !== undefined && canEditPeople(data)
  const close = () => setSelection(null)
  useInitialReadWait(overview.isFetching, data !== undefined)

  useEffect(() => {
    if (!denied(overview.error)) return
    setSelection(null)
    setReceipt('')
    client.removeQueries({ queryKey: ['people', 'detail'] })
  }, [client, overview.error])

  const refresh = () => { void runActiveRequest(() => overview.refetch()) }
  return <section aria-labelledby="people-heading" className="people-page">
    <PageHeader headingId="people-heading" title="人际" subtitle="查阅人物、平台账号与已确认的关联。"
      actions={<div className="people-actions">
        <Button type="button" onClick={refresh} disabled={overview.isFetching}>刷新</Button>
        {editing && <Button type="button" aria-haspopup="dialog" onClick={() => setSelection({ kind: 'register' })}>登记已验证机器人</Button>}
      </div>} />
    <Field className="people-search" label="搜索人物或账号">
      <SearchField value={searchDraft} onChange={event => client.setQueryData(searchKey, event.target.value)} />
    </Field>
    {receipt && <NoticeSurface tone="ok">{receipt}</NoticeSurface>}
    {overview.error && <NoticeSurface tone="danger">{errorText(overview.error)}</NoticeSurface>}
    {overview.isPending && <p role="status">正在读取人物概览…</p>}
    {data && !data.enabled && <p>人物资料当前关闭。</p>}
    {data?.enabled && <div className="people-groups">{peopleGroups.map(([group, heading]) => {
      const cards = filterPeople(data[group], search)
      return <section className="ui-section people-group" key={group} aria-labelledby={`people-${group}`}>
        <h2 id={`people-${group}`}>{heading}</h2>
        {cards.length ? <ul>{cards.map(card => <PeopleCard key={card.person_id} card={card}
          open={() => setSelection({ kind: 'person', personId: card.person_id })} />)}</ul>
          : <EmptyState title="没有符合条件的人物。" />}
      </section>
    })}</div>}
    {data?.enabled && selection && (selection.kind !== 'register' || editing) && <PeopleEditor
      key={selection.kind === 'register' ? 'register' : selection.personId} selection={selection}
      editing={editing} close={close} onReceipt={setReceipt} />}
  </section>
}
