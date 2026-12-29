import { readFileSync } from 'node:fs'
import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { ApiError } from '../lib/api'
import { createConsoleQueryClient, queryKeys } from '../lib/query'
import Overview, { readOverviewRound, watchOverviewRound } from './overview'
import { applyPackedLayout, computeMasonryLayout } from '../ui/PackedBoard'
import { StatusEmitter } from '../ui/StatusEmitter'
import { PlannerUiPanel } from './planner-ui-panel'

vi.mock('@tanstack/react-router', async importOriginal => ({
  ...await importOriginal<typeof import('@tanstack/react-router')>(),
  Link: () => null,
}))

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const roundKey = [...queryKeys.overview, 'live-round']

test('首读预留摘要、调用和动态位置，完成后按内容排版，快捷入口始终在末尾', () => {
  const client = createConsoleQueryClient()
  const render = () => renderToStaticMarkup(<QueryClientProvider client={client}><Overview /></QueryClientProvider>)
  const slots = () => [...render().matchAll(/<(?:article|nav)[^>]*aria-label="([^"]+)"/g)]
    .map(([, title]) => title)
  const primary = ['运行状态', '精力', '状态摘要', '调用详情', '最近动态', '常用页面']
  try {
    expect(slots()).toEqual(primary)
    expect(render()).toContain('aria-label="刷新最近动态"')
    expect(render()).toContain('正在读取状态摘要…')
    expect(render()).toContain('正在读取活动…')
    expect(render()).toContain('正在读取动态…')
    client.setQueryData([...queryKeys.timeline, 'overview-recent'], { records: [] })
    expect(slots()).toEqual(primary)
    expect(render()).toContain('正在读取状态摘要…')
    expect(render()).not.toMatch(/正在读取活动|正在读取动态/)
    client.setQueryData([...queryKeys.overview, 'snapshot'], { state_text: '', thinking: false })
    expect(slots()).toEqual(['运行状态', '精力', '调用详情', '最近动态', '常用页面'])
    expect(render()).not.toContain('正在读取状态摘要…')
    client.setQueryData([...queryKeys.overview, 'snapshot'], {
      state_text: '第一行\n第二行', energy_level: 0.7, thinking: true,
      planner_ui_state: { mode: 'idle', unread_total: 1 }, current_task: '合成任务'.repeat(100),
    })
    expect(slots()).toEqual(['运行状态', '精力', '状态摘要', '调用详情', '聊天界面', '最近动态', '常用页面'])
    expect(render()).toContain('合成任务'.repeat(100))
    expect(render()).not.toMatch(/aria-label="(?:刷新|重试)调用详情"/)
  } finally {
    client.clear()
  }
})

function renderOverview(lines: string[], currentTask = '', energy: number | null = null) {
  const client = createConsoleQueryClient()
  client.setQueryData([...queryKeys.overview, 'snapshot'], {
    state_text: lines.join('\n'), current_task: currentTask, thinking: false,
    energy_level: energy, energy_tier: energy === null ? '不限' : '节省',
  })
  try {
    return renderToStaticMarkup(<QueryClientProvider client={client}><Overview /></QueryClientProvider>)
  } finally {
    client.clear()
  }
}

test.each([
  ['待机', '我现在在待机。', '没有数据'],
  ['', '我现在待机中。', '回复：没有数据'],
])('总览隐藏重复待机和缺失信心，补充状态仍折叠：%s', (task, statement, confidence) => {
  const markup = renderOverview([statement, '精力 不限（没设月度上限），信心 ' + confidence,
    '疲劳 0%', '记忆召回', '信心 没有数据', '心情 +0.3'], task)
  expect(markup).toContain('>空闲<')
  expect(markup).toContain('>不限<')
  expect(markup).not.toMatch(/当前任务|待机|没设月度上限|信心/)
  expect(markup).toMatch(/疲劳 0%.*<details.*更多状态（2）.*记忆召回.*心情 \+0.3.*<\/details>/)
})

test('总览仅过滤标准读数，保留零信心、任务说明与失败原因', () => {
  const confidence = '信心 回复：0%，根据最近 2 次（样本不足）'
  const markup = renderOverview(['我现在在待机。但有障碍：精力低电量。',
    '精力 0%（节省档），' + confidence, '精力 状态读取失败。'], '待机检查', 0)
  expect(markup).toMatch(/当前任务.*待机检查/)
  expect(markup).toContain('我现在在待机。但有障碍：精力低电量。')
  expect(markup).toContain(confidence)
  expect(markup).toContain('精力 状态读取失败。')
  expect(markup).toMatch(/>0%<.*节省档/)
  expect(markup).not.toContain('精力 0%（节省档）')
})

test('纯待机没有空白摘要，有信心时即使精力不限仍展示信心', () => {
  const idle = ['我现在待机中。', '精力 不限（没设月度上限），信心 没有数据']
  expect(renderOverview(idle)).not.toMatch(/状态摘要|暂无状态记录|当前任务/)
  expect(renderOverview(['精力 不限（没设月度上限），信心 探索：75%，根据最近 4 次']))
    .toMatch(/状态摘要.*信心 探索：75%，根据最近 4 次/)
})

test('运行状态仅在读取失败时提供重试，保留重启提示和最近动态刷新', async () => {
  const client = createConsoleQueryClient()
  const key = [...queryKeys.overview, 'snapshot']
  const render = () => renderToStaticMarkup(<QueryClientProvider client={client}><Overview /></QueryClientProvider>)
  const snapshot = { state_text: '', thinking: false, restart_required: true }
  try {
    client.setQueryData(key, snapshot)
    const healthy = render()
    expect(healthy).toContain('配置待重启')
    expect(healthy).toContain('aria-label="刷新最近动态"')
    expect(healthy).not.toMatch(/aria-label="(?:刷新|重试)运行状态"/)
    await expect(client.fetchQuery({
      queryKey: key, staleTime: 0, queryFn: async () => { throw new ApiError(504, '合成超时') },
    })).rejects.toThrow('合成超时')
    expect(render()).toContain('aria-label="重试运行状态"')
    client.setQueryData(key, { ...snapshot, restart_required: false })
    expect(render()).not.toMatch(/(?:刷新|重试)运行状态|配置待重启/)
  } finally {
    client.clear()
  }
})

test('总览只累计已完成的实时请求，同一时刻的失败、超时和取消分别处理', async () => {
  vi.useFakeTimers()
  const client = createConsoleQueryClient()
  const warn = vi.fn()
  const stop = watchOverviewRound(client, warn)
  const fail = (queryKey = roundKey) => client.fetchQuery({
    queryKey, staleTime: 0, queryFn: async () => { throw new ApiError(500, '合成故障') },
  })
  vi.stubGlobal('fetch', (_path: string, init: RequestInit) => new Promise((_resolve, reject) => {
    init.signal!.addEventListener('abort', () => reject(init.signal!.reason), { once: true })
  }))
  const sample = () => client.fetchQuery({
    queryKey: roundKey, staleTime: 0, queryFn: ({ signal }) => readOverviewRound(signal),
  })
  try {
    await expect(fail()).rejects.toThrow('合成故障')
    await expect(fail([...queryKeys.overview, 'snapshot'])).rejects.toThrow('合成故障')
    await expect(fail([...queryKeys.timeline, 'overview-recent'])).rejects.toThrow('合成故障')
    const cancelled = sample().catch(error => error)
    await client.cancelQueries({ queryKey: roundKey, exact: true })
    await cancelled
    await expect(fail()).rejects.toThrow('合成故障')
    const timed = sample().catch(error => error)
    await vi.advanceTimersByTimeAsync(4999)
    expect(warn).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(await timed).toMatchObject({ message: '实时读取超时。' })
    expect(warn.mock.calls).toEqual([['实时读取超时。']])
    const retry = sample().catch(error => error)
    expect(client.getQueryState(roundKey)?.error).toBeNull()
    await client.cancelQueries({ queryKey: roundKey, exact: true })
    await retry
    expect(warn).toHaveBeenCalledOnce()
    await expect(fail()).rejects.toThrow('合成故障')
    expect(warn).toHaveBeenLastCalledWith('合成故障')
    await client.fetchQuery({ queryKey: roundKey, queryFn: async () => ({ active: true }) })
    expect(warn).toHaveBeenLastCalledWith(null)
    await expect(fail()).rejects.toThrow('合成故障')
    expect(warn).toHaveBeenLastCalledWith(null)
  } finally {
    stop()
    client.clear()
  }
})

test.each([401, 403, 404])('总览撤权 %i 无需等待三次失败', async status => {
  const client = createConsoleQueryClient()
  const warn = vi.fn()
  const stop = watchOverviewRound(client, warn)
  try {
    await expect(client.fetchQuery({
      queryKey: roundKey, queryFn: async () => { throw new ApiError(status, '合成撤权') },
    })).rejects.toThrow('合成撤权')
    expect(warn.mock.calls).toEqual([['合成撤权']])
  } finally {
    stop()
    client.clear()
  }
})

const boardStyles = readFileSync(new URL('../ui/packed-board.css', import.meta.url), 'utf8')
const overviewStyles = readFileSync(new URL('../ui/emitter.css', import.meta.url), 'utf8')

test('总览星盘接入环境动效与材质包', () => {
  expect(renderToStaticMarkup(<StatusEmitter state="idle" />)).toContain('data-motion-slot="ambient-orbit"')
  for (const slot of ['star', 'wave', 'ring']) expect(overviewStyles).toContain(`var(--mat-overview-${slot}-color)`)
  expect(overviewStyles).not.toContain('@keyframes')
})

test('总览显示大厅、聊天窗口及空闲状态和完整未读数', () => {
  const idle = { mode: 'idle', platform: null, kind: null, conversation_name: null, unread_total: 0 } as const
  const idleMarkup = renderToStaticMarkup(<PlannerUiPanel state={idle} />)
  expect(idleMarkup).toContain('空闲')
  expect(idleMarkup).toContain('全局未读 0 条')

  const lobbyMarkup = renderToStaticMarkup(<PlannerUiPanel state={{ ...idle, mode: 'lobby', unread_total: 126 }} />)
  expect(lobbyMarkup).toContain('在大厅浏览')
  expect(lobbyMarkup).toContain('全局未读 126 条')
  expect(lobbyMarkup).toContain('data-tone="danger"')

  const chatMarkup = renderToStaticMarkup(<PlannerUiPanel state={{
    ...idle, mode: 'in_conversation', platform: 'qq', kind: 'group', conversation_name: '合成群聊',
  }} />)
  expect(chatMarkup).toContain('在「合成群聊」窗口中')
  expect(chatMarkup).toMatch(/>QQ<\/span>.*>群聊<\/span>/)
})

function stubStyle(initial: Record<string, string> = {}) {
  const properties = new Map(Object.entries(initial))
  return {
    getPropertyValue: (name: string) => properties.get(name) ?? '',
    setProperty: (name: string, value: string) => { properties.set(name, value) },
    removeProperty: (name: string) => { properties.delete(name) },
  }
}

class StubHtmlElement {
  children: StubHtmlElement[]
  dataset: Record<string, string>
  hidden: boolean
  clientWidth: number
  offsetHeight: number
  style: ReturnType<typeof stubStyle>
  computed: Record<string, string>

  constructor(options: {
    children?: StubHtmlElement[]
    hidden?: boolean
    clientWidth?: number
    offsetHeight?: number
    computed?: Record<string, string>
  } = {}) {
    this.children = options.children ?? []
    this.dataset = {}
    this.hidden = options.hidden ?? false
    this.clientWidth = options.clientWidth ?? 0
    this.offsetHeight = options.offsetHeight ?? 0
    this.style = stubStyle()
    this.computed = options.computed ?? { display: 'block' }
  }
}

test('computeMasonryLayout packs cards into the shortest column and appends new cards automatically', () => {
  // Status(220), Energy(120), Summary(180), CallDetails(360), PlannerUi(90), Impulse(160), Recent(180)
  const placements = computeMasonryLayout([220, 120, 180, 360, 90, 160, 180], 2, 20)
  expect(placements).toEqual([
    { column: 1, rowStart: 1, rowSpan: 220 },
    { column: 2, rowStart: 1, rowSpan: 120 },
    { column: 2, rowStart: 141, rowSpan: 180 },
    { column: 1, rowStart: 241, rowSpan: 360 },
    { column: 2, rowStart: 341, rowSpan: 90 },
    { column: 2, rowStart: 451, rowSpan: 160 },
    { column: 1, rowStart: 621, rowSpan: 180 },
  ])

  const withExtraCard = computeMasonryLayout([220, 120, 180, 360, 90, 160, 180, 100], 2, 20)
  expect(withExtraCard.slice(0, 7)).toEqual(placements)
  expect(withExtraCard[7]).toEqual({ column: 2, rowStart: 631, rowSpan: 100 })
})

test('computeMasonryLayout handles ties, empty input, zero heights, and single column', () => {
  expect(computeMasonryLayout([], 2, 20)).toEqual([])
  expect(computeMasonryLayout([100, 100, 50], 2, 16)).toEqual([
    { column: 1, rowStart: 1, rowSpan: 100 },
    { column: 2, rowStart: 1, rowSpan: 100 },
    { column: 1, rowStart: 117, rowSpan: 50 },
  ])
  expect(computeMasonryLayout([0, -5], 2, 20)).toEqual([
    { column: 1, rowStart: 1, rowSpan: 1 },
    { column: 2, rowStart: 1, rowSpan: 1 },
  ])
  expect(computeMasonryLayout([120, 80], 1, 20)).toEqual([
    { column: 1, rowStart: 1, rowSpan: 120 },
    { column: 1, rowStart: 1, rowSpan: 80 },
  ])
})

test('applyPackedLayout assigns, updates on append, and clears masonry properties in single column', () => {
  vi.stubGlobal('HTMLElement', StubHtmlElement)
  vi.stubGlobal('getComputedStyle', (node: StubHtmlElement) => node.computed)

  const first = new StubHtmlElement({ offsetHeight: 200 })
  const second = new StubHtmlElement({ offsetHeight: 100 })
  const hidden = new StubHtmlElement({ offsetHeight: 150, hidden: true })
  const third = new StubHtmlElement({ offsetHeight: 140 })
  const board = new StubHtmlElement({
    clientWidth: 1238,
    children: [first, second, hidden, third],
    computed: { gridTemplateColumns: '740px 478px', columnGap: '20px' },
  })

  expect(applyPackedLayout(board as unknown as HTMLElement)).toBe(true)
  expect(board.dataset.layout).toBe('masonry')
  expect(first.style.getPropertyValue('--packed-col')).toBe('1')
  expect(first.style.getPropertyValue('--packed-row-start')).toBe('1')
  expect(first.style.getPropertyValue('--packed-row-span')).toBe('200')
  expect(second.style.getPropertyValue('--packed-col')).toBe('2')
  expect(second.style.getPropertyValue('--packed-row-start')).toBe('1')
  expect(second.style.getPropertyValue('--packed-row-span')).toBe('100')
  expect(hidden.style.getPropertyValue('--packed-col')).toBe('')
  expect(third.style.getPropertyValue('--packed-col')).toBe('2')
  expect(third.style.getPropertyValue('--packed-row-start')).toBe('121')
  expect(third.style.getPropertyValue('--packed-row-span')).toBe('140')

  // Repeating the same measurement is a no-op so ResizeObserver loops settle immediately.
  expect(applyPackedLayout(board as unknown as HTMLElement)).toBe(false)

  // Newly appended cards are packed into the shorter column automatically.
  const appended = new StubHtmlElement({ offsetHeight: 90 })
  board.children.push(appended)
  expect(applyPackedLayout(board as unknown as HTMLElement)).toBe(true)
  expect(appended.style.getPropertyValue('--packed-col')).toBe('1')
  expect(appended.style.getPropertyValue('--packed-row-start')).toBe('221')
  expect(appended.style.getPropertyValue('--packed-row-span')).toBe('90')

  // The previous placement must not pin an existing card to the taller column.
  second.offsetHeight = 400
  expect(applyPackedLayout(board as unknown as HTMLElement)).toBe(true)
  expect(third.style.getPropertyValue('--packed-col')).toBe('1')
  expect(third.style.getPropertyValue('--packed-row-start')).toBe('221')
  expect(appended.style.getPropertyValue('--packed-col')).toBe('1')
  expect(appended.style.getPropertyValue('--packed-row-start')).toBe('381')
  expect(applyPackedLayout(board as unknown as HTMLElement)).toBe(false)

  // Single-column mode clears masonry dataset and inline grid placement.
  board.computed = { gridTemplateColumns: '360px', columnGap: '14px' }
  expect(applyPackedLayout(board as unknown as HTMLElement)).toBe(true)
  expect('layout' in board.dataset).toBe(false)
  for (const child of [first, second, third, appended]) {
    expect(child.style.getPropertyValue('--packed-col')).toBe('')
    expect(child.style.getPropertyValue('--packed-row-start')).toBe('')
    expect(child.style.getPropertyValue('--packed-row-span')).toBe('')
  }
  board.computed = { gridTemplateColumns: '740px 478px', columnGap: '20px' }
  expect(applyPackedLayout(board as unknown as HTMLElement)).toBe(true)
  expect(third.style.getPropertyValue('--packed-col')).toBe('1')
  expect(third.style.getPropertyValue('--packed-row-start')).toBe('221')
})

test('overview stylesheet uses unified .ui-packed-grid masonry without manual column wrappers', () => {
  expect(boardStyles).toContain('.ui-packed-grid')
  expect(boardStyles).toContain(".ui-packed-grid[data-layout='masonry']")
  expect(boardStyles).not.toContain('.ov-cols')
  expect(overviewStyles).not.toContain(':nth-child(even)')
})
