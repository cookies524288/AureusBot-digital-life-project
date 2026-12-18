import { useState } from 'react'
import { Button, ButtonGroup, ConfirmDialog, Dialog, IconButton, Inline, NoticeSurface, Pager, SearchField, Stack } from '../../../ui'
import { Icon } from '../../../ui/icons/Icon'
import { reviews, statuses, type Emoji } from './emoji-api'
import { actionLabels, selectionLimit, useApprovalStatsRefresh, useCatalogMaintenance, useEmojiCatalog } from './emoji-data'
import { EmojiCache, EmojiIntegrity, EmojiPackageExport, EmojiPackageImport, EmojiReplacement, EmojiUpload } from './emoji-tools'
import { EmojiCoverage, EmojiDetails, EmojiEditor, EmojiFilters, EmojiRows } from './emoji-view'
import './emoji.css'

type Panel = { kind: 'detail'; id: number } | { kind: 'edit' | 'replace'; emoji: Emoji }
  | { kind: 'filters' | 'tools' | 'batch' | 'upload' | 'cache' | 'integrity' | 'import' | 'export' }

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
  const { filters, list, stats } = catalog
  const summary = [filters.status === 'all' ? '全部状态' : statuses[filters.status],
    filters.review !== 'all' && reviews[filters.review], filters.format !== 'all' && filters.format.toUpperCase()].filter(Boolean).join(' · ')
  return <Stack className="learning-emoji-workspace" data-automatic={catalog.automatic} gap="sm">
    <div className="learning-emoji-toolbar">
      <div className="learning-emoji-controls">
        <SearchField aria-label="搜索表情包" placeholder="搜索表情包" value={catalog.search} onChange={event => catalog.setSearch(event.currentTarget.value)} />
        <IconButton icon="refresh" label="刷新表情包" onClick={catalog.refresh} loading={list.isFetching || stats.isFetching} />
        <IconButton icon="filter" label="筛选与布局" aria-haspopup="dialog" onClick={() => setPanel({ kind: 'filters' })} />
        <IconButton icon="plus" variant="primary" label="新增表情包" aria-haspopup="dialog" onClick={() => setPanel({ kind: 'upload' })} />
        <IconButton icon="more" label="表情包工具" aria-haspopup="dialog" onClick={() => setPanel({ kind: 'tools' })} />
      </div>
      <Inline gap="sm" className="learning-emoji-batch" role="group" aria-label="批量操作">
        <span title={summary}>{summary}{list.data && ` · ${list.data.total.toLocaleString()} 项`}</span>
        <Button size="sm" disabled={!catalog.rows.length || catalog.selected.size + unchecked.length > selectionLimit}
          onClick={() => catalog.select(catalog.rows, !!unchecked.length)}>{unchecked.length ? '选择本页' : '取消本页选择'}</Button>
        <Button size="sm" aria-haspopup="dialog" title="批量操作" disabled={!ids.length} onClick={() => setPanel({ kind: 'batch' })}>
          批量 {ids.length}/{selectionLimit}</Button>
      </Inline>
    </div>
    {stats.error && <NoticeSurface tone="danger">{stats.error.message}</NoticeSurface>}
    {panel?.kind !== 'detail' && actionResult}
    <EmojiRows catalog={catalog} open={id => { action.reset(); setPanel({ kind: 'detail', id }) }}
      edit={emoji => setPanel({ kind: 'edit', emoji })} refreshStats={refreshStats} />
    <Pager page={filters.page} totalPages={catalog.pages} jumpLabel="表情包分页" disabled={!list.data}
      label={`${filters.page} / ${catalog.pages}`} onPageChange={page => catalog.setFilter('page', page)} />
    {panel?.kind === 'filters' && <Dialog open title="筛选与布局" onOpenChange={close} actions={<Button onClick={close}>完成</Button>}>
      <EmojiFilters catalog={catalog} />
    </Dialog>}
    {panel?.kind === 'tools' && <Dialog open title="表情包工具" onOpenChange={close} actions={<Button onClick={close}>关闭</Button>}>
      <Stack>
        <ButtonGroup>
          <Button onClick={() => setPanel({ kind: 'import' })}><Icon name="upload" />导入素材集</Button>
          <Button onClick={() => setPanel({ kind: 'integrity' })}><Icon name="eye" />完整性预览</Button>
          <Button onClick={() => setPanel({ kind: 'cache' })}>缩略图缓存</Button>
        </ButtonGroup>
        <EmojiCoverage catalog={catalog} />
      </Stack>
    </Dialog>}
    {panel?.kind === 'batch' && <Dialog open title={`批量操作 · 已选 ${ids.length} 项`} onOpenChange={close}
      actions={<Button onClick={close}>关闭</Button>}>
      <ButtonGroup>
        <Button onClick={() => { catalog.clearSelection(); close() }}>清除选择</Button>
        <Button onClick={() => { close(); maintain({ kind: 'register', ids }) }}>批量登记</Button>
        <Button onClick={() => { close(); maintain({ kind: 'ban', ids }) }}>批量封禁</Button>
        <Button variant="danger" onClick={() => { close(); maintain({ kind: 'batchDelete', ids }) }}>批量删除</Button>
        <Button onClick={() => setPanel({ kind: 'export' })}><Icon name="download" />导出素材集</Button>
      </ButtonGroup>
    </Dialog>}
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
