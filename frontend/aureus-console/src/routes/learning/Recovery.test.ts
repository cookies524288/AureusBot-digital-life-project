import { afterEach, expect, test, vi } from 'vitest'

import { removedRecords, restoreRecord } from './Recovery'

afterEach(() => vi.unstubAllGlobals())

test.each(['expression', 'jargon', 'emoji'] as const)('Restore %s by its original key without changing eligibility', async kind => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ data: [{ id: 9, entry_key: 'old:key', is_enabled: false }], total: 21 }))
    .mockResolvedValueOnce(Response.json({ ok: true }))
  vi.stubGlobal('fetch', fetch)
  const page = await removedRecords(kind, 2, new AbortController().signal)
  await restoreRecord(kind, page.data[0].entry_key)
  expect(fetch).toHaveBeenNthCalledWith(1, `/api/webui/${kind}/list?removed=true&page=2&page_size=20`, expect.anything())
  expect(fetch).toHaveBeenNthCalledWith(2, `/api/resources/${kind === 'emoji' ? 'emoji' : 'learning'}/batch`,
    expect.objectContaining({ method: 'PATCH' }))
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ entry_keys: ['old:key'], removed: false,
    ...(kind !== 'emoji' && { kind }) })
})
