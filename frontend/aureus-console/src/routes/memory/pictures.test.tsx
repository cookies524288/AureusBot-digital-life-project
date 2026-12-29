import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { ImageCard, ImageTotals } from './image-directory'
import { imagePage, sourceLabels, thumbnailUrl, type ImageItem, type ImagePage } from './image-memory-data'

const item: ImageItem = {
  type: 'asset', kind: 'sticker', conversation: '测试群', sender: '合成成员', source: 'forward',
  available: false, thumbnail: null, last_seen: null, revision: 'secretRevision', state: 'active',
  handle: 'privateHandle', text: '合成表情', index_status: 'missing', occurrences: 8, observations: 3, links: 2,
}
const page: ImagePage = {
  total: 1, items: [item], next_offset: null, revision: 'privateRevision', recall_enabled: false,
  write_enabled: false, counts: { assets: 1, occurrences: 8, observations: 3, links: 2 },
  senders: [], conversations: [],
}

afterEach(() => vi.unstubAllGlobals())

test('复核期间保留禁用卡片并移除图片、来源及观察内容', () => {
  const html = renderToStaticMarkup(<ImageCard checking item={{ ...item, thumbnail: 'private-photo' }} open={vi.fn()} />)
  expect(html).toContain('ui-media-card')
  expect(html).toContain('disabled=""')
  expect(html).toContain('aria-busy="true"')
  expect(html).not.toMatch(/private|secret|<img|合成成员|合成表情|测试群/)
})

test('空结果省去四项计数，仍显示关闭状态', () => {
  const empty = { ...page, total: 0, items: [], counts: { assets: 0, occurrences: 0, observations: 0, links: 0 } }
  const html = renderToStaticMarkup(<ImageTotals data={empty} />)
  expect(html).not.toMatch(/图片 0|出现 0|观察 0|关联 0/)
  expect(html).toContain('自动写入已关闭')
  expect(html).toContain('图片召回已关闭')
  expect(renderToStaticMarkup(<ImageTotals data={{ ...empty, write_enabled: true, recall_enabled: true }} />)).toBe('')
})

test('分组卡片在缺少原图与向量时显示来源、时间状态与筛选后四项统计', () => {
  const html = renderToStaticMarkup(<><ImageTotals data={page} /><ImageCard item={item} open={vi.fn()} /></>)
  for (const expected of ['图片 1', '出现 8', '观察 3', '关联 2', '自动写入已关闭', '图片召回已关闭',
    '缺少原图', '尚无索引', '时间未知', '转发内容', '【表情】合成表情', '测试群', '合成成员', 'aria-haspopup="dialog"']) {
    expect(html).toContain(expected)
  }
  expect(html).not.toMatch(/private|secret|<img/)
})

test.each(Object.entries(sourceLabels))('单条 %s 来源明确，停用卡片不回显观察正文', (source, label) => {
  const html = renderToStaticMarkup(<ImageCard item={{ ...item, type: 'occurrence', source: source as ImageItem['source'],
    state: 'disabled', thumbnail: '临时/凭证', available: true }} open={vi.fn()} />)
  expect(html).toContain(label)
  expect(html).toContain('已停用')
  expect(html).not.toContain(item.text)
  expect(html).toContain(thumbnailUrl('临时/凭证'))
  expect(html).toContain('%2F')
})

test('按图片和按出现记录走同一有界查询，日期和来源只在指定时传递', async () => {
  const signal = new AbortController().signal
  const fetch = vi.fn().mockImplementation(async () => Response.json(page))
  vi.stubGlobal('fetch', fetch)
  expect(await imagePage('assets', {}, 1, signal)).toEqual(page)
  expect(fetch.mock.calls[0][0]).toBe('/api/resources/image-memory/items?view=assets&offset=0&limit=20')
  const filters = { q: ' 测试 ', source: 'sent', kind: 'image', conversation: 'a/b', sender: 'x&y',
    from_date: '2026-03-03', before_date: '2026-04-01', availability: 'missing', state: 'pending' } as const
  await imagePage('occurrences', filters, 3, signal)
  const [url, options] = fetch.mock.calls[1]
  expect(Object.fromEntries(new URL(url, 'https://console.invalid').searchParams)).toEqual({
    ...filters, view: 'occurrences', q: '测试', offset: '40', limit: '20',
  })
  expect(options).toMatchObject({ signal, method: 'GET', cache: 'no-store', credentials: 'same-origin', mode: 'same-origin' })
  expect(() => imagePage('assets', { ...filters, before_date: '2026-03-03' }, 1, signal)).toThrow('截止日期')
  expect(fetch).toHaveBeenCalledTimes(2)
})

test.each([401, 403, 503])('读取失败 %i 不返回空页或自动重试', async status => {
  const fetch = vi.fn().mockResolvedValue(Response.json({ detail: '合成失败' }, { status }))
  vi.stubGlobal('fetch', fetch)
  await expect(imagePage('assets', {}, 1, new AbortController().signal)).rejects.toMatchObject({ status })
  expect(fetch).toHaveBeenCalledOnce()
})
