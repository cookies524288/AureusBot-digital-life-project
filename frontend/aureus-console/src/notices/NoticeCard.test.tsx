import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'

import {
  autoDismisses, NOTICE_DURATION_MS, NOTICE_LEAVE_MS, NoticeCard,
  noticeAutoDismissDelay, noticeDuration, startNoticeTimer,
} from '../ui/NoticeCard'
import { CONNECTION_NOTICE_CATEGORY } from './toast'

const noticesCss = readFileSync(fileURLToPath(new URL('../ui/notices.css', import.meta.url)), 'utf8')
const motionCss = readFileSync(fileURLToPath(new URL('../ui/motion/motion.css', import.meta.url)), 'utf8')

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

test('错误提示沿用 notice-card 的结构、角色和按钮，且不自动关闭', () => {
  const markup = renderToStaticMarkup(
    <NoticeCard title="模型测试失败" message="合成模型 · 合成厂商" kind="error"
      details onDetails={vi.fn()} onDismiss={vi.fn()} />,
  )
  expect(markup).toContain('class="notice-card error"')
  expect(markup).toContain('role="alert"')
  expect(markup).toContain('<strong>模型测试失败</strong>')
  expect(markup).toContain('合成模型 · 合成厂商')
  expect(markup).toContain('class="ui-btn ui-btn-icon btn notice-info"')
  expect(markup).toContain('aria-label="查看详情"')
  expect(markup).toMatch(/data-tooltip="查看详情"[^>]*><span data-button-face=""><svg/)
  expect(markup).toContain('class="ui-btn ui-btn-icon btn notice-close"')
  expect(markup).toContain('aria-label="关闭提示"')
  expect(markup).not.toContain('class="notice-progress"')
})

test('普通提示 8 秒自动关闭，错误与断连提示持久驻留', () => {
  expect(NOTICE_DURATION_MS).toBe(8_000)
  expect(NOTICE_LEAVE_MS).toBe(150)
  expect(noticeDuration('')).toBe(8_000)
  expect(noticeDuration('ok')).toBe(8_000)
  expect(noticeAutoDismissDelay('ok') + NOTICE_LEAVE_MS).toBe(8_000)
  expect(autoDismisses('ok')).toBe(true)
  expect(autoDismisses('')).toBe(true)
  expect(autoDismisses('error')).toBe(false)
  expect(autoDismisses('', true)).toBe(false)
  expect(autoDismisses('error', true)).toBe(false)
})

test('普通提示 7.85 秒请求退场', () => {
  const ok = vi.fn()
  startNoticeTimer('ok', ok)
  vi.advanceTimersByTime(7_849)
  expect(ok).not.toHaveBeenCalled()
  vi.advanceTimersByTime(1)
  expect(ok).toHaveBeenCalledTimes(1)
})

test('指定 5 秒总时长的提示在 4.85 秒开始淡出', () => {
  const dismiss = vi.fn()
  startNoticeTimer('ok', dismiss, 5_000)
  vi.advanceTimersByTime(4_849)
  expect(dismiss).not.toHaveBeenCalled()
  vi.advanceTimersByTime(1)
  expect(dismiss).toHaveBeenCalledTimes(1)
  const markup = renderToStaticMarkup(<NoticeCard message="模型测试通过" kind="ok" leaving onDismiss={vi.fn()} />)
  expect(markup).toContain('class="notice-card ok leaving"')
})

test('退场关闭交互，过渡预算与计时器一致', () => {
  const markup = renderToStaticMarkup(<NoticeCard message="已保存" leaving onDismiss={vi.fn()} />)
  expect(markup).toContain('inert=""')
  expect(markup).toContain(`--notice-leave:${NOTICE_LEAVE_MS}ms`)
})

test('清理定时器后不再触发', () => {
  const remove = vi.fn()
  const timer = startNoticeTimer('ok', remove)
  timer.cancel()
  vi.advanceTimersByTime(8_000)
  expect(remove).not.toHaveBeenCalled()
})

test('悬停与键盘聚焦共用剩余时间，不重复累加或重置', () => {
  const dismiss = vi.fn()
  const timer = startNoticeTimer('ok', dismiss)
  vi.advanceTimersByTime(2_850)
  timer.pause()
  vi.advanceTimersByTime(10_000)
  timer.pause()
  expect(timer.elapsed()).toBe(2_850)
  timer.resume()
  vi.advanceTimersByTime(2_000)
  timer.resume()
  expect(timer.elapsed()).toBe(4_850)
  vi.advanceTimersByTime(2_999)
  expect(dismiss).not.toHaveBeenCalled()
  vi.advanceTimersByTime(1)
  expect(dismiss).toHaveBeenCalledTimes(1)
})

test('普通提示带 8 秒进度条，断连与错误提示不带进度条', () => {
  const ok = renderToStaticMarkup(<NoticeCard message="配置已保存" kind="ok" onDismiss={vi.fn()} />)
  expect(ok).toContain('class="notice-progress"')
  expect(ok).toContain('--notice-duration:8000ms')
  const error = renderToStaticMarkup(<NoticeCard message="模型测试失败" kind="error" onDismiss={vi.fn()} />)
  expect(error).not.toContain('class="notice-progress"')
  const conn = renderToStaticMarkup(<NoticeCard message="连接中断" kind="" persistent category={CONNECTION_NOTICE_CATEGORY} onDismiss={vi.fn()} />)
  expect(conn).not.toContain('class="notice-progress"')
})

test('进度条是 2px 绝对定位的线性动画，并按类型着色', () => {
  expect(noticesCss).toMatch(
    /\.notice-progress\s*\{[^}]*position:\s*absolute;[^}]*height:\s*2px;/s,
  )
  expect(motionCss).toMatch(/\.notice-progress\s*\{[^}]*animation:\s*var\(--motion-notice-progress-animation\) var\(--notice-duration\) linear forwards;/s)
  expect(motionCss).toMatch(/@keyframes notice-progress\s*\{[\s\S]*?scaleX\(1\)[\s\S]*?scaleX\(0\)/)
  expect(noticesCss).toMatch(/\.notice-progress\s*\{[^}]*background:\s*var\(--mat-notice-progress-color\);/s)
  expect(noticesCss).toMatch(/\.notice-card\.error \.notice-progress\s*\{\s*background:\s*var\(--danger\);\s*\}/)
  expect(noticesCss).toMatch(/\.notice-card\.ok \.notice-progress\s*\{\s*background:\s*var\(--notice-ok\);\s*\}/)
  expect(motionCss).toMatch(
    /@media \(prefers-reduced-motion: reduce\)\s*\{[\s\S]*?\.notice-progress\s*\{\s*display:\s*none;\s*\}/,
  )
})

test('成功提示使用 status 角色、ok 左边框且没有详情按钮', () => {
  const markup = renderToStaticMarkup(<NoticeCard message="配置已保存" kind="ok" onDismiss={vi.fn()} />)
  expect(markup).toContain('class="notice-card ok"')
  expect(markup).toContain('role="status"')
  expect(markup).not.toContain('notice-info')
})
