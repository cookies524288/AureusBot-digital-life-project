import { afterEach, expect, test, vi } from 'vitest'

import { jargonFilters, jargonListPath, markJargons, readJargonPackage, saveJargon } from './jargon-data'

afterEach(() => vi.unstubAllGlobals())

test('黑话链接保留页码、来源和状态，非法筛选回到合法范围', () => {
  const filter = jargonFilters(new URLSearchParams('jargonPage=3&jargonSize=50&jargonSource=chat-a&jargonStatus=manual_jargon&jargonSearch=%E5%86%B0'))
  const path = new URL(jargonListPath(filter), 'https://aureus.invalid')
  expect(Object.fromEntries(path.searchParams)).toEqual({ page: '3', page_size: '50', search: '冰',
    session_id: 'chat-a', jargon_status: 'manual_jargon', sort_by: 'time' })
  const defaults = jargonFilters(new URLSearchParams('jargonPage=0&jargonSize=200&jargonStatus=hidden'))
  expect(defaults).toMatchObject({ page: 1, pageSize: 20, status: 'total' })
})

test('黑话新建区分会话，编辑保留来源，批量定性明确提交两种状态', async () => {
  const fetcher = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ success: true })))
  vi.stubGlobal('fetch', fetcher)
  const draft = { content: ' 用语 ', meaning: ' 含义 ', source: 'chat-a' }
  await saveJargon(draft)
  await saveJargon(draft, 9)
  await markJargons([9, 10], true)
  await markJargons([9, 10], false)
  expect(fetcher.mock.calls.map(([url, init]) => [url, init.method, JSON.parse(init.body)])).toEqual([
    ['/api/webui/jargon/', 'POST', { content: '用语', meaning: '含义', session_id: 'chat-a' }],
    ['/api/webui/jargon/9', 'PATCH', { content: '用语', meaning: '含义' }],
    ['/api/webui/jargon/batch/set-jargon', 'POST', { ids: [9, 10], is_jargon: true }],
    ['/api/webui/jargon/batch/set-jargon', 'POST', { ids: [9, 10], is_jargon: false }],
  ])
})

test('黑话导入保留旧包字段并拒绝无有效词条的 JSON', async () => {
  const item = { content: '用语', meaning: '含义', count: 2, is_complete: true }
  await expect(readJargonPackage(new File([JSON.stringify({ jargons: [item] })], 'legacy.json'))).resolves.toEqual([item])
  await expect(readJargonPackage(new File(['{"jargons":[{}]}'], 'bad.json'))).rejects.toThrow('有效黑话词条')
})
