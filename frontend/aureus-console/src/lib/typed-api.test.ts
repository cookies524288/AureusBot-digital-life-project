import { afterEach, expect, expectTypeOf, test, vi } from 'vitest'

import { typedDelete, typedGet, typedPost, typedPostForm } from './typed-api'

afterEach(() => vi.unstubAllGlobals())

test('读取接口编码路径和查询参数，透传取消信号', async () => {
  const index = { items: [] }
  const issues = { enabled: true, log_readable: true, truncated: false, items: [] }
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(index)).mockResolvedValueOnce(Response.json(issues))
  vi.stubGlobal('fetch', fetch)
  const signal = new AbortController().signal
  await expect(typedGet('/api/organs/{organ}/index-progress', { path: { organ: '索引/文本' }, signal })).resolves.toEqual(index)
  await expect(typedGet('/api/monitor/issues', { query: { hours: 24, level: '', source: 'model' }, signal })).resolves.toEqual(issues)
  expect(fetch).toHaveBeenNthCalledWith(1, '/api/organs/%E7%B4%A2%E5%BC%95%2F%E6%96%87%E6%9C%AC/index-progress',
    expect.objectContaining({ method: 'GET', credentials: 'same-origin', signal }))
  expect(fetch).toHaveBeenNthCalledWith(2, '/api/monitor/issues?hours=24&level=&source=model',
    expect.objectContaining({ method: 'GET', signal }))
})

test('写入接口发送 JSON，并保留状态码和错误详情', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ must_change_password: true })).mockResolvedValueOnce(
    Response.json({ detail: '请求被拒绝' }, { status: 403 }),
  )
  vi.stubGlobal('fetch', fetch)
  const sent = { password: 'synthetic-console-test-password' }
  const result = typedPost('/api/login', sent)
  expectTypeOf<Awaited<typeof result>['must_change_password']>().toMatchTypeOf<boolean>()
  await expect(result).resolves.toEqual({ must_change_password: true })
  expect(fetch).toHaveBeenCalledWith('/api/login', expect.objectContaining({
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(sent),
  }))
  await expect(typedPost('/api/login', sent)).rejects.toMatchObject({ status: 403, message: '请求被拒绝' })
})

test('材质上传保留文件名和错误状态，删除接受无内容回执', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ detail: ['格式不正确'] }, { status: 422 }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
  vi.stubGlobal('fetch', fetch)
  const file = new File(['test'], 'sample.zip', { type: 'application/zip' })
  await expect(typedPostForm('/api/theme-packs/import', { file, overwrite: true })).resolves.toMatchObject({ status: 422 })
  const body = fetch.mock.calls[0][1].body as FormData
  expect(body.get('file')).toEqual(file)
  expect((body.get('file') as File).name).toBe('sample.zip')
  expect(body.get('overwrite')).toBe('true')
  expect(fetch.mock.calls[0][1].headers).toBeUndefined()
  const removal = typedDelete('/api/theme-packs/{pack_id}', { path: { pack_id: 'sample' } })
  expectTypeOf(removal).toEqualTypeOf<Promise<void>>()
  await expect(removal).resolves.toBeUndefined()
})

// 由 tsc 检查这些负例。运行时不会发送请求。
function checkContract() {
  // @ts-expect-error 路径必须来自生成契约。
  void typedGet('/api/overveiw')
  // @ts-expect-error 登录请求字段必须为 password。
  void typedPost('/api/login', { passcode: 'sample' })
  // @ts-expect-error 有路径参数的请求必须提供该参数。
  void typedGet('/api/organs/{organ}/index-progress')
  const unsupported = { query: { unexpected: 1 } }
  // @ts-expect-error 端点没有声明查询参数。
  void typedGet('/api/overview', unsupported)
  // @ts-expect-error ZIP 下载应使用浏览器下载链接或二进制客户端。
  void typedGet('/api/theme-packs/template.zip')
  // @ts-expect-error The legacy GET only reports a conflict. The export uses POST.
  void typedGet('/api/resources/memory/bundles/export')
  // @ts-expect-error A pending thumbnail or its image bytes cannot use the JSON decoder.
  void typedGet('/api/webui/emoji/{identifier}/thumbnail', { path: { identifier: 1 } })
  // @ts-expect-error The Inbox route can return either bytes or a caption.
  void typedGet('/api/inbox/messages/{identifier}/images/{position}', {
    path: { identifier: 1, position: 0 },
    query: { platform: 'qq', account_id: 'a', kind: 'private', recipient_id: 'b' },
  })
  // @ts-expect-error 材质导入使用表单上传。
  void typedPost('/api/theme-packs/import', { file: new Blob() })
  void typedGet('/api/status').then(status => {
    // @ts-expect-error 返回字段由后端生成契约定义。
    status.must_change_passcode
  })
}
void checkContract
