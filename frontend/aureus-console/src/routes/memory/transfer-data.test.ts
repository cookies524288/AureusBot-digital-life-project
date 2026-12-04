import { afterEach, describe, expect, it, vi } from 'vitest'

import { importMemeWiki } from './transfer-data'

const signal = new AbortController().signal

afterEach(() => vi.unstubAllGlobals())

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
