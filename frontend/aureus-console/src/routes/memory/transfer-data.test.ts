import { afterEach, describe, expect, expectTypeOf, it, vi } from 'vitest'

import { importMemeWiki, listBundleInstallations, previewBundle, setBundleInstalled } from './transfer-data'

const signal = new AbortController().signal

afterEach(() => vi.unstubAllGlobals())

it('安装记录使用数字标志，预检允许空原因，操作回执使用布尔值', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ items: [{ installed: 0 }, { installed: 1 }], next_offset: null }))
    .mockResolvedValueOnce(Response.json({ restore_blocked: '' }))
    .mockResolvedValueOnce(Response.json({ installed: false }))
  vi.stubGlobal('fetch', fetch)
  const page = await listBundleInstallations(0, signal)
  expectTypeOf(page.items[0].installed).toEqualTypeOf<0 | 1>()
  expect(page.items.map(row => row.installed)).toEqual([0, 1])
  const report = await previewBundle(new File(['fixture'], 'test.amembundle'), signal)
  expectTypeOf(report.restore_blocked).toEqualTypeOf<string>()
  expect(report.restore_blocked).toBe('')
  const receipt = await setBundleInstalled('fixture', 'uninstall', signal)
  expectTypeOf(receipt.installed).toEqualTypeOf<boolean>()
  expect(receipt.installed).toBe(false)
})

describe('梗百科导入', () => {
  it.each([
    ['梗库.JSON', 'json', 'application/json', '[{"name":"合成词","meaning":"释义"}]'],
    ['梗库.csv', 'csv', 'text/csv', 'name,meaning\n合成词,释义'],
  ])('发送原始文件并回读处理数 %s', async (name, format, mediaType, text) => {
    const request = vi.fn().mockResolvedValue(Response.json({ imported: 2 }))
    vi.stubGlobal('fetch', request)
    const file = new File([text], name)
    await expect(importMemeWiki(file, signal)).resolves.toEqual({ imported: 2 })
    expect(request).toHaveBeenCalledOnce()
    expect(request).toHaveBeenCalledWith(`/api/memes/import?format=${format}`, expect.objectContaining({
      method: 'POST', body: file, headers: { 'Content-Type': mediaType }, signal,
    }))
  })

  it('保留服务器返回的导入错误', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ detail: '梗库没有词条' }, { status: 422 })))
    await expect(importMemeWiki(new File(['[]'], '梗库.json'), signal)).rejects.toThrow('梗库没有词条')
  })

  it('拒绝其他格式且不发送请求', () => {
    const request = vi.fn()
    vi.stubGlobal('fetch', request)
    expect(() => importMemeWiki(new File([''], '梗库.zip'), signal)).toThrow('请选择 .json 或 .csv')
    expect(request).not.toHaveBeenCalled()
  })
})
