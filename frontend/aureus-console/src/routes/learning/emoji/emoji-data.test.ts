import { mediaPageLayout } from '../../../ui/MediaGrid'
import { afterEach, describe, expect, test, vi } from 'vitest'
import { ApiError } from '../../../lib/api'
import { confirmReplacement, listEmojis, maintainThumbnails, replacementChoices, reviewEmoji, suggestReplacement, type Emoji } from './emoji-api'
import { emojiPageSize, maintainCatalog, makeEmojiPatch, readEmojiFilters, submitUploads, uploadProblem } from './emoji-data'

const emoji: Emoji = {
  id: 17, entry_key: `asset:${'a'.repeat(64)}`, emoji_hash: 'a'.repeat(64), format: 'png', description: '合成表情',
  emotion: '笑', query_count: 7, usage_count: 2, record_time: 1, register_time: null, last_used_time: null,
  is_registered: false, is_banned: false, status: 'known', review: 'unreviewed', waiting_registration: false, registration_block_reason: null,
}

const gif = new File(['GIF89a'], 'demo.gif', { type: 'image/gif' })
const png = new File(['test-png'], 'demo.png', { type: 'image/png' })

afterEach(() => vi.unstubAllGlobals())

describe('表情工作台请求与状态', () => {
  test('从链接恢复列表筛选，并按工作台参数请求指定页', async () => {
    const filters = readEmojiFilters(new URLSearchParams('emojiPage=3&emojiSize=48&emojiSearch=%E7%AC%91&emojiStatus=all&emojiReview=unreviewed&emojiFormat=gif&emojiSort=last_used&emojiOrder=asc'))
    const controller = new AbortController()
    const fetch = vi.fn(async () => Response.json({ success: true, total: 99, data: [emoji] }))
    vi.stubGlobal('fetch', fetch)
    expect(await listEmojis(filters, controller.signal)).toEqual({ success: true, total: 99, data: [emoji] })
    expect(fetch).toHaveBeenCalledWith('/api/webui/emoji/list?page=3&page_size=48&sort_by=last_used&sort_order=asc&search=%E7%AC%91&review=unreviewed&format=gif',
      expect.objectContaining({ signal: controller.signal, credentials: 'same-origin' }))
    expect(readEmojiFilters(new URLSearchParams('emojiPage=-2&emojiSize=101&emojiStatus=invalid'))).toMatchObject({ page: 1, size: 24, status: 'adopted' })
  })

  test('审批保留独立的登记结果和后端错误', async () => {
    const approved = { ...emoji, review: 'approved', waiting_registration: true }
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json({ success: true, data: approved, message: '已审核、待登记：登记容量已满。' }))
      .mockResolvedValueOnce(Response.json({ detail: '表情已变化。' }, { status: 409 }))
    vi.stubGlobal('fetch', fetch)
    await expect(reviewEmoji(17, 'approved')).resolves.toMatchObject({ data: approved, message: '已审核、待登记：登记容量已满。' })
    expect(fetch).toHaveBeenCalledWith('/api/webui/emoji/17/review', expect.objectContaining({ method: 'PATCH', body: '{"verdict":"approved"}' }))
    await expect(reviewEmoji(17, 'rejected')).rejects.toEqual(new ApiError(409, '表情已变化。'))
    expect(makeEmojiPatch(emoji, '新描述', '开心， 友好')).toEqual({ description: '新描述', emotion: '开心,友好' })
    const tagged = { ...emoji, emotion: '笑,开心', is_registered: true }
    expect(makeEmojiPatch(tagged, '新描述', tagged.emotion)).toEqual({ description: '新描述' })
    expect(makeEmojiPatch(tagged, tagged.description, '')).toEqual({ emotion: '' })
  })

  test('上传缺少标签直接校验，单张和批量请求保留不同 multipart 字段', async () => {
    const fetch = vi.fn(async (path: string, init: RequestInit) => {
      expect(init.headers).toBeUndefined()
      expect(init.body).toBeInstanceOf(FormData)
      const form = init.body as FormData
      if (path.endsWith('/batch/upload')) {
        expect(form.getAll('files')).toEqual([gif, png])
        expect(form.get('emotion')).toBe('共同,标签')
        expect(form.get('is_registered')).toBe('true')
        return Response.json({ success: true, message: '测试', total: 2, uploaded: 1, failed: 1, details: [
          { success: true, filename: gif.name, id: 17, existed: true, registered: true },
          { success: false, filename: png.name, error: '无效图片' },
        ] })
      }
      expect(form.get('file')).toEqual(gif)
      expect(form.get('description')).toBe('笑,友好')
      return Response.json({ success: true, digest: emoji.emoji_hash, created: true, registered: false })
    })
    vi.stubGlobal('fetch', fetch)
    expect(uploadProblem([new File([], 'test.png')])).toContain('非空')
    await expect(submitUploads([{ file: gif, tags: '，' }], 'individual', '', false)).rejects.toThrow('请为每张图片填写情绪标签')
    expect(fetch).not.toHaveBeenCalled()
    await expect(submitUploads([{ file: gif, tags: ' 笑，友好 ' }], 'individual', '', false)).resolves.toMatchObject({ uploaded: 1, count: 1 })
    await expect(submitUploads([{ file: gif, tags: '' }, { file: png, tags: '' }], 'shared', '共同，标签', true)).resolves.toEqual({
      uploaded: 1, count: 2, details: [{ name: gif.name, message: '图片已存在 · 已登记' }, { name: png.name, message: '无效图片', failed: true }],
    })
  })

  test('替换确认只提交预览返回的登记版本与凭证', async () => {
    const choice = { incoming: 'a', outgoing: 'b', incoming_version: 2, outgoing_version: 4, expires: 5, token: 'proof',
      incoming_description: '新登记', outgoing_description: '旧登记' }
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json({ items: [choice], has_next: false, page_size: 10, suggestion_enabled: true }))
      .mockResolvedValueOnce(Response.json({ item: choice }))
      .mockResolvedValueOnce(Response.json({ ok: true }))
    vi.stubGlobal('fetch', fetch)
    expect((await replacementChoices('a', 10)).items).toEqual([choice])
    expect((await suggestReplacement('a')).item).toEqual(choice)
    expect(await confirmReplacement(choice)).toEqual({ ok: true })
    expect(fetch).toHaveBeenNthCalledWith(1, '/api/resources/emoji/replacement/a?offset=10', expect.anything())
    expect(fetch).toHaveBeenNthCalledWith(2, '/api/resources/emoji/replacement/a/suggest', expect.objectContaining({ method: 'POST' }))
    expect(fetch).toHaveBeenNthCalledWith(3, '/api/resources/emoji/replacement/confirm', expect.objectContaining({
      method: 'POST', body: JSON.stringify({ incoming: 'a', outgoing: 'b', incoming_version: 2, outgoing_version: 4, expires: 5, token: 'proof' }),
    }))
  })

  test('缩略图预热与清空保持各自方法，部分成功批量操作保留失败原因', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json({ message: '预热结束。', generated_count: 2, failed_count: 0, skipped_count: 1 }))
      .mockResolvedValueOnce(Response.json({ message: '缓存清理完成。', cleaned_count: 2, kept_count: 0 }))
      .mockResolvedValueOnce(Response.json({ success: true, data: { ...emoji, is_registered: true } }))
      .mockResolvedValueOnce(Response.json({ detail: '登记容量已满。' }, { status: 409 }))
    vi.stubGlobal('fetch', fetch)
    await expect(maintainThumbnails('preheat', 12)).resolves.toMatchObject({ generated_count: 2 })
    await expect(maintainThumbnails('clear', 12)).resolves.toMatchObject({ cleaned_count: 2 })
    expect(fetch).toHaveBeenNthCalledWith(1, '/api/webui/emoji/thumbnail-cache/preheat?limit=12', expect.objectContaining({ method: 'POST' }))
    expect(fetch).toHaveBeenNthCalledWith(2, '/api/webui/emoji/thumbnail-cache/clear', expect.objectContaining({ method: 'DELETE' }))
    await expect(maintainCatalog({ kind: 'register', ids: [17, 18] })).resolves.toEqual({
      message: '登记完成 1 项', succeeded: [17], failed: [{ id: 18, message: '登记容量已满。' }],
    })
  })
})

test('An explicit page limit never adds rows beyond the measured viewport', () => {
  const desktop = mediaPageLayout(6, 540, 252, 10)
  const mobile = mediaPageLayout(2, 310, 224, 10)
  expect(emojiPageSize(desktop.capacity, 96)).toBe(12)
  expect(emojiPageSize(mobile.capacity, 24)).toBe(2)
  expect(emojiPageSize(36, 24)).toBe(24)
  expect(emojiPageSize(36, 0)).toBe(36)
})

test('Automatic page sizes use complete rows with gaps and the server limit', () => {
  expect(mediaPageLayout(5, 514, 252, 10)).toEqual({ rows: 2, capacity: 10 })
  expect(mediaPageLayout(5, 513, 252, 10)).toEqual({ rows: 1, capacity: 5 })
  expect(mediaPageLayout(1, 120, 160, 10)).toEqual({ rows: 1, capacity: 1 })
  expect(mediaPageLayout(8, 2600, 120, 10).capacity).toBe(100)
})
