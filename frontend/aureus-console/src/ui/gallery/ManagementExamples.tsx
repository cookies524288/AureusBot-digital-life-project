import { useState } from 'react'

import { Dialog, Field, IconButton, Inline, Progress, Textarea } from '..'
import { DirectoryEditor, OrderedList, PixelSlider, SourceBlock } from '../editors'
import { FlowBoard } from '../FlowBoard'

const samples = [
  { id: 'start', label: '开场', group: '发言', count: 2 },
  { id: 'end', label: '结尾', subtitle: '可选', group: '发言' },
]

export function ManagementExamples() {
  const [selection, select] = useState('start')
  const [preview, show] = useState(false)
  const [items, setItems] = useState(samples)
  const [temperature, setTemperature] = useState<number | null>(null)
  const [sources, edit] = useState<Record<string, string>>({ start: '第一行\n  缩进', end: '谢谢' })
  return <DirectoryEditor label="示例目录" title="段落" items={samples} selected={selection} onSelect={select}
    actions={<IconButton icon="reset" label="恢复顺序" variant="toolbar" onClick={() => setItems(samples)} />}>
    <Field label={samples.find(item => item.id === selection)!.label}>
      <Textarea source value={sources[selection]} onChange={event => edit({ ...sources, [selection]: event.target.value })} />
    </Field>
    <Field label="温度"><PixelSlider label="温度" value={temperature} onCommit={setTemperature} /></Field>
    <Progress segmented aria-label="已加入的段落" value={items.length} max={samples.length} />
    <OrderedList label="排列段落" items={items} onMove={(from, to) => {
      const updated = [...items]
      updated.splice(to, 0, updated.splice(from, 1)[0])
      setItems(updated)
    }} onRemove={index => setItems(items.filter((_, i) => i !== index))} />
    <Inline justify="end"><IconButton icon="eye" label="预览段落" onClick={() => show(true)} /></Inline>
    <Dialog size="wide" open={preview} title="段落原文" onOpenChange={show}
      actions={<IconButton icon="close" label="关闭预览" onClick={() => show(false)} />}>
      {items.map(item => <SourceBlock key={item.id}>{sources[item.id]}</SourceBlock>)}
    </Dialog>
    <FlowBoard title="段落顺序" label="示例关系" onOpen={select}
      core={{ label: '稿件', detail: '查看连线' }}
      legend={{ call: '起始', return: '结束', relay: '衔接' }}
      nodes={samples.map(item => ({ id: item.id, label: item.label, detail: '编辑段落' }))}
      edges={items.map((item, index) => ({ source: items[index - 1]?.id ?? null, target: item.id,
        label: item.label, kind: index ? 'relay' : 'call' }))} />
  </DirectoryEditor>
}
