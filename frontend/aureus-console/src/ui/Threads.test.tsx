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
