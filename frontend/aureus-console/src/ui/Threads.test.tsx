import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'

import { Avatar, DirectoryItem, MediaPreview, ThreadHeading, ThreadLayout } from './threads'

it('retains the selected entry and exposes the full unread count and heading on compact screens', () => {
  const html = renderToStaticMarkup(<ThreadLayout label="目录" active="测试" showThread directory={
    <DirectoryItem name="测试" selected avatar={<Avatar initial="测" />} unread={124} onSelect={() => {}} />}>
    <ThreadHeading title="测试" detail="亲和度 100" onBack={() => {}} />
  </ThreadLayout>)
  expect(html).toContain('aria-label="124 条未读消息"')
  expect(html).toContain('99+')
  expect(html).toContain('aria-pressed="true"')
  expect(html).toContain('返回会话列表')
  expect(html).toContain('亲和度 100')
})

it('does not offer an unavailable image for preview', () => {
  const html = renderToStaticMarkup(<MediaPreview label="图片" error="已过期" open={false}
    onOpenChange={() => {}} onRetry={() => {}} />)
  expect(html).toContain('已过期')
  expect(html).toContain('重试图片')
  expect(html).not.toContain('<img')
})

it('行内缩略图不预先挂载弹窗，失败保留说明和重试入口', () => {
  const render = (error?: string) => renderToStaticMarkup(<p>
    <MediaPreview inline label="安装步骤" src="/example.png" error={error} open={false}
      onOpenChange={() => {}} onRetry={() => {}} />
  </p>)
  const html = render()
  expect(html.match(/<img /g)).toHaveLength(1)
  expect(html).toContain('aria-label="查看安装步骤"')
  expect(html).toContain('loading="lazy"')
  expect(html).toContain('referrerPolicy="no-referrer"')
  expect(html).not.toMatch(/<figure|<div|<dialog|<link/)
  const failed = render('加载失败')
  expect(failed).toContain('安装步骤 · 加载失败')
  expect(failed).toContain('重试图片')
  expect(failed).not.toMatch(/<img|<dialog|查看安装步骤/)
})
