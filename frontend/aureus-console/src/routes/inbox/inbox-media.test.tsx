import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { createConsoleQueryClient } from '../../lib/query'
import { MessageRow } from './index'
import { initialThreadOptions, mediaChanges, threadChanges } from './inbox-data'
import type { Conversation, InitialThread, ThreadMessage } from './inbox-data'
import { imageDescription, inboxMediaSession, SentMediaDescription } from './inbox-media'

const entry: Conversation = {
  key: { platform: 'qq', account_id: '1', kind: 'group', recipient_id: '2', temporary_group_id: null },
  name: '合成群聊', unread_count: 0, last_message_id: 101, last_timestamp: '2026-12-01T12:00:00Z',
  conversation_affinity: 0,
}
const message: ThreadMessage = {
  source: 'inbox', id: 1, conversation: entry.key, platform: 'qq', sender_id: '1', sender_name: '合成发件人',
  platform_message_id: '7', direction: 'outgoing', visibility: 'group', timestamp: entry.last_timestamp,
  content: '原文 [图片]', attachments: [],
  components: [
    { kind: 'reply', position: 0, target_message_id: '6' },
    { kind: 'text', position: 1, text: '原文 [图片]' },
    { kind: 'image', position: 3, attachment_index: 0 },
    { kind: 'text', position: 4, text: '然后' },
    { kind: 'image', position: 7 },
  ],
  sent_media: [
    { position: 3, kind: 'sticker', availability: 'ready', origin: 'catalog', description: '<小狗>接住气球' },
    { position: 7, kind: 'image', availability: 'ready', origin: 'legacy', description: '小船靠岸' },
  ],
}

function row(item: ThreadMessage) {
  return renderToStaticMarkup(<MessageRow entry={entry} message={item} media={inboxMediaSession} onDenied={() => {}} />)
}

afterEach(() => vi.unstubAllGlobals())

test('按 QQ 分段号展示已发图片，不把原文或附件序号当作媒体位置', () => {
  const html = row(message)
  expect(html).toMatch(/引用消息 6.*原文 \[图片\].*已发送表情包.*表情资料库.*&lt;小狗&gt;接住气球.*然后.*已发送图片.*历史说明（来源未核实）.*小船靠岸/)
  expect(html.match(/接住气球/g)).toHaveLength(1)
  expect(html).not.toContain('/images/')
  expect(html).not.toContain('查看图片说明')
  expect(row({ ...message, sent_media: undefined })).toMatch(/已发送图片<\/span>暂无说明/)
  for (const other of [
    { ...message, direction: 'incoming' as const },
    { ...message, source: 'timeline' as const },
    { ...message, conversation: { ...entry.key, temporary_group_id: '3' } },
  ]) expect(row(other)).not.toContain('接住气球')
})

test('只有可用说明显示内容，标签和原图复用分别标注', () => {
  const render = (origin: 'direct' | 'exact' | 'labels' | 'none', availability: 'ready' | 'pending' | 'unavailable') =>
    renderToStaticMarkup(<SentMediaDescription item={{ position: 2, kind: 'image', origin, availability, description: '合成内容' }} />)
  expect(render('direct', 'ready')).toContain('视觉模型识别')
  expect(render('exact', 'ready')).toContain('相同原图的说明')
  expect(render('labels', 'ready')).toContain('仅有标签')
  expect(render('none', 'pending')).toContain('暂无说明')
  expect(render('none', 'unavailable')).toContain('说明不可用')
  expect(render('direct', 'unavailable')).not.toContain('合成内容')
  expect(render('none', 'ready')).not.toContain('合成内容')
})

test('收件说明兼容旧服务器，并分别处理加载、缺失、不可用和请求错误', () => {
  expect(renderToStaticMarkup(imageDescription(null))).toContain('ui-loading-dots')
  expect(imageDescription(new Error('读取已取消'))).toBe('读取已取消')
  expect(imageDescription({ description: null, source: null, reason: 'missing' })).toBe('没有已保存的图片说明。')
  expect(imageDescription({ description: null, source: null, reason: 'failed' })).toBe('图片说明不可用。')
  const old = { description: '原说明', source: 'vlm' as const, reason: null }
  expect(imageDescription(old)).toBe('历史说明（来源未核实）\n原说明')
  expect(imageDescription({ ...old, origin: 'direct' })).toBe('视觉模型识别\n原说明')
  expect(imageDescription({ ...old, origin: 'legacy' })).toBe('历史说明（来源未核实）\n原说明')
  expect(imageDescription({ ...old, origin: 'exact' })).toBe('相同原图的说明\n原说明')
})

test('只响应当前会话的媒体变化、相关资料修改和重新同步', () => {
  const event = { type: 'event' as const, topic: 'inbox', data: { conversation: entry.key, media_changed: true } }
  expect(mediaChanges(entry, event)).toBe(true)
  expect(mediaChanges(entry, { ...event, data: { ...event.data, conversation: { ...entry.key, recipient_id: '3' } } })).toBe(false)
  expect(mediaChanges(entry, { ...event, data: { ...event.data, media_changed: false } })).toBe(false)
  expect(mediaChanges(entry, { type: 'event', topic: 'resync' })).toBe(true)
  for (const resource of ['images', 'emoji', 'memory']) {
    expect(threadChanges(entry, { type: 'event', topic: 'resources', data: { resource } })).toBe(resource !== 'memory')
  }
})

test('更新当前打开的第三页，移除撤回内容且不向更早历史继续读取', async () => {
  const client = createConsoleQueryClient()
  const options = initialThreadOptions(entry)
  const opened = Array.from({ length: 101 }, (_, i) => ({ ...message, id: i + 1 }))
  client.setQueryData<InitialThread>(options.queryKey, { messages: opened, secondPageError: null, older: null })
  const page = (start: number, end: number) => Response.json({
    messages: opened.slice(start, end).reverse(), next_before_id: start + 1,
  })
  const fetch = vi.fn()
    .mockResolvedValueOnce(page(51, 101))
    .mockResolvedValueOnce(page(1, 51))
    .mockResolvedValueOnce(Response.json({ messages: [{ ...message, sent_media: undefined }], next_before_id: 1 }))
  vi.stubGlobal('fetch', fetch)
  await client.refetchQueries({ queryKey: options.queryKey, type: 'active' })
  const refreshed = await client.fetchQuery({ ...options, staleTime: 0 })
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(fetch.mock.calls[2][0]).toContain('before_id=2')
  expect(refreshed.messages).toHaveLength(101)
  expect(row(refreshed.messages[0])).not.toContain('小船靠岸')
  expect(refreshed.older?.beforeId).toBe(1)
  client.clear()
})
