import { useState } from 'react'
import { Button, ButtonGroup, Card, ConfirmDialog, Inline, NoticeSurface, Pager, Select, Stack } from '../../../ui'
import { Icon } from '../../../ui/icons/Icon'
import type { Emoji } from './emoji-api'
import { actionLabels, gridSizes, selectionLimit, useApprovalStatsRefresh, useCatalogMaintenance, useEmojiCatalog,
  type EmojiView, type GridSize } from './emoji-data'
import { EmojiCache, EmojiIntegrity, EmojiPackageExport, EmojiPackageImport, EmojiReplacement, EmojiUpload } from './emoji-tools'
import { EmojiCoverage, EmojiDetails, EmojiEditor, EmojiFilters, EmojiRows } from './emoji-view'
import './emoji.css'

type Panel = { kind: 'detail'; id: number } | { kind: 'edit' | 'replace'; emoji: Emoji }
  | { kind: 'upload' | 'cache' | 'integrity' | 'import' | 'export' }

export default function EmojiWorkbench() {
  const catalog = useEmojiCatalog()
  const refreshStats = useApprovalStatsRefresh()
  const [panel, setPanel] = useState<Panel>()
  const close = () => setPanel(undefined)
  const { action, confirmation, maintain, cancel } = useCatalogMaintenance(catalog, close)
  const ids = [...catalog.selected.keys()]
  const unchecked = catalog.rows.filter(emoji => !catalog.selected.has(emoji.id))
  const confirmationCount = confirmation?.kind === 'delete' ? 1 : confirmation?.ids.length
  const actionResult = <>
    {action.error && <NoticeSurface tone="danger">{action.error.message}</NoticeSurface>}
    {action.data && <NoticeSurface tone={action.data.failed.length ? 'warn' : 'ok'}>
      {action.data.message}
      {!!action.data.failed.length && <ul>{action.data.failed.map(item => <li key={item.id}>#{item.id} · {item.message}</li>)}</ul>}
    </NoticeSurface>}
  </>
  return <Stack className="learning-emoji-workspace">
    <Card><Stack>
      <Inline gap="sm" justify="between" className="learning-emoji-header">
        <div className="learning-section-head">
          <h2>表情包审核</h2>
          <p>{catalog.list.data ? `共 ${catalog.list.data.total.toLocaleString()} 项 · 当前第 ${catalog.filters.page} 页` : '筛选、审核并维护可用表情素材。'}</p>
        </div>
        <ButtonGroup>
          <Button variant="primary" onClick={() => setPanel({ kind: 'upload' })}><Icon name="plus" />新增表情包</Button>
          <Button onClick={() => setPanel({ kind: 'import' })}><Icon name="upload" />导入素材集</Button>
          <Button onClick={() => setPanel({ kind: 'integrity' })}><Icon name="eye" />完整性预览</Button>
          <Button onClick={() => setPanel({ kind: 'cache' })}><Icon name="refresh" />缩略图缓存</Button>
        </ButtonGroup>
      </Inline>
      <div className="learning-emoji-controls">
        <EmojiFilters catalog={catalog} />
        <Inline gap="sm">
          <Select aria-label="表情包浏览方式" value={catalog.view} onChange={event => catalog.setView(event.currentTarget.value as EmojiView)}>
            <option value="auto">自动布局</option><option value="list">列表视图</option><option value="grid">网格视图</option>
          </Select>
          {catalog.view !== 'list' && <Select aria-label="表情包网格大小" value={catalog.gridSize}
            onChange={event => catalog.setGridSize(event.currentTarget.value as GridSize)}>
            {Object.entries(gridSizes).map(([key, text]) => <option value={key} key={key}>{text}卡片</option>)}
          </Select>}
        </Inline>
      </div>
      <EmojiCoverage catalog={catalog} />
    </Stack></Card>
    <Card className="learning-emoji-selection"><Inline gap="sm" className="learning-emoji-batch" role="group" aria-label="批量操作">
      <Button size="sm" disabled={!catalog.rows.length || catalog.selected.size + unchecked.length > selectionLimit}
        onClick={() => catalog.select(catalog.rows, !!unchecked.length)}>{unchecked.length ? '选择本页' : '取消本页选择'}</Button>
      <span role="status">已选 {ids.length} 项{!ids.length && `（最多 ${selectionLimit} 项）`}</span>
      {!!ids.length && <>
        <Button size="sm" onClick={catalog.clearSelection}>清除选择</Button>
        <Button size="sm" onClick={() => maintain({ kind: 'register', ids })}>批量登记</Button>
        <Button size="sm" onClick={() => maintain({ kind: 'ban', ids })}>批量封禁</Button>
        <Button size="sm" variant="danger" onClick={() => maintain({ kind: 'batchDelete', ids })}>批量删除</Button>
        <Button size="sm" onClick={() => setPanel({ kind: 'export' })}>导出素材集</Button>
      </>}
    </Inline></Card>
    {panel?.kind !== 'detail' && actionResult}
    <Card className="learning-emoji-gallery"><EmojiRows catalog={catalog} open={id => { action.reset(); setPanel({ kind: 'detail', id }) }}
      edit={emoji => setPanel({ kind: 'edit', emoji })} refreshStats={refreshStats} />
    </Card>
    {catalog.list.data && <Pager page={catalog.filters.page} totalPages={catalog.pages} jumpLabel="表情包分页"
      onPageChange={page => catalog.setFilter('page', page)} />}
    {panel?.kind === 'detail' && <EmojiDetails id={panel.id} close={close} edit={emoji => setPanel({ kind: 'edit', emoji })}
      replace={emoji => setPanel({ kind: 'replace', emoji })} maintain={maintain} refreshStats={refreshStats} actionResult={actionResult} />}
    {panel?.kind === 'edit' && <EmojiEditor emoji={panel.emoji} close={close} />}
    {panel?.kind === 'replace' && <EmojiReplacement emoji={panel.emoji} close={close} />}
    {panel?.kind === 'upload' && <EmojiUpload close={close} />}
    {panel?.kind === 'cache' && <EmojiCache close={close} />}
    {panel?.kind === 'integrity' && <EmojiIntegrity close={close} />}
    {panel?.kind === 'import' && <EmojiPackageImport close={close} />}
    {panel?.kind === 'export' && <EmojiPackageExport keys={[...catalog.selected.values()]} close={close} />}
    {confirmation && <ConfirmDialog open title={`确认${actionLabels[confirmation.kind]}表情包`}
      message={`${actionLabels[confirmation.kind]} ${confirmationCount} 项。${confirmation.kind === 'delete' || confirmation.kind === 'batchDelete' ? '表情包原件会保留。' : ''}`}
      danger={confirmation.kind === 'delete' || confirmation.kind === 'batchDelete'} pending={action.isPending}
      onCancel={cancel} onConfirm={() => action.mutate(confirmation)} />}
  </Stack>
}
