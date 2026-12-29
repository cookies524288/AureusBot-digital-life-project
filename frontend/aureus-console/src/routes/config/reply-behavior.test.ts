import { expect, test } from 'vitest'
import { modeValues, planningMode, replyExample } from './reply-behavior'

test('三种模式保留关闭时的次数，仅打断模式使用正值', () => {
  expect(planningMode(true, 0)).toBe('stream')
  expect(modeValues('ordinary', 13)).toEqual({ stream: false, count: 13 })
  expect(modeValues('interrupt', 13).count).toBe(13)
  expect(modeValues('interrupt', 0).count).toBe(1)
  expect(modeValues('stream', 13).count).toBe(0)
})

test('首段、后续混排、催促、疲劳及再审分别说明', () => {
  const key = 'heartbeat.typing_delay_enabled'
  const values = { [key]: true, 'heartbeat.split_reply_enabled': true, 'heartbeat.typing_han_seconds': 0.2,
    'heartbeat.typing_other_seconds': 0.1, 'heartbeat.typing_speed_multiplier': 2,
    'heartbeat.typing_jitter_min_seconds': 0.1, 'heartbeat.typing_jitter_max_seconds': 0.3,
    'heartbeat.typing_hurry_on_new_message': true, 'heartbeat.typing_hurry_seconds': 0.2 }
  expect(replyExample(key, [], values)).toContain('0.40–0.50 秒')
  expect(replyExample(key, [], values)).toContain('最多 0.2 秒')
  expect(replyExample(key, [], { ...values, 'heartbeat.split_reply_enabled': false })).toContain('没有额外')
  const debounce = 'heartbeat.message_debounce_mode'
  expect(replyExample(debounce, [], { [debounce]: 'natural', 'body.fatigue_enabled': true,
    'body.fatigue_batch_seconds': 12 })).toContain('攒到 12 秒')
  const cap = 'heartbeat.reply_review_max_vetoes'
  expect(replyExample(cap, [], { [cap]: 2, 'heartbeat.reply_review_escalate_at': 2 })).toContain('最后一次')
  expect(replyExample(cap, [], { [cap]: 2, 'heartbeat.reply_review_escalate_at': 3 })).toContain('不会生效')
})
