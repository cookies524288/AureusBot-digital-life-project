import { useState } from 'react'

import { AssetCard, AssetGrid, AssetPreview, AssetWorkspace } from '../AssetGrid'
import { Badge } from '../Badge'
import { IconButton } from '../Button'
import { Collection, CollectionDirectory, CollectionFeedback, CollectionFields, CollectionList, CollectionNotice,
  CollectionNotices, CollectionOption } from '../Collection'
import { Dialog } from '../Dialog'
import { Field } from '../Field'
import { MediaImage } from '../Media'
import { PreviewCard, PreviewList } from '../PreviewCard'
import { Select } from '../Select'
import { Stack } from '../Stack'

export function LearningExamples() {
  const [pictures, showPictures] = useState(false)
  const [selected, setSelected] = useState(false)
  const [opened, setOpened] = useState(false)
  const [list, setList] = useState(false)
  const image = <MediaImage src="/assets/organ-tile.png" alt="示例缩略图" />
  const choices = ['资料卡片', '素材列表']
  return <Collection directory={
    <CollectionDirectory title="浏览范围" selection={choices[Number(pictures)]}>
      <CollectionList label="示例目录">
        {choices.map((label, index) => <CollectionOption key={label} label={label} count={1}
          active={pictures === Boolean(index)} onSelect={() => showPictures(Boolean(index))} />)}
      </CollectionList>
    </CollectionDirectory>}>
    <CollectionNotices.Consumer>{publish => publish && <>
      <CollectionFeedback read={{ operation: '列表读取', phase: pictures ? 'success' : 'idle', message: '共 1 项' }} />
      <CollectionNotice operation="选择结果" phase={selected ? 'success' : 'idle'} message="已选择 1 项" />
    </>}</CollectionNotices.Consumer>
    {pictures ? <Stack>
      <CollectionFields>
        <Field label="浏览方式"><Select value={list ? 'list' : 'grid'} onChange={event => setList(event.target.value === 'list')}
          options={[{ label: '网格', value: 'grid' }, { label: '列表', value: 'list' }]} /></Field>
      </CollectionFields>
      <AssetWorkspace automatic={false} summary="共 1 项" controls={null} status={null}
        batch={<IconButton icon={selected ? 'deselect' : 'selectAll'} label={selected ? '取消选择' : '选择本页'}
          onClick={() => setSelected(!selected)} />}>
        <AssetGrid label="素材示例" size="small" view={list ? 'list' : 'grid'}>
          <AssetCard label="示例图" title="示例图" status={<Badge>已收录</Badge>} selected={selected}
            preview={image} onSelect={setSelected} onOpen={() => setOpened(true)}
            actionLabel="图片操作" actions={<IconButton icon="eye" label="查看详情" onClick={() => setOpened(true)} />} />
        </AssetGrid>
      </AssetWorkspace>
    </Stack> : <PreviewList cards label="资料示例">
      <PreviewCard title="示例图" layout="row" body="展开查看完整内容" aria-haspopup="dialog" onOpen={() => setOpened(true)}
        footer={<Badge>示例资料</Badge>} />
    </PreviewList>}
    {opened && <Dialog open title="示例图" onOpenChange={setOpened}
      actions={<IconButton icon="close" label="关闭" onClick={() => setOpened(false)} />}>
      <AssetPreview>{image}</AssetPreview>
    </Dialog>}
  </Collection>
}
