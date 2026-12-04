import { afterEach, expect, it, vi } from 'vitest'

import { readCorrections, readCurationReports, rollBackCorrection } from './audit-data'

const signal = new AbortController().signal

afterEach(() => vi.unstubAllGlobals())

it('读取纠错操作的分页元数据', async () => {
  const data = { enabled: true, items: [], total: 0, next_offset: null }
  const fetcher = vi.fn().mockResolvedValue(Response.json(data))
  vi.stubGlobal('fetch', fetcher)
  await expect(readCorrections(1, signal)).resolves.toEqual(data)
  expect(fetcher).toHaveBeenCalledWith('/api/resources/memory/corrections?offset=12&limit=12', expect.objectContaining({ signal }))
})

it('只有写入回执确认成功才报告回滚', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json({ rolled_back: true }))
    .mockResolvedValueOnce(Response.json({ detail: '已有后续更正。' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ rolled_back: false }))
  vi.stubGlobal('fetch', fetcher)
  await expect(rollBackCorrection('abc', signal)).resolves.toBeUndefined()
  await expect(rollBackCorrection('abc', signal)).rejects.toThrow('已有后续更正。')
  await expect(rollBackCorrection('abc', signal)).rejects.toThrow('服务未确认')
  expect(fetcher).toHaveBeenCalledWith('/api/resources/memory/corrections/abc/rollback', expect.objectContaining({ method: 'POST', signal }))
})

it('使用只读请求读取策展报告的指定页', async () => {
  const data = { enabled: true, items: [], total: 12, next_offset: null }
  const fetcher = vi.fn().mockResolvedValue(Response.json(data))
  vi.stubGlobal('fetch', fetcher)
  await expect(readCurationReports(1, signal)).resolves.toEqual(data)
  expect(fetcher).toHaveBeenCalledWith('/api/resources/memory/curation-reports?offset=12&limit=12', expect.objectContaining({ signal }))
  expect(fetcher.mock.calls[0][1].method).toBeUndefined()
})
