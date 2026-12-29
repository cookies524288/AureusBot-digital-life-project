import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { BodyTopic, EmotionSequence, energySummary } from './body-settings'
import type { ConfigField } from './config-data'

const values = { 'safety.monthly_token_limit': 3000, 'body.energy_enabled': true, 'body.user_reserve_fraction': 0.15,
  'judge.enabled': true, 'empathy.enabled': true, 'hormones.enabled': true, 'hormones.joy_enabled': true,
  'mood.enabled': true, 'mood.cautious_below': -0.3, 'mood.recover_above': -0.15, 'feedback.enabled': true,
  'body.emotion_expression_coupling_enabled': true }
const fields = Object.entries(values).map(([key, original]) => ({ key, original }) as ConfigField)
function topic(key: string, pending: Record<string, unknown>, roleplay = false) {
  return renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
    <BodyTopic keys={[key]} fields={fields} pending={pending} roleplay={roleplay} locate={() => {}} />
  </QueryClientProvider>)
}

it('keeps an unlimited running allowance while a finite saved limit awaits restart', () => {
  const html = topic('body.energy_enabled', { 'safety.monthly_token_limit': null })
  expect(html).toContain('月度不限，没有固定')
  expect(html).toContain('查看全站每月 Token 额度')
  expect(html).not.toContain('3000')
})
it('uses rounded running readings and never promises reserve when disabled or exhausted', () => {
  const signs = { daily_quota: 101, optional_ceiling: 85, month_remaining: 1200 }
  expect(energySummary(values, signs)).toContain('预留 16 Token')
  expect(energySummary(values, { ...signs, month_remaining: 0 })).toContain('额度已用尽')
  expect(energySummary(values, null)).toContain('无法确认')
  expect(energySummary({ ...values, 'body.energy_enabled': false }, signs)).toContain('月度限制仍由全站执行')
})
it('separates recording from mood and indirect confidence estimates', () => {
  expect(topic('feedback.enabled', {})).toContain('向 0.5 靠拢')
  expect(topic('feedback.enabled', { 'feedback.enabled': false })).toContain('不记录')
  expect(topic('feedback.enabled', { 'mood.enabled': false })).toContain('心情增减量不生效')
})
it.each([['judge.enabled', '缺少来信判断'], ['empathy.enabled', '共情</dt><dd>已关'], ['hormones.enabled', '缺少激素反应'],
  ['hormones.joy_enabled', '缺少激素反应'], ['mood.enabled', '长期心情</dt><dd>已关'],
  ['body.emotion_expression_coupling_enabled', '情绪影响表达</dt><dd>已关']])('explains missing %s', (key, expected) => {
  const html = renderToStaticMarkup(<EmotionSequence values={{ ...values, [key]: false }} />)
  expect(html).toContain(expected)
  expect(html).toContain('逐渐减弱')
})

it('shows effective roleplay restrictions even with saved mechanisms enabled', () => {
  expect(topic('body.energy_enabled', {}, true)).toContain('每日精力预留停用')
  expect(topic('judge.enabled', {}, true)).toContain('共情反应、激素、心情和情绪表达调节停用')
  expect(topic('feedback.enabled', {}, true)).toContain('心情增减量不生效')
})
