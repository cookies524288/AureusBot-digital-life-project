import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'

import { projectRecall, RecallPreview, RecallProjection } from './recall-preview'

const data: Awaited<ReturnType<typeof projectRecall>> = {
  state: 'ready', terms: ['海棠树'], branches: { text: 3, graph: 1, vector: null },
  coverage: { revision: 'bigram-test', complete: false }, projected_chars: 230, character_limit: 500, count_limit: 2,
  selected: [{ id: 'c0637d3503b6', reason: 'selected', rank: 1, text_rank: 2, graph_rank: 1 }],
  rejected: [
    { id: '932acf11c920', reason: 'character_limit', rank: 2, text_rank: 1, graph_rank: null },
    { id: 'b8568ac83950', reason: 'count_limit', rank: 3, text_rank: 3, graph_rank: null },
  ],
}
const draft = { text: ' 海棠树 ', person: '合成青', from_date: '2026-07-01', before_date: '2026-07-03' }
afterEach(() => { vi.unstubAllGlobals() })

it('手动提交一次，空白或倒序日期不查询，单边日期保留原义', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(data))
  vi.stubGlobal('fetch', fetch)
  const html = renderToStaticMarkup(<RecallPreview />)
  expect(html).toContain('预览不会调用模型')
  expect(html).toContain('截止日期（不含）')
  const { signal } = new AbortController()
  await expect(projectRecall({ ...draft, text: ' ' }, signal)).rejects.toThrow('试验文本')
  await expect(projectRecall({ ...draft, before_date: draft.from_date }, signal)).rejects.toThrow('起始日期')
  expect(fetch).not.toHaveBeenCalled()
  expect(await projectRecall({ ...draft, before_date: '' }, signal)).toEqual(data)
  expect(fetch).toHaveBeenCalledTimes(1)
  const [url, options] = fetch.mock.calls[0]
  expect(url).toBe('/api/resources/memory/recall-tuning/preview')
  expect(options.method).toBe('POST')
  expect(JSON.parse(options.body)).toEqual({ text: '海棠树', person: draft.person, from_date: draft.from_date })
})

it('区分本地估算、未运行分支、索引进度及条数和字符两种截断原因', () => {
  const html = renderToStaticMarkup(<RecallProjection data={data} />)
  for (const text of ['预计纳入 1 / 2 条', '230 / 500', '关系图第 1 名', '文本第 2 名', '向量检索 未运行',
    'c0637d3503b6', '超出条数上限', '剩余字数不足', '正在重建', '实际请求']) expect(html).toContain(text)
  for (const [state, message] of [['disabled', '未启用'], ['no_terms', '有效话题'], ['no_match', '没有匹配']] as const) {
    const empty = renderToStaticMarkup(<RecallProjection data={{ ...data, state, selected: [], rejected: [] }} />)
    expect(empty).toContain(message)
    expect(empty).not.toContain('候选来源和取舍')
  }
})

it('授权已变时不重发预览', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ detail: '资料或授权已变化，请重新预览。' }, { status: 409 }))
  vi.stubGlobal('fetch', fetch)
  await expect(projectRecall(draft, new AbortController().signal)).rejects.toThrow('授权已变化')
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('在授权范围内区分筛选、证据和重复叙事', () => {
  const reasons = ['wrong_person', 'time', 'disabled', 'stale', 'duplicate'] as const
  const rejected = reasons.map(reason => ({ id: reason, reason, rank: null, text_rank: null, graph_rank: null }))
  const html = renderToStaticMarkup(<RecallProjection data={{ ...data, rejected }} />)
  for (const text of ['归属不符', '时间不符', '已停用', '证据状态', '原件重复', '实发来源']) expect(html).toContain(text)
})
