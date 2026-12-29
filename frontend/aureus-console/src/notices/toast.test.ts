import { beforeEach, expect, test } from 'vitest'

import { clearToasts, dismissNotices, getToasts, markToastLeaving, pushToast, subscribeToasts } from './toast'

beforeEach(() => clearToasts())

test('相同提示不重复入队，空消息忽略', () => {
  pushToast('连不上服务', 'error')
  pushToast('连不上服务', 'error')
  pushToast('')
  expect(getToasts()).toHaveLength(1)
  expect(getToasts()[0].count).toBe(2)
})

test('同一来源和操作只更新一张卡片，恢复只撤掉对应事件', () => {
  pushToast('读取失败', 'error', 'shell', 'read')
  const id = getToasts()[0].id
  pushToast('读取失败', 'error', 'shell', 'write')
  pushToast('读取失败', 'error', 'other', 'read')
  pushToast('状态不可用', 'error', 'shell', 'read')
  expect(getToasts()).toHaveLength(3)
  expect(getToasts()[0]).toMatchObject({ id, message: '状态不可用', count: 1 })
  dismissNotices('shell', 'read')
  expect(getToasts().map(item => item.leaving)).toEqual([true, false, false])
})

test('断连更新不打乱到达顺序，恢复时只标记对应事件', () => {
  for (const operation of ['一', '二', '三', '四']) pushToast(operation, 'error', 'shell', operation)
  pushToast('正在重连', 'error', 'connection')
  pushToast('连接不可用', 'error', 'connection', 'live', true)
  dismissNotices('shell', '三')
  expect(getToasts().map(item => item.message)).toEqual(['一', '二', '三', '四', '连接不可用'])
  expect(getToasts()[2].leaving).toBe(true)
  expect(getToasts()[4].permanent).toBe(true)
  clearToasts()
  expect(getToasts()).toHaveLength(0)
})

test('按类别关闭只让连接提示退场，别的错误不受影响', () => {
  pushToast('连接中断，正在重连…', '', 'connection')
  pushToast('保存失败', 'error')
  dismissNotices('connection')
  // 与旧壳一致：先标记 leaving 播放退场动画，动画结束后才移除。
  expect(getToasts().map(item => [item.message, item.leaving])).toEqual([
    ['连接中断，正在重连…', true],
    ['保存失败', false],
  ])
})

test('正在退场的提示不阻塞同一提示再次出现', () => {
  pushToast('已保存', 'ok')
  markToastLeaving(getToasts()[0].id)
  pushToast('已保存', 'ok')
  expect(getToasts()).toHaveLength(2)
  expect(getToasts()[0].leaving).toBe(true)
  expect(getToasts()[1].leaving).toBe(false)
})

test('订阅者在入队和按类别关闭时收到通知', () => {
  let calls = 0
  const stop = subscribeToasts(() => { calls += 1 })
  pushToast('已保存', 'ok')
  pushToast('连接中断', '', 'connection')
  dismissNotices('connection')
  expect(calls).toBe(3)
  stop()
})
