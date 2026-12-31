import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { Button, Card, FormDialog, Input, Switch } from '.'
import { FieldHeading } from './Editing'
import { DataTable, Picker } from './editors'
import { pickerGroups } from './Picker'
import { ResourceExamples } from './gallery/ResourceExamples'
import { ICON_PATHS } from './icons/registry'

test('危险表单使用确认文字并保持危险样式，普通表单显示保存图标', () => {
  for (const danger of [true, false]) {
    const html = renderToStaticMarkup(<FormDialog open busy={false} title="修改" danger={danger}
      cancelLabel="取消" submitLabel="提交" onClose={() => {}} onSubmit={() => {}}>确认操作</FormDialog>)
    expect(html).toMatch(/data-decision="cancel"[^>]*><span data-button-face="">取消<\/span><\/button>.*type="submit"/)
    const submit = html.match(/<button[^>]+type="submit"[^>]*>.*?<\/button>/)?.[0]
    expect(submit).toContain(danger ? 'ui-btn-danger' : 'ui-btn-primary')
    expect(submit).toContain(danger ? '>确认</span></button>' : ICON_PATHS.save)
  }
})

test('编辑器保留标题操作、字段标签、取消再保存的键盘顺序', () => {
  const html = renderToStaticMarkup(<FormDialog open size="editor" busy={false} title="编辑"
    headerAction={<Button>高级</Button>} cancelLabel="取消" submitLabel="保存"
    onClose={() => {}} onSubmit={() => {}}>
    <Card variant="option"><FieldHeading htmlFor="code" label="编号" actions={<Button>刷新</Button>} />
      <Input id="code" /></Card>
    <Button fullWidth>更多</Button>
  </FormDialog>)
  expect(html).toMatch(/data-size="editor".*高级.*关闭编辑.*ui-dialog-body/)
  expect(html).toMatch(/data-variant="option".*for="code">编号.*刷新.*id="code"/)
  expect(html).toMatch(/data-full-width="true".*更多.*ui-dialog-actions.*aria-label="取消".*aria-label="保存"[^>]*type="submit"/)
})

test.each([['', '选择目录'], ['a', '已选条目'], ['other', 'other']])('下拉框保留名称，并显示当前值 %s', (value, text) => {
  const html = renderToStaticMarkup(<Picker label="选择目录" variant="select" searchLabel="搜索" listLabel="目录"
    empty="无内容" value={value} options={[{ value: 'a', label: '已选条目' }]} onChoose={() => {}} />)
  expect(html).toContain('aria-label="选择目录"')
  expect(html).toContain('aria-expanded="false"')
  expect(html).toContain(`>${text}</button>`)
})

test('picker matches the group, visible name, identifier and note in display order', () => {
  const a = { value: 'first', label: '甲', group: '一组' }
  const b = { value: 'second', label: '乙', group: '二组', disabled: true }
  const c = { value: 'third', label: '丙', group: '一组', description: '修订' }
  const list = [a, b, c]
  expect([...pickerGroups(list, '').values()]).toEqual([[a, c], [b]])
  expect([...pickerGroups(list, '一组').values()]).toEqual([[a, c]])
  expect([...pickerGroups(list, '乙').values()]).toEqual([[b]])
  expect([...pickerGroups(list, '  FIRST ').values()]).toEqual([[a]])
  expect([...pickerGroups(list, '修订').values()]).toEqual([[c]])
  expect(pickerGroups(list, '无').size).toBe(0)
})

test('table uses one labeled control per row and keeps the expanded detail with its record', () => {
  const html = renderToStaticMarkup(<DataTable label="版本" rows={['甲', '乙']} rowKey={item => item}
    columns={[
      { label: '启用', kind: 'control', cell: (item, id) => <Switch id={id} aria-label={item} /> },
      { label: '名称', kind: 'name', cell: item => item },
    ]} detail={item => item === '甲' ? '展开说明' : null} />)
  expect(html.match(/<tbody>/g)).toHaveLength(2)
  expect(html.match(/role="switch"/g)).toHaveLength(2)
  const ids = [...html.matchAll(/<label for="([^"]+)">启用/g)].map(match => match[1])
  expect(new Set(ids).size).toBe(2)
  for (const id of ids) expect(html).toContain(`id="${id}"`)
  expect(html).toContain('<td colSpan="2">展开说明</td></tr></tbody><tbody>')
  expect(renderToStaticMarkup(<ResourceExamples />)).toContain('aria-label="馆藏"')
})
