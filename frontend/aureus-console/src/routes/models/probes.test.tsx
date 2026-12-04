import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import type { ModelReport } from './probes'
import { ProbeNotices } from './probes'

const report: ModelReport = {
  model: '合成模型', provider: '合成厂商', kind: 'llm', latency_ms: 12,
  checks: [{ capability: 'text', input: { messages: [{ content: '合成输入' }] }, reply: '合成回复', sent: true }],
}

test('模型测试失败通知使用旧 notice-card，并保留测速详情入口', () => {
  const markup = renderToStaticMarkup(<ProbeNotices dismiss={vi.fn()}
    notices={[{ id: 1, title: '模型测试 0/1 通过', summary: '合成模型 · 合成厂商', failed: true, report }]} />)
  expect(markup).toContain('class="notice-card error"')
  expect(markup).toContain('role="alert"')
  expect(markup).toContain('<strong>模型测试 0/1 通过</strong>')
  expect(markup).toContain('合成模型 · 合成厂商')
  expect(markup).toContain('aria-label="查看详情"')
  expect(markup).toContain('aria-label="关闭提示"')
})

test('服务商测速成功通知使用 status 角色且没有详情按钮', () => {
  const markup = renderToStaticMarkup(<ProbeNotices dismiss={vi.fn()}
    notices={[{ id: 2, title: '服务商网络测试', summary: '合成厂商 · 12 ms', failed: false }]} />)
  expect(markup).toContain('class="notice-card ok"')
  expect(markup).toContain('role="status"')
  expect(markup).not.toContain('notice-info')
})

test('付费模型测速通过报告持久驻留，不渲染自动消失进度条', () => {
  const markup = renderToStaticMarkup(<ProbeNotices dismiss={vi.fn()}
    notices={[{ id: 3, title: '模型测试通过', summary: '合成模型 · 合成厂商 · 首字延迟 12 ms', failed: false, report }]} />)
  expect(markup).toContain('class="notice-card ok"')
  expect(markup).toContain('aria-label="查看详情"')
  expect(markup).not.toContain('notice-progress')
})
