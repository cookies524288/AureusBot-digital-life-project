import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { ApiError } from '../lib/api'
import { createConsoleQueryClient, queryKeys } from '../lib/query'
import { readOverviewRound, watchOverviewRound } from './overview'
import { applyOverviewBoardLayout, computeMasonryLayout } from './overview-layout'
import { StatusEmitter } from './overview-motion'
import { PlannerUiPanel } from './planner-ui-panel'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const roundKey = [...queryKeys.overview, 'live-round']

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

const overviewStyles = readFileSync(new URL('./overview.css', import.meta.url), 'utf8')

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
  expect(chatMarkup).toContain('QQ · 群聊')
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

test('applyOverviewBoardLayout assigns, updates on append, and clears masonry properties in single column', () => {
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

  expect(applyOverviewBoardLayout(board as unknown as HTMLElement)).toBe(true)
  expect(board.dataset.layout).toBe('masonry')
  expect(first.style.getPropertyValue('--ov-col')).toBe('1')
  expect(first.style.getPropertyValue('--ov-row-start')).toBe('1')
  expect(first.style.getPropertyValue('--ov-row-span')).toBe('200')
  expect(second.style.getPropertyValue('--ov-col')).toBe('2')
  expect(second.style.getPropertyValue('--ov-row-start')).toBe('1')
  expect(second.style.getPropertyValue('--ov-row-span')).toBe('100')
  expect(hidden.style.getPropertyValue('--ov-col')).toBe('')
  expect(third.style.getPropertyValue('--ov-col')).toBe('2')
  expect(third.style.getPropertyValue('--ov-row-start')).toBe('121')
  expect(third.style.getPropertyValue('--ov-row-span')).toBe('140')

  // Repeating the same measurement is a no-op so ResizeObserver loops settle immediately.
  expect(applyOverviewBoardLayout(board as unknown as HTMLElement)).toBe(false)

  // Newly appended cards are packed into the shorter column automatically.
  const appended = new StubHtmlElement({ offsetHeight: 90 })
  board.children.push(appended)
  expect(applyOverviewBoardLayout(board as unknown as HTMLElement)).toBe(true)
  expect(appended.style.getPropertyValue('--ov-col')).toBe('1')
  expect(appended.style.getPropertyValue('--ov-row-start')).toBe('221')
  expect(appended.style.getPropertyValue('--ov-row-span')).toBe('90')

  // Single-column mode clears masonry dataset and inline grid placement.
  board.computed = { gridTemplateColumns: '360px', columnGap: '14px' }
  expect(applyOverviewBoardLayout(board as unknown as HTMLElement)).toBe(true)
  expect('layout' in board.dataset).toBe(false)
  for (const child of [first, second, third, appended]) {
    expect(child.style.getPropertyValue('--ov-col')).toBe('')
    expect(child.style.getPropertyValue('--ov-row-start')).toBe('')
    expect(child.style.getPropertyValue('--ov-row-span')).toBe('')
  }
})

test('overview stylesheet uses unified .ov-board masonry without manual column wrappers', () => {
  expect(overviewStyles).toContain('.ov-board')
  expect(overviewStyles).toContain(".ov-board[data-layout='masonry']")
  expect(overviewStyles).not.toContain('.ov-cols')
  expect(overviewStyles).not.toContain(':nth-child(even)')
})
