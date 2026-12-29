import type { NoticeCardProps } from '../../ui/NoticeCard'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import type { ModelReport } from './probes'
import { ProbeNotices } from './probes'

// SSR cannot mount the host's layout effect. Capture only the route's card group.
vi.mock('../../notices/ToastHost', async () => {
  const { NoticeGroup, NoticeCard } = await import('../../ui/NoticeCard')
  return {
    ScopedNotices: ({ label, cards }: { label: string; cards: (NoticeCardProps & { id: number })[] }) =>
      <NoticeGroup label={label}>{cards.map(({ id, ...props }) => <NoticeCard key={id} {...props} />)}</NoticeGroup>,
  }
})

const report: ModelReport = {
  model: '合成模型', provider: '合成厂商', kind: 'llm', latency_ms: 12,
  checks: [{ capability: 'text', input: { messages: [{ content: '合成输入' }] }, reply: '合成回复', sent: true }],
}

test('模型测试失败通知使用旧 notice-card，并保留测速详情入口', () => {
  const markup = renderToStaticMarkup(<ProbeNotices dismiss={vi.fn()}
    notices={[{ id: 1, probe: 'model', title: '模型测试 0/1 通过', summary: '合成模型 · 合成厂商', failed: true, report }]} />)
  expect(markup).toContain('aria-label="测试结果"')
  expect(markup).not.toContain('aria-live=')
  expect(markup).toContain('class="notice-card error"')
  expect(markup).toContain('role="alert"')
  expect(markup).toContain('<strong>模型测试 0/1 通过</strong>')
  expect(markup).toContain('合成模型 · 合成厂商')
  expect(markup).toContain('aria-label="查看详情"')
  expect(markup).toContain('aria-label="关闭提示"')
  expect(markup).toContain('class="notice-progress"')
  expect(markup).toContain('--notice-duration:8000ms')
})

test('服务商测速成功通知使用 status 角色且没有详情按钮', () => {
  const markup = renderToStaticMarkup(<ProbeNotices dismiss={vi.fn()}
    notices={[{ id: 2, probe: 'provider', title: '服务商网络测试', summary: '合成厂商 · 12 ms', failed: false }]} />)
  expect(markup).toContain('class="notice-card ok"')
  expect(markup).toContain('role="status"')
  expect(markup).not.toContain('notice-info')
  expect(markup).toContain('--notice-duration:8000ms')
})

test('模型测速通过后保留详情入口并显示 5 秒消失进度条', () => {
  const markup = renderToStaticMarkup(<ProbeNotices dismiss={vi.fn()}
    notices={[{ id: 3, probe: 'model', title: '模型测试通过', summary: '合成模型 · 合成厂商 · 首字延迟 12 ms', failed: false, report }]} />)
  expect(markup).toContain('class="notice-card ok"')
  expect(markup).toContain('aria-label="查看详情"')
  expect(markup).toContain('class="notice-progress"')
  expect(markup).toContain('--notice-duration:5000ms')
})

test.each([
  ['model', '模型测试失败', true],
  ['provider', '模型厂商网络测试失败', false],
] as const)('%s 测速请求失败时沿用对应的倒计时策略', (probe, title, timed) => {
  const markup = renderToStaticMarkup(<ProbeNotices dismiss={vi.fn()}
    notices={[{ id: 4, probe, title, summary: '合成测速失败', failed: true }]} />)
  expect(markup).toContain('role="alert"')
  expect(markup).not.toContain('notice-info')
  expect(markup.includes('class="notice-progress"')).toBe(timed)
})
