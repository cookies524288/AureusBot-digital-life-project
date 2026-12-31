import { expect, test } from 'vitest'
import { audience, explorationStatus } from './activity-settings'
import { zoneOptions } from './time-zone-control'
import type { ModelsView } from '../models/models-data'

test('A separate master switch gates owner contact', () => {
  expect(audience({ enabled: false, allow_groups: true })).toContain('主动联系已关闭')
  expect(audience({ enabled: true, allow_friends: false, allow_groups: false })).toContain('符合条件的维护员。')
  expect(audience({ enabled: true, allow_friends: true, allow_groups: true })).toContain('高好感好友、获准的群聊')
})

test('Exploration needs its own search service and running summarizer', () => {
  const enabled = { enabled: true }
  const ready = { ...enabled, search_provider: 'searxng', search_endpoint: 'https://example.invalid' }
  expect(explorationStatus({}, ready)).toContain('先开启兴趣')
  expect(explorationStatus(enabled, {})).toContain('仅管理兴趣')
  expect(explorationStatus(enabled, enabled)).toContain('没有选择搜索')
  expect(explorationStatus(enabled, { ...ready, search_endpoint: '' })).toContain('未填写')
  expect(explorationStatus(enabled, ready)).toContain('未知')
  expect(explorationStatus(enabled, ready, { applied_organs: ['planner'] } as ModelsView)).toContain('缺少')
  expect(explorationStatus(enabled, ready, { applied_organs: ['summarizer'] } as ModelsView)).toContain('尚未测试')
})

test('Only fixed UTC offsets are selectable, in the order supplied by the calendar', () => {
  const offsets = ['UTC-12:00', 'UTC-8:00', 'UTC-3:30', 'UTC+0:00', 'UTC+5:45', 'UTC+8:00', 'UTC+14:00']
  expect(zoneOptions(['', 'Pacific/Chatham', 'UTC', ...offsets, 'Asia/Shanghai'])).toEqual(offsets)
  expect(zoneOptions([])).toEqual([])
})
