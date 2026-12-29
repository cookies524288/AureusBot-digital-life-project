import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { DirectoryEditor, insertionIndex, OrderedList, SourceBlock } from './Management'
import { PixelSlider } from './editors'
import { ManagementExamples } from './gallery/ManagementExamples'
import { FlowBoard, flowCable } from './FlowBoard'
import { Textarea } from './Textarea'

test('空字符串可选中全部条目，分组目录和编辑器保留独立语义', () => {
  const markup = renderToStaticMarkup(<DirectoryEditor label="目录" items={[
    { id: '', label: '全部', count: 0 }, { id: 'a', label: '过渡', group: '片段' },
  ]} selected="" onSelect={() => {}}><Textarea source readOnly value="段落" /></DirectoryEditor>)
  expect(markup).toMatch(/aria-pressed="true"[^>]*><span>全部<\/span>.*>0<\/span>/)
  expect(markup).toContain('aria-label="片段 过渡"')
  expect(markup).toMatch(/<textarea [^>]*data-source="true"[^>]*>段落<\/textarea>/)
})

test('锁定列表不允许拖动或按钮排序，保留缺失项目与原因', () => {
  const markup = renderToStaticMarkup(<OrderedList label="顺序" disabled
    items={[{ id: 'a', label: '一', problem: '缺失' }, { id: 'b', label: '二' }]} onMove={() => {}} onRemove={() => {}} />)
  expect(markup).toContain('一（缺失）')
  expect(markup).not.toMatch(/draggable|上移|下移/)
  expect(markup.match(/data-order="grip"/g)).toHaveLength(2)
  expect(markup.match(/data-order="remove"/g)).toHaveLength(2)
  expect(markup.match(/disabled=""/g)).toHaveLength(4)
})

test('跨行插入按落点所在行和标签中线定位，行尾空白不跳到其他行', () => {
  const boxes = [[0, 0, 100], [110, 0, 220], [0, 40, 70], [80, 40, 165]]
    .map(([left, top, right]) => ({ left, right, top, bottom: top + 30 }))
  expect(insertionIndex(boxes, 0, 1, 0)).toBe(0)
  expect(insertionIndex(boxes, 0, 120, 10)).toBe(0)
  expect(insertionIndex(boxes, 0, 190, 10)).toBe(1)
  expect(insertionIndex(boxes, 0, 220, 44)).toBe(3)
  expect(insertionIndex(boxes, 3, 215, 5)).toBe(2)
  expect(insertionIndex(boxes, 3, 25, 15)).toBe(0)
})

test('目录保留完整副标题和编辑器', () => {
  const html = renderToStaticMarkup(<DirectoryEditor label="列表"
    items={[{ id: 'a', label: '甲', subtitle: '第一行的完整内容' }]} onSelect={() => {}}>编辑中</DirectoryEditor>)
  expect(html).toMatch(/<button [^>]*data-tooltip="第一行的完整内容"[^>]*>.*<small>第一行的完整内容<\/small>.*编辑中/)
})

test.each([null, 0, 0.725, 3.2])('温度 %s 仅在未设置时显示 0.7，原生控件限制在可选范围', value => {
  const html = renderToStaticMarkup(<PixelSlider label="温度" value={value} disabled onCommit={() => {}} />)
  const shown = value ?? 0.7
  const bounded = Math.min(2, shown)
  expect(html).toMatch(/type="range".*aria-label="温度".*min="0" max="2" step="0.1".*disabled=""/)
  expect(html).toContain(`--position:${bounded / 2}`)
  expect(html).toContain(`value="${bounded}"`)
  expect(html).toContain(`aria-valuetext="${shown}"`)
  expect(html).toContain(`data-thumb="">${shown}</span>`)
})

test('其他范围的滑块可以指定未设置时的起点', () => {
  const html = renderToStaticMarkup(<PixelSlider label="比例" min={10} max={90} step={1}
    value={null} defaultValue={50} onCommit={() => {}} />)
  expect(html).toContain('--position:0.5')
  expect(html).toContain('value="50"')
  expect(html).toContain('data-thumb="">50</span>')
})

test('示例原文保留制表符、缩进、换行、标记与变量，节点可编辑', () => {
  const source = '  \t示例：$item\n  <文本>\n'
  const markup = renderToStaticMarkup(<SourceBlock>{source}</SourceBlock>)
  expect(markup).toContain('  \t示例：$item\n  &lt;文本&gt;\n')
  expect(renderToStaticMarkup(<ManagementExamples />)).toContain('aria-label="示例关系"')
})

test('关系图仅展示两端存在的服务器连线，核心与名为 null 的节点互不覆盖', () => {
  const markup = renderToStaticMarkup(<FlowBoard title="关系" label="映射"
    core={{ label: '核心', detail: '连线' }} nodes={[{ id: 'null', label: '空值', detail: '说明' }]}
    legend={{ call: '派发', return: '返回', relay: '中继' }}
    edges={[{ source: null, target: 'null', label: '可用', kind: 'call' },
      { source: '无此项', target: null, label: '忽略', kind: 'return' }]} onOpen={() => {}} />)
  expect(markup).toContain('核心 → 空值')
  expect(markup.match(/data-node="null"/g)).toHaveLength(1)
  expect(markup.match(/data-core="true"/g)).toHaveLength(1)
  expect(markup).not.toContain('忽略')
  const core = { center: [100, 100] as const, radius: [30, 30] as const }
  expect(flowCable([0, 100], [200, 100], core.radius, core.radius, true, core, false, 100))
    .not.toEqual(flowCable([0, 100], [200, 100], core.radius, core.radius, false, core, false, 100))
  expect(flowCable([0, NaN], [1, 1], core.radius, core.radius, true, core, false, 100)).toBe('')
})
