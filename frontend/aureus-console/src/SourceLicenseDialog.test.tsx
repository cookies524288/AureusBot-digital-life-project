import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { checkSourceArchive, SourceLicenseDialog } from './SourceLicenseDialog'

afterEach(() => vi.unstubAllGlobals())

test('检查完成前不显示源码下载，许可和控制台通知仍可见', () => {
  const markup = renderToStaticMarkup(<SourceLicenseDialog onClose={vi.fn()} />)
  expect(markup).toContain('AGPL-3.0')
  expect(markup).toContain('正在检查配套源码')
  expect(markup).toContain('href="/console/notices.txt"')
  expect(markup).not.toContain('href="/console/source.zip"')
})

test.each([
  [200, 'application/zip', 'available'],
  [200, 'text/html', 'failed'],
  [204, 'application/zip', 'failed'],
  [404, 'application/json', 'missing'],
  [503, 'text/plain', 'failed'],
] as const)('配套源码 HEAD %i %s 对应 %s', async (status, type, expected) => {
  const request = vi.fn().mockResolvedValue(new Response(null, { status, headers: { 'Content-Type': type } }))
  vi.stubGlobal('fetch', request)
  const { signal } = new AbortController()
  await expect(checkSourceArchive(signal)).resolves.toBe(expected)
  expect(request).toHaveBeenCalledExactlyOnceWith('/console/source.zip', {
    method: 'HEAD', mode: 'same-origin', cache: 'no-store', redirect: 'error', signal,
  })
})
