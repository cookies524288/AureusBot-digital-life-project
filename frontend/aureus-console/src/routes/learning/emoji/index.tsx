import { CollectionFeedback } from '../../../ui/Collection'
import { accessRevoked } from '../api'
import { Recovery } from '../Recovery'
import { useState } from 'react'
import { LoadingDots, Badge, ButtonLabel, ConfirmDialog, Dialog, IconButton, Inline, Pager, ReceiptAction, RegionFeedback, SearchField,
  Select, Stack, Text, WorkbenchFeedback } from '../../../ui'
import { reviews, statuses, type Emoji, type Status } from './emoji-api'
import { actionLabels, selectionLimit, useApprovalStatsRefresh, useCatalogMaintenance, useEmojiCatalog } from './emoji-data'
import { EmojiCache, EmojiIntegrity, EmojiPackageExport, EmojiPackageImport, EmojiReplacement, EmojiUpload } from './emoji-tools'
import { EmojiCoverage, EmojiDetails, EmojiEditor, EmojiFilters, EmojiRows } from './emoji-view'
import { AssetWorkspace } from '../../../ui/AssetGrid'

const batchIcons = { approved: 'check', rejected: 'close', register: 'link', unregister: 'unlink', unban: 'unlock', ban: 'ban' } as const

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
  const selectPage = !catalog.rows.length || unchecked.length > 0
  const confirmationCount = confirmation?.kind === 'delete' ? 1 : confirmation?.ids.length
  const { filters, list, stats, review } = catalog
  const failure = list.error ?? stats.error
  const denied = [list.error, stats.error].find(accessRevoked)
  if (denied) return <Text role="alert">{denied.message}</Text>
  const result = {
    operation: '表情操作',
    phase: review ? review.failed ? 'error' : 'success' : action.error ? 'error' : action.data?.failed.length
      ? 'uncertain' : action.data ? 'success' : 'idle',
    message: review?.message ?? action.error?.message ?? action.data?.message,
    detail: review ? undefined : action.data?.failed.map(item => `#${item.id} ${item.message}`).join('\n'),
  } as const
  const counts = stats.data?.data
  const summary = list.data ? `${list.data.total.toLocaleString()} 项` : ''
  return <AssetWorkspace automatic summary={summary}
    controls={<>
        <SearchField aria-label="搜索表情包" placeholder="搜索表情包" value={catalog.search} onChange={event => catalog.setSearch(event.currentTarget.value)} />
        <ReceiptAction compact icon="refresh" operation="刷新表情包" label="刷新表情包" onClick={catalog.refresh}
          phase={list.isFetching || stats.isFetching ? 'pending' : 'idle'} />
        <IconButton icon="filter" label="筛选与布局" aria-haspopup="dialog" onClick={() => setPanel({ kind: 'filters' })} />
        <IconButton icon="plus" variant="primary" label="新增表情包" aria-haspopup="dialog" onClick={() => setPanel({ kind: 'upload' })} />
        <IconButton icon="more" label="表情包工具" aria-haspopup="dialog" onClick={() => setPanel({ kind: 'tools' })} />
    </>}
    batch={<>
        <IconButton icon={selectPage ? 'selectAll' : 'deselect'} label={selectPage ? '选择本页' : '取消本页选择'} size="sm"
          disabled={list.isPlaceholderData || !catalog.rows.length || catalog.selected.size + unchecked.length > selectionLimit}
          onClick={() => catalog.select(catalog.rows, selectPage)} />
        <IconButton icon="batch" label={`批量 ${ids.length}/${selectionLimit}`} size="sm" aria-haspopup="dialog"
          disabled={list.isPlaceholderData || !ids.length} onClick={() => setPanel({ kind: 'batch' })} />
        <ButtonLabel reserve={[`${selectionLimit}/${selectionLimit}`]}>{ids.length}/{selectionLimit}</ButtonLabel>
    </>}
    status={<>
        <Select aria-label="表情包状态" value={filters.status}
          onChange={event => catalog.setFilter('status', event.currentTarget.value as typeof filters.status)}
          options={[{ value: 'all', label: counts ? `全部 (${counts.total})` : '全部' },
            ...Object.entries(statuses).map(([value, label]) => ({
              value, label: counts ? `${label} (${counts[value as Status]})` : label,
            }))]} />
        <Text>登记 {counts?.adopted ?? '—'} / {counts?.registration_limit ?? '—'}</Text>
        <Recovery kind="emoji" />
        {filters.review !== 'all' && <Badge>{reviews[filters.review]}</Badge>}
        {filters.format !== 'all' && <Badge>{filters.format.toUpperCase()}</Badge>}
    </>}>
    <WorkbenchFeedback>
      <CollectionFeedback change={result} read={{
        operation: '表情列表', phase: failure ? 'error' : list.isPlaceholderData ? 'pending' : 'idle',
        message: failure?.message ?? (list.isPlaceholderData ? <LoadingDots inline label={`正在读取第 ${filters.page} 页…`} /> : undefined),
        action: failure ? { label: '重试', onClick: catalog.refresh, pending: list.isFetching || stats.isFetching } : undefined,
      }} />
    </WorkbenchFeedback>
    <EmojiRows catalog={catalog} open={id => { catalog.setReview(undefined); action.reset(); setPanel({ kind: 'detail', id }) }}
      edit={emoji => setPanel({ kind: 'edit', emoji })} refreshStats={refreshStats} />
    <Pager unknownPages={list.isPending} page={catalog.shownPage} totalPages={catalog.pages} jumpLabel="表情包分页" disabled={!list.data || list.isPlaceholderData}
      label={list.data && catalog.shownPage <= catalog.pages ? `${catalog.shownPage} / ${catalog.pages}` : '— / —'} onPageChange={page => catalog.setFilter('page', page)} />
    {panel?.kind === 'filters' && <Dialog open title="筛选与布局" onOpenChange={close} actions={<IconButton icon="check" label="完成" onClick={close} />}>
      <EmojiFilters catalog={catalog} />
    </Dialog>}
    {panel?.kind === 'tools' && <Dialog open title="表情包工具" onOpenChange={close} actions={<IconButton icon="close" label="关闭" onClick={close} />}>
      <Stack>
        <Inline role="group" aria-label="素材与缓存" justify="end" gap="xs">
          <IconButton icon="upload" label="导入素材集" onClick={() => setPanel({ kind: 'import' })} />
          <IconButton icon="eye" label="完整性预览" onClick={() => setPanel({ kind: 'integrity' })} />
          <IconButton icon="image" label="缩略图缓存" onClick={() => setPanel({ kind: 'cache' })} />
        </Inline>
        <EmojiCoverage catalog={catalog} />
      </Stack>
    </Dialog>}
    {panel?.kind === 'batch' && <Dialog open title={`批量操作（已选 ${ids.length} 项）`} onOpenChange={close}
      actions={<IconButton icon="close" label="关闭" onClick={close} />}>
      <Inline justify="end">
        <IconButton icon="deselect" label="清除选择" onClick={() => { catalog.clearSelection(); close() }} />
        {([['approved', 'rejected'], ['register', 'unregister'], ['unban', 'ban']] as const).map(pair =>
          <Inline key={pair[0]} gap="xs" wrap={false}>
            {pair.map(kind => <IconButton icon={batchIcons[kind]} label={`批量${actionLabels[kind]}`} key={kind}
              onClick={() => { close(); maintain({ kind, ids }) }} />)}
          </Inline>)}
        <Inline gap="xs" wrap={false}>
          <IconButton icon="trash" label="批量移入回收站" variant="danger" onClick={() => { close(); maintain({ kind: 'batchDelete', ids }) }} />
          <IconButton icon="download" label="导出素材集" onClick={() => setPanel({ kind: 'export' })} />
        </Inline>
      </Inline>
    </Dialog>}
    {panel?.kind === 'detail' && <EmojiDetails id={panel.id} stats={stats.data?.data} close={close} edit={emoji => setPanel({ kind: 'edit', emoji })}
      replace={emoji => setPanel({ kind: 'replace', emoji })} maintain={maintain} refreshStats={refreshStats}
      actionResult={result.detail && <RegionFeedback operation={result.operation} phase={result.phase} detail={result.detail} compact />} />}
    {panel?.kind === 'edit' && <EmojiEditor emoji={panel.emoji} close={close} />}
    {panel?.kind === 'replace' && <EmojiReplacement emoji={panel.emoji} close={close} />}
    {panel?.kind === 'upload' && <EmojiUpload close={close} />}
    {panel?.kind === 'cache' && <EmojiCache close={close} />}
    {panel?.kind === 'integrity' && <EmojiIntegrity close={close} />}
    {panel?.kind === 'import' && <EmojiPackageImport close={close} />}
    {panel?.kind === 'export' && <EmojiPackageExport keys={[...catalog.selected.values()]} close={close} />}
    {confirmation && <ConfirmDialog open title={`确认${actionLabels[confirmation.kind]}表情包`}
      message={`${actionLabels[confirmation.kind]} ${confirmationCount} 项。${{
        delete: '保留原件，可在回收站恢复。', batchDelete: '保留原件，可在回收站恢复。',
        approved: '按当前设置尝试登记，不会解封。', rejected: '停止使用，保留登记名额。',
        ban: '停止使用，释放名额，保留审批和标签。', unban: '不自动登记。', unregister: '释放名额，保留审批。',
        register: '待审核项将补记通过，不会解封或替换其他表情。',
      }[confirmation.kind]}`}
      danger={confirmation.kind === 'delete' || confirmation.kind === 'batchDelete'} pending={action.isPending}
      onCancel={cancel} onConfirm={() => action.mutate(confirmation)} />}
  </AssetWorkspace>
}
