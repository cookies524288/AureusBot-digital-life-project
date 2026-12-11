import { afterEach, expect, test, vi } from 'vitest'

import { browsePictures, pictureCapacity, pictureMedia, pictureSource, pictureTitle, type PictureSelection } from './picture-data'

afterEach(() => { vi.unstubAllGlobals() })

test('图片列表保留搜索与原图筛选、分页；相似查询使用独立实际接口', async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, headers: new Headers(), json: async () => ({ enabled: true, items: [], total: 0 }) })
  vi.stubGlobal('fetch', fetch)
  const selection: PictureSelection = { search: ' 合成图片 ', availability: 'reference', page: 2, limit: 12, similarTo: null }
  const controller = new AbortController()
  await browsePictures(selection, controller.signal)
  expect(fetch.mock.calls[0][0]).toBe('/api/resources/pictures?q=%E5%90%88%E6%88%90%E5%9B%BE%E7%89%87&availability=reference&offset=24&limit=12')
  expect(fetch.mock.calls[0][1].signal).toBe(controller.signal)
  await browsePictures({ ...selection, similarTo: 7 }, controller.signal)
  expect(fetch.mock.calls[1][0]).toBe('/api/resources/images?similar_to=7&limit=12')
})

test('图片密度沿用尺寸测量分页，上限100；标题与来源只展示已有字段', () => {
  expect(pictureCapacity(390, 400, 126, 8)).toBe(6)
  expect(pictureCapacity(100, 100, 176, 8)).toBe(1)
  expect(pictureCapacity(3000, 3000, 88, 8)).toBe(100)
  expect(pictureTitle({ id: 1, conversation: '来源会话' })).toBe('来源会话')
  expect(pictureTitle({ id: 1 })).toBe('未填写描述')
  expect(pictureMedia({ id: 1 })).toBeUndefined()
  expect(pictureMedia({ id: 1, digest: '../bad' })).toBe('/api/resources/media/..%2Fbad')
  expect(pictureSource({ id: 1, source: { instance: 'aureus', table: 'image_assets' } })).toBe('Aureus · 图片资产')
})

test('收件箱原图使用实际会话和附件位置，迁入图沿用归档地址', () => {
  const picture = { id: 8, digest: 'abc', message_id: 17, position: 2, platform: 'qq',
    account_id: 'bot', conversation_kind: 'group', recipient_id: 'a/b' }
  expect(pictureMedia(picture)).toBe('/api/inbox/messages/17/images/2?platform=qq&account_id=bot&kind=group&recipient_id=a%2Fb')
  expect(pictureMedia({ ...picture, digest: null })).toBe(pictureMedia(picture))
})
