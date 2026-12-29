import { useState } from 'react'
import { Card, FormDialog, IconButton, Inline, Stack, Text } from '..'
import { DataTable, Picker } from '../editors'

const books = [
  { value: 'poems', label: '诗选', group: '文学', count: 3 },
  { value: 'stories', label: '短篇小说', group: '文学', count: 4 },
  { value: 'sky', label: '星图', group: '科学', count: 0, disabled: true },
]

export function ResourceExamples() {
  const [open, show] = useState(false)
  const [selected, select] = useState('poems')
  const [saved, save] = useState(selected)
  const book = books.find(item => item.value === selected)!
  return <Stack>
    <DataTable label="馆藏" rows={books} rowKey={book => book.value} columns={[
      { label: '书名', kind: 'name', cell: book => book.label },
      { label: '分类', cell: book => book.group },
      { label: '可借', kind: 'number', cell: book => book.count },
    ]} />
    <Inline justify="end">
      <IconButton icon="learning" label="选择读物" onClick={() => { select(saved); show(true) }} />
    </Inline>
    <FormDialog open={open} size="editor" busy={false} title="选择读物" submitLabel="完成" cancelLabel="取消"
      headerAction={<IconButton icon="reset" label="恢复初选" onClick={() => select(saved)} />}
      onClose={() => show(false)} onSubmit={() => { save(selected); show(false) }}>
      <Picker variant="select" label="查找书籍" searchLabel="按书名或分类搜索" listLabel="可选读物" empty="没有匹配的书"
        options={books} value={selected} onChoose={select} />
      <Card variant="accent"><Text role="status">已选《{book.label}》</Text></Card>
      <Card variant="preview">
        <Text>分类　{book.group}</Text>
        <Text>可借　{book.count} 本</Text>
      </Card>
    </FormDialog>
  </Stack>
}
