import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { ICON_PATHS } from '../../../ui/icons/registry'
import type { Emoji } from './emoji-api'
import type { EmojiCatalog } from './emoji-data'
import { availability, approvalDisabled, EmojiCoverage, EmojiEditor, EmojiRows } from './emoji-view'

const emoji: Emoji = {
  id: 17, entry_key: `asset:${'a'.repeat(64)}`, emoji_hash: 'a'.repeat(64), format: 'png', description: '合成表情',
  emotion: '笑', query_count: 7, usage_count: 2, record_time: 1, register_time: null, last_used_time: null,
  is_registered: false, is_banned: false, status: 'known', review: 'unreviewed', waiting_registration: false, registration_block_reason: null,
}

function catalogOf(rows: Emoji[], selected = new Map<number, string>()): EmojiCatalog {
  return {
    rows, stats: {}, selected, gridSize: 'medium', view: 'grid',
    list: { isPending: false, error: null },
    select: vi.fn(), refresh: vi.fn(),
  } as unknown as EmojiCatalog
}

function renderRows(rows: Emoji[], selected?: Map<number, string>, stats?: EmojiCatalog['stats']) {
  const client = new QueryClient()
  return renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(EmojiRows, {
    catalog: { ...catalogOf(rows, selected), ...(stats && { stats }) }, open: vi.fn(), edit: vi.fn(), refreshStats: vi.fn(),
  })))
}

afterEach(() => vi.unstubAllGlobals())

test('An empty sticker search shows just the result heading', () => {
  const html = renderRows([])
  expect(html).toContain('没有符合条件的表情包')
  expect(html).not.toContain('ui-empty-desc')
})

test.each([['  ', '待识别'], ['合成表情', '已识别']])('Sticker recognition depends on the description %s', (description, status) => {
  const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
    <EmojiEditor emoji={{ ...emoji, description, emotion: '' }} close={vi.fn()} />
  </QueryClientProvider>)
  expect(html).toContain(`>${status}<`)
  expect(html).toContain('多个标签用逗号分隔')
  expect(html).not.toContain('清空标签')
  expect(html).toMatch(/<button[^>]*data-decision="cancel"[^>]*><span data-button-face="">取消<\/span><\/button>/)
  expect(html).toMatch(/<button[^>]*aria-label="保存"[^>]*><span data-button-face=""><svg/)
})

test('Gallery cards have a status, selection and three quick actions', () => {
  const markup = renderRows([emoji])
  expect(markup).toContain('aria-label="表情包列表"')
  expect(markup).toContain('待审核')
  expect(markup).toContain('data-tooltip="待审核，当前不可用（待登记）"')
  expect(markup).toContain('>待登记<')
  expect(markup).toContain('aria-label="选择表情包 #17"')
  expect(markup).toContain('aria-label="审批表情包 #17"')
  for (const [action, title, icon] of [['编辑', '编辑', 'edit'], ['封禁', '封禁', 'ban'], ['通过', '通过并登记', 'check']] as const) {
    const content = markup.split('</button>').find(button =>
      button.includes(`aria-label="${action}表情包 #17"`) && button.includes(`data-tooltip="${title}"`))
    expect(content).toContain(`<path d="${ICON_PATHS[icon]}"`)
    expect(content).not.toContain(`>${action}<`)
  }
  expect(markup).toContain('aria-label="查看表情包 #17"')
  expect(markup).toContain('收集 7 次</span><span class="ui-asset-counts">使用 2 次')
})

test('A pending page keeps the old card visible and disables its selection and review controls', () => {
  const catalog = catalogOf([emoji])
  const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
    <EmojiRows catalog={{ ...catalog, list: { ...catalog.list, isPlaceholderData: true } as EmojiCatalog['list'] }}
      open={vi.fn()} edit={vi.fn()} refreshStats={vi.fn()} />
  </QueryClientProvider>)
  expect(html).toContain('合成表情')
  expect(html).toMatch(/aria-label="表情包列表"[^>]*aria-busy="true"[^>]*inert=""/)
  for (const action of ['选择', '编辑', '封禁', '通过']) {
    expect(html).toMatch(new RegExp(`aria-label="${action}表情包 #17"[^>]*disabled=""`))
  }
})

test('Actions and full details are outside the image without nested controls', () => {
  const markup = renderRows([emoji])
  const figure = markup.slice(markup.indexOf('ui-asset-frame'), markup.indexOf('</figure>'))
  expect(figure).not.toMatch(/ui-asset-(actions|pick|info)/)
  const buttons = [...markup.matchAll(/<button\b[^>]*aria-label="([^"]+)"[^>]*>([\s\S]*?)<\/button>/g)]
  expect(buttons.map(match => match[1])).toEqual(['查看表情包 #17', '表情包 #17 完整信息', '编辑表情包 #17', '封禁表情包 #17', '通过表情包 #17'])
  for (const [, label, content] of buttons) {
    expect(content, `${label} 内不应再嵌按钮或输入框`).not.toMatch(/<(?:button|input|select|textarea)\b/)
  }
  const imageButton = buttons[0][2]
  expect(imageButton).not.toContain('选择表情包')
  expect(markup.indexOf('ui-asset-pick')).toBeGreaterThan(markup.indexOf('</figure>'))
})

test('等待登记、封禁与已审批状态都会出现在角标里', () => {
  const waiting = renderRows([{ ...emoji, waiting_registration: true, registration_block_reason: 'missing_description' }])
  expect(waiting).toContain('缺少描述，待登记')
  expect(waiting).toContain('>待识别<')
  const banned = renderRows([{ ...emoji, is_banned: true, review: 'rejected' }])
  expect(banned).toContain('已拒绝')
  expect(banned).toContain('已封禁')
  expect(banned).toContain('>已封禁<')
})

test('选中卡片带高亮标记，勾选框反映已选状态', () => {
  const markup = renderRows([emoji], new Map([[17, emoji.entry_key]]))
  expect(markup).toContain('data-selected="true"')
  expect(markup).toMatch(/aria-label="选择表情包 #17"[^>]*checked=""/)
})

test('Detail review still supports distinct approval and rejection', () => {
  expect(approvalDisabled(emoji, false)).toEqual({ reject: false, approve: false })
  expect(approvalDisabled({ ...emoji, emoji_hash: '' }, false)).toEqual({ reject: true, approve: true })
  expect(approvalDisabled({ ...emoji, review: 'approved' }, false)).toEqual({ reject: false, approve: true })
  expect(approvalDisabled({ ...emoji, review: 'rejected' }, false)).toEqual({ reject: true, approve: false })
  expect(approvalDisabled(emoji, true)).toEqual({ reject: true, approve: true })
})

test('The card checkmark requires a recognized, eligible sticker with a free slot', () => {
  const disabled = /aria-label="通过表情包 #17"[^>]*disabled=""/
  const banDisabled = /aria-label="封禁表情包 #17"[^>]*disabled=""/
  for (const change of [
    { status: 'unknown', description: '' }, { emoji_hash: '' }, { review: 'rejected' },
    { status: 'adopted', is_registered: true }, { status: 'discarded', is_banned: true },
  ] as const) expect(renderRows([{ ...emoji, ...change }])).toMatch(disabled)
  const approved = { ...emoji, review: 'approved' as const, waiting_registration: true }
  const stats = (adopted: number) => ({ data: { data: { adopted, registration_limit: 1, review_auto_register: false } } }) as EmojiCatalog['stats']
  expect(renderRows([approved], undefined, stats(0))).not.toMatch(disabled)
  expect(renderRows([approved], undefined, stats(1))).toMatch(disabled)
  expect(renderRows([{ ...emoji, is_banned: true }])).toMatch(banDisabled)
  expect(renderRows([{ ...approved, is_registered: true }])).not.toMatch(banDisabled)
})

test('coverage shows the independent sample and per-route axes and hides stale results', () => {
  const display = (isFetching: boolean) => renderToStaticMarkup(<EmojiCoverage catalog={{
    stats: {}, coverageRequested: true, coverage: { isFetching, data: { data: { vector_coverage: {
      sendable_count: 500, sample_count: 50, routes: [
        { kind: 'emoji_emotion', route: 1, established: 20, eligible: 300 },
        { kind: 'emoji_content', route: 2, established: 50, eligible: 500 },
        { kind: 'emoji_image', route: null, established: null, eligible: 500 },
      ],
    } } } },
  } as unknown as EmojiCatalog} />)
  const markup = display(false)
  expect(markup).toContain('<dt>候选样本上限</dt><dd>50</dd>')
  expect(markup).toMatch(/<dt>情绪向量<\/dt><dd>.*?路线 1<\/span>.*?>20 \/ 300<\/p>.*?<\/dd>/)
  expect(markup).toMatch(/<dt>内容向量<\/dt><dd>.*?路线 2<\/span>.*?>50 \/ 500<\/p>.*?<\/dd>/)
  expect(markup).toContain('<dt>图片向量</dt><dd>没有适用的已接管模型</dd>')
  expect(display(true)).not.toContain('20 / 300')
  expect(display(true)).toContain('class="ui-loading-dots"')
  expect(markup).not.toContain('class="ui-loading-dots"')
})

test('The approval badge does not override sendability or capacity', () => {
  const waiting = { ...emoji, review: 'approved' as const, waiting_registration: true }
  const stats = (adopted: number) => ({ data: { data: { adopted, registration_limit: 1, review_auto_register: false } } }) as EmojiCatalog['stats']
  expect(renderRows([waiting], undefined, stats(1))).toContain('不可用（登记已满）')
  expect(renderRows([waiting], undefined, stats(1))).toContain('>登记已满<')
  expect(renderRows([waiting], undefined, stats(0))).toContain('不可用（自动登记已关）')
  expect(renderRows([{ ...waiting, is_banned: true }])).toContain('不可用（已封禁）')
  expect(renderRows([{ ...emoji, is_registered: true, review: 'rejected' }])).toContain('不可用（已拒绝，仍占名额）')
  expect(renderRows([{ ...emoji, is_registered: true }])).toContain('>可用<')
  expect(availability({ ...emoji, is_registered: true }, undefined, new Error('原件不存在。'))).toBe('原件未能确认')
})
