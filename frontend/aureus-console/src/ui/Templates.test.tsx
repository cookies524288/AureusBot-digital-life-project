import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import {
  Button, Card, ConversationPage, DashboardPage, DownloadButton, ResourcePage, SettingsPage, TaskPage, Text,
} from './index'
import { TemplateExamples } from './gallery/TemplateExamples'

test('shared templates omit unused slots and leave frame ownership with the host', () => {
  const settings = renderToStaticMarkup(<SettingsPage title="提醒"><Text>声音</Text></SettingsPage>)
  expect(settings).toContain('提醒</h1>')
  expect(settings).not.toMatch(/ui-page-frame|config-feedback|ui-template-feedback|role="status"/)
  const list = renderToStaticMarkup(<ResourcePage title="阅读" tools="筛选" list="列表" paging="翻页" />)
  expect(list).toMatch(/筛选.*列表.*翻页/)
  expect(list).not.toMatch(/ui-directory|<ul|<dialog/)
  const empty = renderToStaticMarkup(<ResourcePage title="归档" list="旧条目" empty="未找到" />)
  expect(empty).toContain('未找到')
  expect(empty).not.toContain('旧条目')
})

test('独立子页排在最前，隐藏的设置工作台仍保留草稿', () => {
  const subpage = <SettingsPage title="控件预览" headingId="preview">示例</SettingsPage>
  const markup = renderToStaticMarkup(<SettingsPage workbench title="设置" subpage={subpage}>
    <Text>待保存的设置</Text>
  </SettingsPage>)
  expect(markup).toMatch(/^<section class="ui-template" aria-labelledby="preview">.*示例<\/section>/)
  expect(markup).toMatch(/<section class="full-config-settings"[^>]+hidden="".*待保存的设置/)
})

test('dashboard cards remain direct children and status is independently readable', () => {
  const board = renderToStaticMarkup(<DashboardPage title="总览" cards={<><Card>A</Card><Card>B</Card></>}
    feedback={<Text role="status">暂停</Text>} panel="记录" />)
  expect(board).toMatch(/role="status">暂停.*class="ui-grid"[^>]*><div data-surface-frame="card"><div data-card="" class="ui-card">A<\/div><\/div><div data-surface-frame="card"><div data-card="" class="ui-card">B/)
  expect(board.indexOf('记录')).toBeGreaterThan(board.indexOf('暂停'))
})

test('a stream can omit both directory and composer while a conversation keeps its origin', () => {
  const stream = renderToStaticMarkup(<ConversationPage title="时间线" tools="事件类型" feed="已完成" />)
  expect(stream).toMatch(/事件类型.*aria-label="时间线内容".*>已完成/)
  expect(stream).not.toMatch(/ui-directory|返回会话|<input/)
  const conversation = renderToStaticMarkup(<ConversationPage title="私聊" directory="用户" selected
    onBack={() => {}} feed="早安" activity="正在输入" composer="撰写" />)
  expect(conversation).toMatch(/用户.*返回会话.*早安.*正在输入.*撰写/)
  const reading = renderToStaticMarkup(<ConversationPage title="归档" fill feed="事件" footer="查询" />)
  expect(reading).toMatch(/data-fill="true".*事件.*查询/)
  const workspace = renderToStaticMarkup(<ConversationPage mode="workspace" title="来信" feedback="状态"
    tools="收件筛选" actions="选项" dialogs="弹窗">来信列表</ConversationPage>)
  expect(workspace).toMatch(/来信.*选项.*状态.*收件筛选.*来信列表.*弹窗/)
  expect(workspace).not.toContain('ui-toolbar-body')
})

test('task actions follow the content and gallery samples use the public templates', () => {
  const task = renderToStaticMarkup(<TaskPage title="离线" actions={<Button>重试</Button>}>无法连接</TaskPage>)
  expect(task).toMatch(/离线.*无法连接.*重试/)
  expect(task).not.toMatch(/<nav|ui-page-frame/)
  const gallery = renderToStaticMarkup(<TemplateExamples />)
  for (const title of ['文档目录', '通知偏好', '阅读统计', '读书交流', '整理书签']) {
    expect(gallery).toContain(title + '</h1>')
  }
  expect(gallery).not.toMatch(/ui-page-frame|id="cf-search"/)
  expect(gallery).toMatch(/整理书签<\/h1>.*<form.*归档.*<\/form>.*下载书签示例/)
})

test('a standalone task owns its landmark, labelled form and independent secondary actions', () => {
  const markup = renderToStaticMarkup(<TaskPage standalone title="归档" mark="★" headingId="archive"
    onSubmit={event => event.preventDefault()} actions={<DownloadButton href="/list" label="下载清单" />}>
    <Button type="submit">确认</Button>
  </TaskPage>)
  expect(markup).toMatch(/^<main .*aria-labelledby="archive".*<h1 id="archive">★归档<\/h1>/)
  expect(markup).toMatch(/<form [^>]*aria-labelledby="archive".*type="submit".*确认.*<\/form>.*<a /)
  expect(markup).toMatch(/<a [^>]*href="\/list"[^>]*download=""[^>]*aria-label="下载清单"[^>]*data-tooltip="下载清单"[^>]*><span data-button-face=""><svg/)
  const pending = renderToStaticMarkup(<TaskPage title="准备中" announcement="status" />)
  expect(pending).toMatch(/role="status".*准备中/)
  expect(pending).not.toMatch(/<form|<main/)
})

// The project type check must fail if an unsupported slot ever becomes valid.
function invalidSlots() {
  // @ts-expect-error A resource page needs a list.
  const list = <ResourcePage title="浏览" />
  // @ts-expect-error Workbench headings cannot be navigation links.
  const linked = <ResourcePage workbench title="浏览" home="/list" panel="内容" />
  // @ts-expect-error A narrow detail must have a return command.
  const detail = <ResourcePage title="浏览" list="文档" detail="详情" />
  // @ts-expect-error A page cannot pass through presentation attributes.
  const style = <TaskPage title="登录" style={{ display: 'block' }}>内容</TaskPage>
  // @ts-expect-error The non-workbench header cannot accept a draft slot.
  const draft = <SettingsPage title="编辑" draftStatus="保存中">内容</SettingsPage>
  // @ts-expect-error A stream has one footer, either controls or a composer.
  const stream = <ConversationPage title="记录" feed="事件" composer="编辑" footer="筛选" />
  return [list, linked, detail, style, draft, stream]
}
