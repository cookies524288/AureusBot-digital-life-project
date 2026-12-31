import { afterEach, expect, test, vi } from 'vitest'

import { accountKey, canEditPeople, changePerson, filterPeople, linkCounts, peopleGroups, personActions,
  readPeople, readPerson, type PersonCard } from './people-data'

function card(personId: number, name: string, overrides = {}): PersonCard {
  return { person_id: personId, name, accounts: [['qq', `Account${personId}`]], first_seen: '2026-11-30T00:00:00Z',
    is_user: false, is_robot: false, robot_verified: false, robot_source: null, special: false,
    affinity: null, affinity_text: '好感记录未启用', profile_summary: '', ...overrides }
}

afterEach(() => { vi.unstubAllGlobals() })

test('本地搜索沿用名称、平台、账号和服务端分组顺序', () => {
  const cards = [card(4, '访客'), card(2, '合成联系人'), card(7, '其他用户')]
  expect(peopleGroups.map(([group]) => group)).toEqual(['special', 'robots', 'others'])
  expect(filterPeople(cards, ' QQ ').map(person => person.person_id)).toEqual([4, 2, 7])
  expect(filterPeople(cards, 'account2')).toEqual([cards[1]])
  expect(filterPeople(cards, '访客')).toEqual([cards[0]])
  expect(filterPeople(cards, '不存在')).toEqual([])
})

test('维护员不展示编辑；机器人不展示特别关心；未授权禁用全部', () => {
  const overview = { enabled: true, special: [], robots: [], others: [] }
  expect(canEditPeople(overview)).toBe(false)
  expect(canEditPeople({ ...overview, enabled: false, can_change_special: true })).toBe(false)
  expect(canEditPeople({ ...overview, can_change_special: true })).toBe(true)
  const none = { link: false, special: false, robot: false }
  expect(personActions(card(1, '维护员', { is_user: true }), true)).toEqual(none)
  expect(personActions(card(2, '机器人', { is_robot: true }), true)).toEqual({ ...none, link: true, robot: true })
  expect(personActions(card(3, '访客'), true)).toEqual({ link: true, robot: true, special: true })
  expect(personActions(card(3, '访客'), false)).toEqual(none)
})

test('同平台和账号才算重复关联，双方向都计数', () => {
  const qq = { platform: 'qq', account_id: '123' }
  const other = { platform: 'web', account_id: '123' }
  const owner = { owner_person_id: 20, owner_name: '合成联系人' }
  const counts = linkCounts([{ ...qq, ...owner, direction: 'incoming' },
    { ...qq, ...owner, direction: 'outgoing' }, { ...other, ...owner, direction: 'outgoing' }])
  expect(counts.get(accountKey(qq))).toBe(2)
  expect(counts.get(accountKey(other))).toBe(1)
})

test('概览单请求、详情按人读取，均透传取消信号', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ enabled: false, special: [], robots: [], others: [] }))
    .mockResolvedValueOnce(Response.json({ detail: '未找到人物。' }, { status: 404 }))
  vi.stubGlobal('fetch', fetch)
  const controller = new AbortController()
  await expect(readPeople(controller.signal)).resolves.toMatchObject({ enabled: false })
  expect(fetch).toHaveBeenCalledExactlyOnceWith('/api/people/overview', expect.objectContaining({ signal: controller.signal }))
  await expect(readPerson(17, controller.signal)).rejects.toMatchObject({ status: 404, message: '未找到人物。' })
  expect(fetch).toHaveBeenLastCalledWith('/api/people/17', expect.objectContaining({ signal: controller.signal }))
})

test('所有写操作按现有同源方法和字段发送，明确保留拒绝和空变更回执', async () => {
  const fetch = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ changed: true })))
    .mockResolvedValueOnce(Response.json({ detail: '不能手动关联维护员账号。' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ changed: false }))
  vi.stubGlobal('fetch', fetch)
  const address = { platform: ' qq ', account_id: ' synthetic + /  ' }
  expect(() => changePerson({ kind: 'register', address: { ...address, platform: ' ' } })).toThrow('请填写平台和账号')
  expect(fetch).not.toHaveBeenCalled()
  const link = { kind: 'link', personId: 1, address } as const
  await expect(changePerson(link)).rejects.toMatchObject({ status: 409, message: '不能手动关联维护员账号。' })
  await expect(changePerson(link)).resolves.toEqual({ changed: false })
  await changePerson({ kind: 'unlink', personId: 8, address })
  await changePerson({ kind: 'special', personId: 8, special: false })
  await changePerson({ kind: 'robot', personId: 8, robot: true, verified: false })
  await changePerson({ kind: 'register', address })
  const normalized = { platform: 'qq', account_id: 'synthetic + /' }
  expect(fetch.mock.calls.map(([url, init]) => [url, init.method, init.body && JSON.parse(init.body)])).toEqual([
    ['/api/people/1/links', 'POST', normalized], ['/api/people/1/links', 'POST', normalized],
    ['/api/people/8/links?platform=qq&account_id=synthetic+%2B+%2F', 'DELETE', undefined],
    ['/api/people/8/special', 'POST', { special: false }],
    ['/api/people/8/robot', 'POST', { robot: true, verified: false }],
    ['/api/people/robots', 'POST', { ...normalized, verified: true }],
  ])
  expect(fetch.mock.calls.every(([, init]) => init.credentials === 'same-origin' && init.mode === 'same-origin')).toBe(true)
})
