import { afterEach, expect, expectTypeOf, test, vi } from 'vitest'

import { browseGraph, graphLabel, pageSources, readGraphDetail, type GraphRelation } from './graph-data'

afterEach(() => vi.unstubAllGlobals())

test('关系缺少置信度时列表和详情保留空值、两端及授权版本', async () => {
  const relation: GraphRelation = {
    kind: 'relation', source: 'edge', predicate: '观察', confidence: null, evidence: [],
    subject: { source: 'left', name: '甲' }, object: { source: 'right', name: '乙' },
  }
  expectTypeOf<GraphRelation['confidence']>().toEqualTypeOf<number | null>()
  const headers = { 'X-Aureus-Graph-Revision': 'current' }
  const page = { covered: true, items: [relation], total: 1, next_offset: null }
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(page, { headers }))
    .mockResolvedValueOnce(Response.json({}, { headers }))
    .mockResolvedValueOnce(Response.json(relation, { headers }))
    .mockResolvedValueOnce(Response.json({}, { headers }))
  vi.stubGlobal('fetch', fetch)
  const signal = new AbortController().signal
  const result = await browseGraph({ query: '', anchor: null, offset: 0 }, signal)
  expect(result).toEqual({ data: page, revision: 'current' })
  expect(pageSources(result.data.items)).toEqual(new Set(['edge', 'left', 'right']))
  const detail = await readGraphDetail('edge', result.revision, signal)
  expect(detail).toEqual(relation)
  expect(graphLabel(detail)).toBe('甲 → 观察 → 乙')
})
