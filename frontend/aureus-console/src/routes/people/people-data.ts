import { apiData, jsonPost } from '../../lib/api'

export type Account = [platform: string, accountId: string]

export interface PersonCard {
  person_id: number
  name: string
  accounts: Account[]
  account_count?: number
  platform_count?: number
  is_user: boolean
  is_robot: boolean
  robot_verified: boolean
  robot_source: string | null
  first_seen: string
  special: boolean
  affinity: number | null
  affinity_text: string
  profile_summary: string
}

export interface AccountAddress {
  platform: string
  account_id: string
}

export interface AccountLink extends AccountAddress {
  owner_person_id: number
  owner_name: string
  direction: 'incoming' | 'outgoing'
}

type ProfileVersion = { id: number; summary: string; recorded_at: string }
export type ProfileReviewAction = 'adopt' | 'ignore' | 'rollback'

export interface PersonDetail extends PersonCard {
  profile_refresh?: { pending?: boolean; current?: ProfileVersion & { can_rollback: boolean }; draft?: ProfileVersion } | null
  profile_sections: string[]
  profile_platforms?: { platform: string; summary: string }[]
  clues: string[]
  links: AccountLink[]
}

export const peopleGroups = [
  ['special', '特别关心'], ['robots', '机器人'], ['others', '其他用户'],
] as const

type PeopleGroup = typeof peopleGroups[number][0]

export type PeopleOverview = Record<PeopleGroup, PersonCard[]> & {
  enabled: boolean
  can_change_special?: boolean
}

export const accountWidth = { platform: 64, accountId: 200 } as const

export const peopleKeys = {
  root: ['people'],
  overview: ['people', 'overview'],
  detail: (id: number) => ['people', 'detail', id] as const,
  search: ['people-search'],
} as const

export function filterPeople(cards: PersonCard[], search: string) {
  const needle = search.trim().toLocaleLowerCase()
  return cards.filter(card => [card.name, ...card.accounts.flat()].join(' ').toLocaleLowerCase().includes(needle))
}

export function canEditPeople(overview: PeopleOverview) {
  return overview.enabled && overview.can_change_special === true
}

export function personActions(person: PersonCard, editing: boolean) {
  return {
    link: editing && !person.is_user,
    special: editing && !person.is_user && !person.is_robot,
    robot: editing && !person.is_user,
  }
}

export function accountKey(account: AccountAddress) {
  return JSON.stringify([account.platform, account.account_id])
}

export function linkCounts(links: AccountLink[]) {
  const counts = new Map<string, number>()
  for (const link of links) {
    const key = accountKey(link)
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  return counts
}

export function readPeople(signal?: AbortSignal) {
  return apiData<PeopleOverview>('/api/people/overview', { signal })
}

export function readPerson(id: number, signal?: AbortSignal) {
  return apiData<PersonDetail>(`/api/people/${id}`, { signal })
}

export type PeopleChange =
  | { kind: 'link'; personId: number; address: AccountAddress }
  | { kind: 'unlink'; personId: number; address: AccountAddress }
  | { kind: 'special'; personId: number; special: boolean }
  | { kind: 'robot'; personId: number; robot: boolean; verified: boolean }
  | { kind: 'register'; address: AccountAddress }
  | { kind: 'profile-refresh'; personId: number; version: number; action: ProfileReviewAction }

export interface ChangeReceipt {
  changed: boolean
  reason?: string
}

export function changePerson(change: PeopleChange) {
  if (change.kind === 'register' || change.kind === 'link' || change.kind === 'unlink') {
    const address = { platform: change.address.platform.trim(), account_id: change.address.account_id.trim() }
    if (!address.platform || !address.account_id) throw new Error('请填写平台和账号。')
    if (change.kind === 'register') {
      return apiData<ChangeReceipt>('/api/people/robots', jsonPost({ ...address, verified: true }))
    }
    const path = `/api/people/${change.personId}/links`
    return change.kind === 'link' ? apiData<ChangeReceipt>(path, jsonPost(address))
      : apiData<ChangeReceipt>(`${path}?${new URLSearchParams(address)}`, { method: 'DELETE' })
  }
  if (change.kind === 'profile-refresh') {
    return apiData<ChangeReceipt>(
      `/api/people/${change.personId}/profile-refresh/${change.version}/${change.action}`, { method: 'POST' },
    )
  }
  const path = `/api/people/${change.personId}/${change.kind}`
  return apiData<ChangeReceipt>(path, jsonPost(change.kind === 'special' ? { special: change.special }
    : { robot: change.robot, verified: change.verified }))
}
