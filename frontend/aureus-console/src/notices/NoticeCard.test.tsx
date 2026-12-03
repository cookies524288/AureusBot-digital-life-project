import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'

import {
  autoDismisses, ERROR_NOTICE_DURATION_MS, NOTICE_DURATION_MS, NOTICE_LEAVE_MS, NoticeCard,
  noticeAutoDismissDelay, noticeDuration, startLeaveTimer, startNoticeTimer,
} from './NoticeCard'

const noticesCss = readFileSync(fileURLToPath(new URL('./notices.css', import.meta.url)), 'utf8')

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

test('错误提示沿用旧 notice-card 的结构、角色和按钮', () => {
  const markup = renderToStaticMarkup(<NoticeCard title="模型测试失败" message="合成模型 · 合成厂商" kind="error"
    details onDetails={vi.fn()} onDismiss={vi.fn()} />)
  expect(markup).toContain('class="notice-card error"')
  expect(markup).toContain('role="alert"')
  expect(markup).toContain('<strong>模型测试失败</strong>')
  expect(markup).toContain('合成模型 · 合成厂商')
  expect(markup).toContain('class="btn notice-info"')
  expect(markup).toContain('aria-label="查看详情"')
  expect(markup).toContain('<span class="notice-sr-only">查看详情</span>')
  expect(markup).toContain('class="btn notice-close"')
  expect(markup).toContain('aria-label="关闭提示"')
})

test('所有提示都自动关闭：普通 5 秒、错误 8 秒，退场包含在总时长内', () => {
  expect(NOTICE_DURATION_MS).toBe(5_000)
  expect(ERROR_NOTICE_DURATION_MS).toBe(8_000)
  expect(NOTICE_LEAVE_MS).toBe(150)
  expect(noticeDuration('')).toBe(5_000)
  expect(noticeDuration('ok')).toBe(5_000)
  expect(noticeDuration('error')).toBe(8_000)
  expect(noticeAutoDismissDelay('ok') + NOTICE_LEAVE_MS).toBe(5_000)
  expect(noticeAutoDismissDelay('error') + NOTICE_LEAVE_MS).toBe(8_000)
  expect(autoDismisses('error')).toBe(true)
  expect(autoDismisses('ok')).toBe(true)
  expect(autoDismisses('')).toBe(true)
})

test('普通提示 4.85 秒请求退场，错误提示 7.85 秒请求退场', () => {
  const ok = vi.fn()
  startNoticeTimer('ok', ok)
  vi.advanceTimersByTime(4_849)
  expect(ok).not.toHaveBeenCalled()
  vi.advanceTimersByTime(1)
  expect(ok).toHaveBeenCalledTimes(1)

  const error = vi.fn()
  startNoticeTimer('error', error)
  vi.advanceTimersByTime(7_849)
  expect(error).not.toHaveBeenCalled()
  vi.advanceTimersByTime(1)
  expect(error).toHaveBeenCalledTimes(1)
})

test('退场 150ms 后移除', () => {
  const remove = vi.fn()
  startLeaveTimer(remove)
  vi.advanceTimersByTime(149)
  expect(remove).not.toHaveBeenCalled()
  vi.advanceTimersByTime(1)
  expect(remove).toHaveBeenCalledTimes(1)
})

test('清理定时器后不再触发', () => {
  const remove = vi.fn()
  const cancel = startNoticeTimer('ok', remove)
  cancel()
  vi.advanceTimersByTime(5_000)
  expect(remove).not.toHaveBeenCalled()
})

test('进度条按类型给出 5 秒或 8 秒动画时长', () => {
  const ok = renderToStaticMarkup(<NoticeCard message="配置已保存" kind="ok" onDismiss={vi.fn()} />)
  expect(ok).toContain('class="notice-progress"')
  expect(ok).toContain('--notice-duration:5000ms')
  const error = renderToStaticMarkup(<NoticeCard message="模型测试失败" kind="error" onDismiss={vi.fn()} />)
  expect(error).toContain('--notice-duration:8000ms')
})

test('进度条是 2px 绝对定位的线性动画，并按类型着色', () => {
  expect(noticesCss).toMatch(
    /\.notice-progress\s*\{[^}]*position:\s*absolute;[^}]*height:\s*2px;[^}]*animation:\s*notice-progress var\(--notice-duration\) linear forwards;/s,
  )
  expect(noticesCss).toMatch(/@keyframes notice-progress\s*\{[\s\S]*?scaleX\(1\)[\s\S]*?scaleX\(0\)/)
  expect(noticesCss).toMatch(/\.notice-progress\s*\{[^}]*background:\s*var\(--gold, var\(--rule\)\);/s)
  expect(noticesCss).toMatch(/\.notice-card\.error \.notice-progress\s*\{\s*background:\s*var\(--danger\);\s*\}/)
  expect(noticesCss).toMatch(/\.notice-card\.ok \.notice-progress\s*\{\s*background:\s*var\(--notice-ok\);\s*\}/)
  expect(noticesCss).toMatch(
    /@media \(prefers-reduced-motion: reduce\)\s*\{[\s\S]*?\.notice-progress\s*\{\s*display:\s*none;\s*\}/,
  )
})

test('成功提示使用 status 角色、ok 左边框且没有详情按钮', () => {
  const markup = renderToStaticMarkup(<NoticeCard message="配置已保存" kind="ok" onDismiss={vi.fn()} />)
  expect(markup).toContain('class="notice-card ok"')
  expect(markup).toContain('role="status"')
  expect(markup).not.toContain('notice-info')
})
