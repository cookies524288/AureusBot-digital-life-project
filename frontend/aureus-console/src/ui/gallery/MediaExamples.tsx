import { useEffect, useRef, useState } from 'react'

import {
  Dialog, EmptyState, FileSelection, Form, IconButton, MediaAttributes, MediaBrowser, MediaCanvas, MediaCard,
  MediaGrid, MediaImage, MediaPager, Pager, SearchField, SearchForm, Text,
} from '..'
import { Icon } from '../icons/Icon'

const names = ['冬日旅行', '工作台', '日落']

export function MediaExamples() {
  const grid = useRef<HTMLDivElement>(null)
  const [file, choose] = useState<File>()
  const [preview, show] = useState<string>()
  const [draft, edit] = useState('')
  const [query, search] = useState('')
  const [page, move] = useState(1)
  const [selected, open] = useState<string>()
  useEffect(() => {
    if (!file) return
    const src = URL.createObjectURL(file)
    show(src)
    return () => URL.revokeObjectURL(src)
  }, [file])
  const source = (name: string) => name === file?.name ? preview : name === names[0] ? '/assets/organ-tile.png' : undefined
  const visible = (file ? [file.name, ...names] : names).filter(name => name.includes(query))
  return <MediaBrowser label="相册示例">
    <Form label="添加样片" onSubmit={() => {}}>
      <FileSelection label="本地预览" fileName={file?.name} accept="image/png,image/jpeg"
        onChoose={value => { choose(value); show(undefined); move(1) }} />
    </Form>
    <SearchForm label="查找样片" onSubmit={() => { search(draft.trim()); move(1) }}>
      <SearchField aria-label="图片名" value={draft} onChange={event => edit(event.currentTarget.value)} />
      <IconButton icon="search" label="查找" type="submit" />
    </SearchForm>
    <MediaGrid label="样片" grid={grid} empty={!visible.length && <EmptyState title="没有匹配的样片" />}>
      {visible.slice((page - 1) * 2, page * 2).map(name => <MediaCard key={name} title={name}
        preview={source(name) ? <MediaImage src={source(name)!} alt={name} /> : <Icon name="folder" />}
        description={<MediaAttributes values={[name === file?.name ? '本机' : '示例', '原图']} />}
        onOpen={() => open(name)} />)}
    </MediaGrid>
    <MediaPager visible={visible.length > 2}>
      <Pager page={page} totalPages={Math.max(1, Math.ceil(visible.length / 2))} onPageChange={move} />
    </MediaPager>
    {selected && <Dialog open title={selected} onOpenChange={() => open(undefined)}
      actions={<IconButton icon="close" label="关闭" onClick={() => open(undefined)} />}>
      {source(selected) ? <MediaCanvas src={source(selected)!} label={selected} /> : <Text>示例相册</Text>}
    </Dialog>}
  </MediaBrowser>
}
