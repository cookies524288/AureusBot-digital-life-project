import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { FieldHelp, Input, SettingsLayout, SettingsPage } from '.'

test('a settings workbench and its embedded preview have distinct labels, results and field help', () => {
  function render(selected: string, busy: boolean) {
    const tabs = [{ key: 'general', title: '普通设置' }, { key: 'advanced', title: '高级设置' }]
    return <SettingsLayout tabs={tabs} selected={selected} selectSection={() => {}}
      searchLabel="搜索设置" search="记录" setSearch={() => {}} busy={busy}
      matches={[{ key: 'log.enabled', title: '开启记录', path: ['常规', '记录'] }]}
      locate={() => {}} draftCounts={new Map([['advanced', 2]])}>
      <FieldHelp title="说明" live="懒加载">此处为说明</FieldHelp>
      <Input aria-label="名称" />
    </SettingsLayout>
  }
  const html = renderToStaticMarkup(<SettingsPage title="配置" workbench>
    {render('general', false)}
    {render('advanced', true)}
  </SettingsPage>)
  const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(match => match[1])
  expect(ids.length).toBeGreaterThan(8)
  expect(new Set(ids).size).toBe(ids.length)
  for (const [, id] of html.matchAll(/ (?:aria-describedby|aria-controls|aria-labelledby|for)="([^"]+)"/g)) {
    expect(ids).toContain(id)
  }
  expect(html.match(/aria-current="true"/g)).toHaveLength(2)
  expect(html.match(/改了 2 项/g)).toHaveLength(2)
  expect(html).toContain('<span>常规</span><span>记录</span><code>log.enabled</code>')
  expect(html).toContain('此处为说明')
  expect(html).not.toContain('懒加载')
  expect(html.match(/<fieldset[^>]+disabled=""/g)).toHaveLength(1)
  expect(html).not.toContain('ui-page-frame')
})
