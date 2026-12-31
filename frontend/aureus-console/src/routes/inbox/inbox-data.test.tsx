import { afterEach, describe, expect, expectTypeOf, test, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClientProvider } from '@tanstack/react-query'

import { createConsoleQueryClient } from '../../lib/query'
import { createConsoleLive } from '../../lib/console-live'
import { apiData } from '../../lib/api'
import type { EndpointResponse } from '../../lib/typed-api'
import { getAuth, login, logout, refreshAuth } from '../../lib/auth'
import { catalogOptions, conversationGroups, conversationId, initialThreadOptions,
  isAccessDenied, mergeLatest, mergeOlder, selectedConversation, threadChanges, threadMessageKey, threadPagePath } from './inbox-data'
import type { Conversation, ConversationCatalog, ConversationEntry, ThreadMessage } from './inbox-data'
import InboxCatalog from './InboxCatalog'
import { InboxThread, MessageRow } from './index'
import { InboxAvatar, inboxMediaSession, makeMediaSession, mediaPath } from './inbox-media'
import { TemporaryConversationBadge } from './temporary-conversation-badge'

function conversation(recipientId: string, kind: string, options: Partial<Conversation> = {}): Conversation {
  return {
    key: { platform: 'qq', account_id: 'synthetic-bot', kind, recipient_id: recipientId,
      temporary_group_id: options.key?.temporary_group_id ?? null },
    name: `合成-${recipientId}`, unread_count: 0, last_message_id: 1, conversation_affinity: 0,
    last_timestamp: '2026-11-29T12:00:00+08:00', ...options,
  }
}

function message(id: number, source: ThreadMessage['source'] = 'inbox'): ThreadMessage {
  return { id, source, platform: source === 'imported' ? null : 'qq', sender_id: null, sender_name: '合成人物',
    platform_message_id: null, visibility: 'user_only', timestamp: '2026-11-29T12:00:00+08:00',
    content: `合成消息 ${id}`, attachments: [], components: [] }
}

afterEach(() => vi.unstubAllGlobals())

test('QQ thread heading shows the catalog score beside the temporary badge and skips archives', () => {
  const client = createConsoleQueryClient()
  const { live } = createConsoleLive()
  const render = (entry: ConversationEntry) => renderToStaticMarkup(<QueryClientProvider client={client}>
    <InboxThread entry={entry} backToList={() => undefined} live={live} />
  </QueryClientProvider>)
  const chat = conversation('peer', 'private')
  expect(render(chat)).toContain('会话亲和度 0</span>')
  expect(render({ ...chat, key: { ...chat.key, temporary_group_id: 'group' }, conversation_affinity: 100 }))
    .toMatch(/群临时<\/span>.*会话亲和度 100<\/span><\/header>/)
  expect(render({ archive: 'timeline', name: '旧收件' })).not.toContain('会话亲和度')
  expect(render({ ...chat, key: { ...chat.key, platform: 'other' } })).not.toContain('会话亲和度')
  client.clear()
})

test('混排转发只在所属卡片展示节点图片，旧文字卡片可读', () => {
  const entry = conversation('synthetic-group', 'group')
  const item: ThreadMessage = { ...message(7), conversation: entry.key,
    attachments: Array.from({ length: 3 }, () => ({ kind: 'image' })), components: [
      { kind: 'image', attachment_index: 0 },
      { kind: 'forward', text: '甲：请看第一张', attachment_indices: [1] },
      { kind: 'forward', text: '乙：文字里提到 [图片·附件 1]', attachment_indices: [2] },
      { kind: 'forward', text: '丙：旧记录' },
    ] }
  const html = renderToStaticMarkup(<MessageRow message={item} entry={entry} media={inboxMediaSession} onDenied={() => undefined} />)
  expect(html).toMatch(/aria-label="图片 1".*甲：请看第一张.*aria-label="转发图片 2".*乙：文字里提到.*aria-label="转发图片 3".*丙：旧记录/)
  expect(html.match(/<figure/g)).toHaveLength(3)
  expect(html).not.toContain('未支持的消息组件')
})

describe('未挂载收件箱首页 API 及分页合同', () => {
  test('真实目录路由通过查询取消信号获取服务端数据', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ enabled: false, conversations: [], archives: [] }))
    vi.stubGlobal('fetch', fetch)
    const client = createConsoleQueryClient()
    const result = await client.fetchQuery(catalogOptions)
    expect(fetch).toHaveBeenCalledWith('/api/inbox/conversations', expect.objectContaining({ signal: expect.any(AbortSignal) }))
    expect(result).toEqual({ enabled: false, conversations: [], archives: [] })
    await client.invalidateQueries({ queryKey: catalogOptions.queryKey })
    client.clear()
  })

  test('完整五元组防止同名会话与临时群消息混淆', () => {
    const normal = conversation('same-name', 'private')
    const temporary = conversation('same-name', 'private', {
      key: { ...normal.key, temporary_group_id: 'temporary-group' },
    })
    expect(conversationId(normal)).not.toBe(conversationId(temporary))
    expect(conversationId({ ...normal, name: '另一个名字' })).toBe(conversationId(normal))
    expect(threadMessageKey(message(4, 'timeline'))).not.toBe(threadMessageKey(message(4, 'imported')))
  })

  test('群临时私聊显示来源群徽标，和好友私聊分别读取', () => {
    const friend = conversation('same-user', 'private')
    const temporary = { ...friend, key: { ...friend.key, temporary_group_id: 'source-group' } }
    expect(renderToStaticMarkup(<TemporaryConversationBadge entry={temporary} />))
      .toMatch(/data-tooltip="来源群 source-group"[^>]*>群临时<\/span>/)
    expect(renderToStaticMarkup(<TemporaryConversationBadge entry={friend} />)).toBe('')
    expect(conversationId(temporary)).not.toBe(conversationId(friend))
    expect(threadPagePath(temporary)).toContain('temporary_group_id=source-group')
    expect(threadPagePath(friend)).not.toContain('temporary_group_id')
  })

  test('保留服务端最近排序，按群聊/私聊分组并识别缺省档案', () => {
    const chat = conversation('private-newest', 'private')
    const group = conversation('group-first', 'group')
    const temporary = conversation('temporary-chat', 'private', {
      key: { ...conversation('temporary-chat', 'private').key, temporary_group_id: 'g-1' },
    })
    const otherPlatform = { ...conversation('other-platform', 'private'), key: {
      ...conversation('other-platform', 'private').key, platform: 'other',
    } }
    const catalog: ConversationCatalog = { enabled: true, conversations: [chat, group, temporary, otherPlatform] }
    expect(conversationGroups(catalog, 'qq')).toEqual([
      { title: '群聊', entries: [group] }, { title: '私聊', entries: [chat, temporary] },
    ])
    expect(conversationGroups(catalog, 'archive')).toEqual([])
    expect(selectedConversation(catalog, 'qq', null)).toBe(group)
  })

  test('独立时间线/迁入档案不按会话或账户猜回址', () => {
    const catalog: ConversationCatalog = {
      enabled: false, conversations: [], archives: [
        { archive: 'timeline', name: '旧收件 · 未归类' }, { archive: 'imported', name: '迁入消息 · 未归类' },
      ],
    }
    expect(conversationGroups(catalog, 'archive')[0].entries.map(conversationId)).toEqual(['archive:timeline', 'archive:imported'])
    expect(threadPagePath(catalog.archives![0])).toBe('/api/inbox/uncategorized?source=timeline&limit=50')
    expect(threadPagePath(catalog.archives![0], { beforeId: 22, beforeSource: 'timeline' }))
      .toBe('/api/inbox/uncategorized?source=timeline&limit=50&before_id=22')
  })

  test('目录组件从合成缓存渲染有标签的平台桌面与档案入口', () => {
    const client = createConsoleQueryClient()
    client.setQueryData(catalogOptions.queryKey, { enabled: false, conversations: [],
      archives: [{ archive: 'timeline', name: '旧收件 · 未归类' }] })
    const html = renderToStaticMarkup(<QueryClientProvider client={client}>
      <InboxCatalog readThread={() => null} openPlatformSettings={() => undefined} />
    </QueryClientProvider>)
    expect(html).toContain('平台桌面')
    expect(html).toContain('aria-label="进入 QQ 会话"')
    expect(html).toMatch(/<button[^>]+aria-expanded="false"[^>]*><svg [^>]*class="ui-icon"[^>]*>.*?<\/svg>QQ 空间<\/button>/)
    expect(html).toMatch(/<button[^>]*aria-label="QQ 设置"[^>]*><span data-button-face=""><svg[^>]*>.*?<\/svg><\/span><\/button>/)
    expect(html).toContain('右键或长按打开平台设置')
    expect(html).toContain('未归类历史')
    expect(html).not.toContain('旧壳')
    client.clear()
  })

  test('会话首页默认取最近及第二页并发，整页翻转为旧到新并按来源去重', async () => {
    const entry = conversation('private', 'private')
    const latest = { messages: [message(52), message(51)], next_before_id: 51 }
    const older = { messages: [message(51), message(50)], next_before_id: 50, next_before_source: 'timeline' }
    const fetch = vi.fn().mockImplementation(async path => Response.json(
      String(path).includes('page=2') ? older : latest,
    ))
    vi.stubGlobal('fetch', fetch)
    const client = createConsoleQueryClient()
    const result = await client.fetchQuery(initialThreadOptions(entry))
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(fetch.mock.calls.map(call => call[0])).toEqual([
      '/api/inbox/messages?platform=qq&account_id=synthetic-bot&kind=private&recipient_id=private&limit=50',
      '/api/inbox/messages?platform=qq&account_id=synthetic-bot&kind=private&recipient_id=private&limit=50&page=2',
    ])
    expect(result.messages.map(item => item.id)).toEqual([50, 51, 52])
    expect(result.older).toEqual({ beforeId: 50, beforeSource: 'timeline' })
    client.clear()
  })

  test('历史游标保留 before_source；页码游标与历史游标互斥', () => {
    const entry = conversation('group', 'group')
    const params = new URL(threadPagePath(entry, { beforeId: 22, beforeSource: 'timeline' }), 'http://aureus.local').searchParams
    expect(Object.fromEntries(params)).toEqual({
      platform: 'qq', account_id: 'synthetic-bot', kind: 'group', recipient_id: 'group', limit: '50',
      before_id: '22', before_source: 'timeline',
    })
    const pageParams = new URL(threadPagePath(entry, { page: 2 }), 'http://aureus.local').searchParams
    expect(pageParams.has('before_id')).toBe(false)
    expect(pageParams.get('page')).toBe('2')
  })

  test('HTTP 权限错误与服务端失败不使用空目录代替', async () => {
    const client = createConsoleQueryClient()
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(Response.json({ detail: '合成撤权' }, { status: 403 }))
      .mockResolvedValueOnce(Response.json({ detail: '合成错误' }, { status: 503 })))
    await expect(client.fetchQuery(catalogOptions)).rejects.toMatchObject({ status: 403, message: '合成撤权' })
    expect(isAccessDenied(client.getQueryState(catalogOptions.queryKey)?.error)).toBe(true)
    await expect(apiData('/api/inbox/conversations')).rejects.toMatchObject({ status: 503, message: '合成错误' })
    client.clear()
  })

  test('并发首屏第二页撤权优先于第一页普通错误，抹掉同线程缓存', async () => {
    const client = createConsoleQueryClient()
    const options = initialThreadOptions(conversation('test', 'private'))
    client.setQueryData(options.queryKey, { messages: [message(2)], older: null, secondPageError: null })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(Response.json({ detail: '普通失败' }, { status: 500 }))
      .mockResolvedValueOnce(Response.json({ detail: '合成撤权' }, { status: 403 })))
    await expect(client.fetchQuery({ ...options, staleTime: 0 })).rejects.toMatchObject({ status: 403 })
    expect(client.getQueryData(options.queryKey)).toBeUndefined()
    client.clear()
  })

  test('权威空首屏胜过较早分页取到的旧记录', async () => {
    const client = createConsoleQueryClient()
    const options = initialThreadOptions(conversation('test', 'private'))
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(Response.json({ messages: [], next_before_id: null }))
      .mockResolvedValueOnce(Response.json({ messages: [message(2)], next_before_id: 2 })))
    await expect(client.fetchQuery(options)).resolves.toEqual({ messages: [], older: null, secondPageError: null })
    client.clear()
  })

  test('增量关闭时仍由既有 timeline 投递帧更新已打开会话；其它会话 inbox 或 round 不推动消息请求', () => {
    const entry = conversation('scope', 'private')
    const wrongKey = { ...entry.key, temporary_group_id: 'not-this-scope' }
    expect(threadChanges(entry, { type: 'event', topic: 'inbox', data: { conversation: wrongKey } })).toBe(false)
    expect(threadChanges(entry, { type: 'event', topic: 'inbox', data: { conversation: entry.key } })).toBe(true)
    expect(threadChanges(entry, { type: 'event', topic: 'timeline', data: { event_type: 'reply_delivered' } })).toBe(true)
    expect(threadChanges(entry, { type: 'event', topic: 'timeline', data: { event_type: 'judgment' } })).toBe(false)
    expect(threadChanges(entry, { type: 'event', topic: 'round', data: { active: true, conversation: entry.key } })).toBe(false)
    expect(threadChanges(entry, { type: 'event', topic: 'resync' })).toBe(true)
  })

  test('局部更新原位替换，缺口须重载，两种来源的相同编号分别保留', () => {
    const current = { messages: [message(5, 'timeline'), message(5)], older: { beforeId: 5, beforeSource: 'timeline' as const }, secondPageError: null }
    const appended = mergeLatest(current, { messages: [message(6), { ...message(5), content: '更新' }], next_before_id: null })
    expect(appended?.messages.map(threadMessageKey)).toEqual(['timeline:5', 'inbox:5', 'inbox:6'])
    expect(appended?.messages[1].content).toBe('更新')
    expect(appended?.older).toEqual(current.older)
    expect(mergeLatest(current, { messages: Array.from({ length: 50 }, (_, index) => message(70 - index)), next_before_id: 21 })).toBeNull()
    expect(mergeOlder(current, { messages: [message(5, 'timeline'), message(4, 'timeline')], next_before_id: null })
      .messages.map(threadMessageKey)).toEqual(['timeline:4', 'timeline:5', 'inbox:5'])
    expect(mergeLatest(current, { messages: [], next_before_id: null })?.messages).toEqual([])
  })

  test('媒体只能使用已选会话、原件自己的完整范围和实际图片位置', () => {
    const entry = conversation('test', 'private')
    const item = { ...message(7), conversation: entry.key, sender_id: 'synthetic-actor', attachments: [{ kind: 'image' }] }
    const image = mediaPath(entry, item, 'image', 0)
    expect(image).toBe('/api/inbox/messages/7/images/0?platform=qq&account_id=synthetic-bot&kind=private&recipient_id=test')
    expect(mediaPath(entry, { ...item, source: 'timeline' }, 'image', 0)).toBeNull()
    expect(mediaPath(entry, { ...item, conversation: { ...entry.key, temporary_group_id: 'other-group' } }, 'image', 0)).toBeNull()
    expect(mediaPath(entry, item, 'image', 1)).toBeNull()
    expect(mediaPath({ archive: 'timeline', name: '旧记录' }, item, 'avatar')).toBeNull()
    expect(mediaPath(entry, { ...item, event_type: 'poke_notice' }, 'avatar')).toBeNull()
  })

  test('用户头像使用稳定身份地址，目录和消息区共享地址且会话与发送者隔离', () => {
    const entry = conversation('peer-1', 'private', { avatar_message_id: 90 })
    const first = { ...message(7), conversation: entry.key, sender_id: 'peer-1' }
    const second = { ...message(8), conversation: entry.key, sender_id: 'peer-1' }
    const expected = '/api/inbox/conversations/avatar?platform=qq&account_id=synthetic-bot&kind=private&recipient_id=peer-1&sender_id=peer-1'
    expect(mediaPath(entry, first, 'avatar')).toBe(expected)
    expect(mediaPath(entry, second, 'avatar')).toBe(expected)
    expect(mediaPath(entry, { ...second, sender_id: 'peer-2' }, 'avatar')).not.toBe(expected)
    const otherConversation = conversation('peer-2', 'private')
    expect(mediaPath(otherConversation, { ...second, conversation: otherConversation.key }, 'avatar')).not.toBe(expected)

    for (const item of [undefined, first]) {
      const markup = renderToStaticMarkup(<InboxAvatar entry={entry} name="合成人物" message={item} />)
      expect(markup).toContain(`src="${expected.replaceAll('&', '&amp;')}"`)
      expect(markup).toContain('loading="lazy"')
    }
  })

  test('同一原件按视图分别读取图片字节和说明 JSON', async () => {
    type Reply = EndpointResponse<'GET /api/inbox/messages/{identifier}/images/{position}'>
    type Description = Exclude<Reply, Blob>
    expectTypeOf<Reply>().toEqualTypeOf<Blob | {
      description: string | null
      source: 'vlm' | 'emoji_catalog' | null
      reason: 'missing' | 'failed' | null
      origin?: 'catalog' | 'direct' | 'exact' | 'legacy' | 'labels' | 'none'
      vlm_available?: boolean
    }>()
    const entry = conversation('peer', 'private')
    const path = mediaPath(entry, {
      ...message(7), conversation: entry.key, attachments: [{ kind: 'image', is_emoji: false }],
    }, 'image', 0)!
    const bytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47])
    const caption: Description = { description: '合成图片', source: 'vlm', reason: null }
    const fetch = vi.fn().mockResolvedValueOnce(new Response(bytes, { headers: { 'Content-Type': 'image/png' } }))
      .mockResolvedValueOnce(Response.json(caption))
    vi.stubGlobal('fetch', fetch)
    const signal = new AbortController().signal
    const { blob } = await makeMediaSession().load(path, 'image', signal)
    expect(blob.type).toBe('image/png')
    expect(new Uint8Array(await blob.arrayBuffer())).toEqual(bytes)
    await expect(apiData<Description>(`${path}&view=description`, { signal })).resolves.toEqual(caption)
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([path, `${path}&view=description`])
  })

  test('切换会话复用已读媒体，撤销单个会话仅失效其图片，30 秒后重新核验', async () => {
    const entries = [conversation('first', 'private'), conversation('second', 'private')]
    const paths = entries.map((entry, i) => mediaPath(entry, {
      ...message(i + 1), conversation: entry.key, attachments: [{ kind: 'image', is_emoji: false }],
    }, 'image', 0)!)
    const fetch = vi.fn(async () => new Response(new Blob(['synthetic'], { type: 'image/png' })))
    vi.stubGlobal('fetch', fetch)
    let now = 0
    const clock = vi.spyOn(performance, 'now').mockImplementation(() => now)
    const signal = new AbortController().signal
    inboxMediaSession.clear()
    try {
      for (const path of [paths[0], paths[1], paths[0]]) await inboxMediaSession.load(path, 'image', signal)
      expect(fetch).toHaveBeenCalledTimes(2)
      inboxMediaSession.clear(entries[1].key)
      for (const path of paths) await inboxMediaSession.load(path, 'image', signal)
      expect(fetch).toHaveBeenCalledTimes(3)
      now = 30_001
      await inboxMediaSession.load(paths[0], 'image', signal)
      expect(fetch).toHaveBeenCalledTimes(4)
    } finally {
      inboxMediaSession.clear()
      clock.mockRestore()
    }
  })

  test('媒体缓存不续期，撤销后拒绝迟到图像，普通404不会成为私图缓存', async () => {
    const path = '/api/inbox/messages/7/images/0?platform=qq'
    const makePicture = () => new Response(new Blob(['synthetic'], { type: 'image/png' }))
    const denied = () => Response.json({ detail: '不可访问' }, { status: 404 })
    const media = makeMediaSession()
    let finish!: (response: Response) => void
    const fetch = vi.fn().mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve }))
      .mockImplementationOnce(async () => makePicture()).mockImplementationOnce(async () => denied())
    vi.stubGlobal('fetch', fetch)
    const abort = new AbortController()
    const pending = media.load(path, 'image', abort.signal)
    await Promise.resolve()
    media.clear()
    finish(makePicture())
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    const active = new AbortController().signal
    const item = await media.load(path, 'image', active)
    expect((await media.load(path, 'image', active)).expires).toBe(item.expires)
    expect(fetch).toHaveBeenCalledTimes(2)
    media.clear()
    await expect(media.load(path, 'image', active)).rejects.toMatchObject({
      status: 404, message: '这个会话中的图片暂不可读取。',
    })
    expect(fetch).toHaveBeenCalledTimes(3)
  })

  test('媒体 401 只使发出请求时的登录失效，已取消的请求也不退出', async () => {
    const path = '/api/inbox/messages/7/images/0?platform=qq'
    const unauthorized = () => Response.json({ detail: '会话失效' }, { status: 401 })
    let finish!: (response: Response) => void
    const fetch = vi.fn(async (input: string) => {
      if (input === '/api/status') return Response.json({ must_change_password: false })
      if (input === '/api/login' || input === '/api/logout') return Response.json({ ok: true })
      return new Promise<Response>(resolve => { finish = resolve })
    })
    vi.stubGlobal('fetch', fetch)
    await refreshAuth()
    const media = makeMediaSession()
    const active = new AbortController().signal

    const previous = media.load(path, 'image', active)
    await Promise.resolve()
    await logout()
    await login('synthetic')
    finish(unauthorized())
    await expect(previous).rejects.toMatchObject({ status: 401 })
    expect(getAuth()).toEqual({ mode: 'ready' })

    const controller = new AbortController()
    const cancelled = media.load(path, 'image', controller.signal)
    await Promise.resolve()
    controller.abort()
    finish(unauthorized())
    await expect(cancelled).rejects.toMatchObject({ name: 'AbortError' })
    expect(getAuth()).toEqual({ mode: 'ready' })

    const current = media.load(path, 'image', active)
    await Promise.resolve()
    finish(unauthorized())
    await expect(current).rejects.toMatchObject({ status: 401 })
    expect(getAuth()).toEqual({ mode: 'login', message: '登录已失效，请重新登录。' })
    expect(fetch.mock.calls.filter(([input]) => input === '/api/status')).toHaveLength(2)
  })

  test('排队中的图片取消后立即退出，空出的槽位交给下一个请求', async () => {
    const requests: Array<(response: Response) => void> = []
    const fetch = vi.fn(() => new Promise<Response>(resolve => { requests.push(resolve) }))
    vi.stubGlobal('fetch', fetch)
    const media = makeMediaSession()
    const signal = new AbortController().signal
    const path = (id: number) => `/api/inbox/messages/${id}/images/0`
    const picture = () => new Response(new Blob(['synthetic'], { type: 'image/png' }))
    const active = [1, 2, 3].map(id => media.load(path(id), 'image', signal))
    const controller = new AbortController()
    const waiting = media.load(path(4), 'image', controller.signal).catch((error: Error) => error.name)
    const following = media.load(path(5), 'image', signal)
    controller.abort()

    expect(await Promise.race([waiting, new Promise(resolve => setTimeout(() => resolve('still queued'), 0))]))
      .toBe('AbortError')
    expect(fetch).toHaveBeenCalledTimes(3)
    requests[0](picture())
    await active[0]
    await vi.waitFor(() => expect(fetch.mock.calls).toHaveLength(4))
    for (const finish of requests.slice(1)) finish(picture())
    await Promise.all([...active, following])
  })

  test('成功响应里的非图片内容会提示错误且不进入缓存', async () => {
    const path = '/api/inbox/messages/7/images/0?platform=qq'
    const fetch = vi.fn(async () => Response.json({ synthetic: true }))
    vi.stubGlobal('fetch', fetch)
    const media = makeMediaSession()
    const signal = new AbortController().signal
    await expect(media.load(path, 'image', signal)).rejects.toThrow('服务未返回支持的图片。')
    await expect(media.load(path, 'image', signal)).rejects.toThrow('服务未返回支持的图片。')
    expect(fetch).toHaveBeenCalledTimes(2)
  })
})
