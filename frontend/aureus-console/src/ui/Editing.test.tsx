import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { Select, Switch } from './index'
import { EditForm, FieldGroup, OptionRow } from './Editing'
import { EditingExamples } from './gallery/EditingExamples'

test('编辑控件保留表单、禁用范围、开关标签及说明关联', () => {
  const html = renderToStaticMarkup(<EditForm id="sample" onSubmit={event => event.preventDefault()}>
    <FieldGroup label="阅读" disabled>
      <OptionRow label="跟随主题" description="自动切换">
        <Switch id="theme" defaultChecked aria-describedby="before" />
      </OptionRow>
    </FieldGroup>
  </EditForm>)
  expect(html).toMatch(/<form [^>]*id="sample".*<fieldset [^>]*disabled="".*<legend.*阅读/)
  expect(html).toMatch(/<label [^>]*for="theme">跟随主题<\/label>/)
  expect(html).toContain('aria-describedby="before theme-description"')
  expect(html).toMatch(/id="theme-description"[^>]*>自动切换/)
})

test('分组选项可和隐藏的原始值并用，保留原生键盘语义', () => {
  const html = renderToStaticMarkup(<Select defaultValue="saved" options={[
    { label: '历史项', value: 'saved', disabled: true, hidden: true },
  ]} groups={[{label: '常用', options: [{value: 'today', label: '今天'}]}]} />)
  expect(html).toMatch(/<option [^>]*disabled=""[^>]*hidden=""[^>]*selected="">历史项/)
  expect(html).toContain('<optgroup label="常用"><option value="today">今天</option></optgroup>')
  expect(renderToStaticMarkup(<EditingExamples />)).toMatch(/阅读偏好.*跟随主题.*常用.*reader\.paper.*<time dateTime="2026-12-01">更新于 12 月 1 日.*保存偏好/)
})
