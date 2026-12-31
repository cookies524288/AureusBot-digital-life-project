import { expect, test } from 'vitest'

import { clearFeedSpace, restoreShorterFeed } from './Templates'

test('消息流缩短时先用实际滚动范围，只在空间不足时补到原距底距离', () => {
  const style = { minBlockSize: '', justifyContent: '' }
  const viewport = {
    firstElementChild: { style },
    clientHeight: 400,
    scrollHeight: 1500,
    scrollTop: 0,
    scrollTo({ top }: ScrollToOptions) { this.scrollTop = top ?? 0 },
  }
  const area = viewport as unknown as HTMLElement
  const saved = { top: 700, bottom: 800 }
  expect(restoreShorterFeed(area, saved)).toBe(true)
  expect(viewport.scrollTop).toBe(300)
  expect(style.minBlockSize).toBe('')

  viewport.scrollHeight = viewport.clientHeight
  for (const bottom of [800, 600]) {
    expect(restoreShorterFeed(area, { top: 300, bottom })).toBe(true)
    expect(viewport.scrollTop).toBe(0)
    expect(style.minBlockSize).toBe(`calc(100% + ${bottom}px)`)
    expect(style.justifyContent).toBe('flex-end')
  }
  viewport.scrollHeight = 2000
  expect(restoreShorterFeed(area, saved)).toBe(false)
  expect(style.minBlockSize).toBe('')
  expect(style.justifyContent).toBe('')
  viewport.scrollHeight = viewport.clientHeight
  restoreShorterFeed(area, saved)
  clearFeedSpace(area)
  expect(style.minBlockSize).toBe('')
})
