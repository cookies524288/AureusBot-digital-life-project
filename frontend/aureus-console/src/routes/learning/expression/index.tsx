import { accessRevoked, learningError } from '../api'
import { Collection, CollectionFields, CollectionFeedback } from '../../../ui/Collection'
import { Recovery } from '../Recovery'
import { LoadingDots, Badge, ButtonGroup, Card, CardHeading, Checkbox, ConfirmDialog, EmptyState, Field,
  IconButton, Inline, ListRow, Metrics, Pager, RecordList, SearchField, Select, Stack, Tabs,
  Text, WorkbenchFeedback } from '../../../ui'
import { LearningScope, LearningSort, SessionLearning } from '../learning-scope'
import { pageSizes, type Expression } from './expression-api'
import { expressionDate, useExpressionModel } from './expression-data'
import { ExpressionDetail, ExpressionEditor, ExpressionError, ExpressionPackageDialog,
  LegacyImportDialog, SelectedImportDialog } from './expression-dialogs'
import { ExpressionClusters, ExpressionQuality } from './expression-operations'

type Model = ReturnType<typeof useExpressionModel>

function ExpressionStats({ model }: { model: Model }) {
  const stats = model.stats.data
  return <Metrics items={[
      { label: '全部表达', value: stats?.total ?? '—' },
      { label: '近七天新增', value: stats?.recent_7days ?? '—' },
      { label: '已停用', value: stats?.disabled_count ?? '—' },
      { label: '来源会话', value: stats?.chat_count ?? '—' },
    ]} />
}

function ExpressionRow({ item, model }: { item: Expression; model: Model }) {
  return <ListRow layout="entry" inert={model.list.isPlaceholderData}>
    <CardHeading title={item.situation} status={<Inline gap="xs">
      <Badge tone={item.is_enabled ? 'ok' : 'warn'}>{item.is_enabled ? '启用' : '停用'}</Badge>
      {item.checked && <Badge>已审核</Badge>}
      {item.modified_by && <Badge>{item.modified_by === 'user' ? '用户修订' : '模型修订'}</Badge>}
    </Inline>} actions={
      <Inline gap="xs" wrap={false} role="group" aria-label={`表达 ${item.id} 操作`}>
        <Checkbox hideLabel label={`选择表达 ${item.id}`} checked={model.selected.has(item.id)}
          onCheckedChange={checked => model.toggle([item.id], checked)} />
        <IconButton icon="edit" title="编辑表达" label={`编辑表达 ${item.id}`} onClick={() => model.showDialog({ kind: 'edit', id: item.id })} />
        <IconButton icon={item.is_enabled ? 'pause' : 'play'} label={item.is_enabled ? '停用表达' : '启用表达'} size="sm" disabled={model.enable.isPending} onClick={() => model.enable.mutate(item)} />
        <IconButton icon="trash" variant="danger" title="将表达移入回收站" label={`移入回收站 · 表达 ${item.id}`} onClick={() => model.showDialog({ kind: 'delete', ids: [item.id] })} />
      </Inline>
    } />
    <Text>{item.style}</Text>
    <Inline gap="xs">
      <Badge>{item.chat_name || item.chat_id || '全局共享'}</Badge>
      <Text>创建 {expressionDate(item.create_date)}</Text>
      {item.last_active_time > (item.create_date ?? 0) && <Text>最近活动 {expressionDate(item.last_active_time)}</Text>}
    </Inline>
  </ListRow>
}

function ExpressionRows({ model }: { model: Model }) {
  const items = model.list.data?.data ?? []
  const error = model.list.error ?? model.stats.error
  const failure = model.enable.error ?? model.exportRows.error
  return <Collection directory={
    <LearningScope label="表达方式" active={model.chatId ?? ''} total={model.stats.data?.total} pending={model.chats.isPending}
      chats={(model.chats.data ?? []).map(chat => ({ id: chat.chat_id, chat, count: chat.expression_count }))}
      select={id => model.move({ scope: id ? `chat:${id}` : '' })} />}>
    <Card><Stack>
      <ExpressionStats model={model} />
      <Inline gap="sm" justify="between">
        <ButtonGroup aria-label="表达管理">
          <IconButton icon="plus" label="手动新增" size="sm" variant="primary" onClick={() => model.showDialog({ kind: 'create' })} />
          <IconButton icon="autoLearn" label="自动学习" size="sm" onClick={model.openTextLearning} />
          <Recovery kind="expression" />
        </ButtonGroup>
        <ButtonGroup aria-label="表达导入导出">
          <IconButton icon="upload" label="旧版导入" size="sm" title="从旧版本导入" onClick={() => model.showDialog({ kind: 'legacy' })} />
          <IconButton icon="package" label="表达包" size="sm" title="导入或导出表达包" onClick={() => model.showDialog({ kind: 'package' })} />
          <IconButton icon="code" label="JSON 导入" size="sm" title="导入表达列表 JSON" onClick={() => model.showDialog({ kind: 'selected-import' })} />
        </ButtonGroup>
      </Inline>
      <CollectionFields>
        <Field label="搜索表达方式"><SearchField aria-label="搜索表达方式" placeholder="搜索情境、风格或上下文…" maxLength={200}
          value={model.filters.search} onChange={event => model.move({ search: event.target.value })} /></Field>
        <LearningSort value={model.filters.sort} onChange={sort => model.move({ sort })} />
        <Field label="每页条数"><Select value={model.filters.size} onChange={event => model.move({ size: Number(event.target.value) })}
          options={pageSizes.map(size => ({ value: String(size), label: String(size) }))} /></Field>
      </CollectionFields>
      <SessionLearning chat={model.chat} directory={model.chats} />
    </Stack></Card>
    <WorkbenchFeedback>
      <CollectionFeedback change={{
        operation: '表达操作', phase: failure ? 'error' : model.receipt ? 'success' : 'idle',
        message: failure?.message ?? model.receipt,
      }} read={{
        operation: '表达列表', phase: error ? 'error' : model.list.isPending || model.list.isPlaceholderData ? 'pending' : 'idle',
        message: error?.message ?? (model.list.isPlaceholderData ? <LoadingDots inline label="正在读取表达方式…" /> : undefined),
        action: error ? { label: '重新读取表达', onClick: () => { void model.list.refetch(); void model.stats.refetch() },
          pending: model.list.isFetching || model.stats.isFetching } : undefined,
      }} />
    </WorkbenchFeedback>
    {(model.list.isPending || model.list.data) && <Card><Stack gap="sm" aria-busy={model.list.isPending || model.list.isPlaceholderData}>
      {(items.length > 0 || model.selected.size > 0) && <Inline gap="sm" justify="between" inert={model.list.isPlaceholderData}>
        <Inline gap="sm">
          {items.length > 0 && <>
            <Checkbox label="选择本页" checked={items.every(item => model.selected.has(item.id))} onCheckedChange={checked => model.toggle(items.map(item => item.id), checked)} />
            <Text role="status">本页 {items.length} 条</Text>
          </>}
          {!!model.selected.size && <Badge>已选择 {model.selected.size} 条</Badge>}
        </Inline>
        {model.selected.size > 0 && <ButtonGroup aria-label="表达批量操作">
          <IconButton icon="deselect" label="取消选择" size="sm" onClick={model.clear} />
          <IconButton icon="download" label="导出所选" size="sm" loading={model.exportRows.isPending} onClick={() => model.exportRows.mutate()} />
          <IconButton icon="trash" label="批量移入回收站" size="sm" variant="danger" onClick={() => model.showDialog({ kind: 'delete', ids: [...model.selected] })} />
        </ButtonGroup>}
      </Inline>}
      {model.list.isPending ? <LoadingDots label="正在读取表达方式…" /> : items.length === 0 ? <EmptyState title="没有符合条件的表达方式" /> : <RecordList layout="entries" label="表达方式列表">
        {items.map(item => <ExpressionRow key={item.id} item={item} model={model} />)}
      </RecordList>}
      {model.list.data && model.list.data.total > 0 && <Inline justify="between"><Text>共 {model.list.data.total} 条</Text>
        <Pager page={model.shownPage} disabled={model.list.isPlaceholderData} totalPages={Math.ceil(model.list.data.total / model.filters.size)}
          jumpLabel="表达方式列表跳页" onPageChange={page => model.move({ page })} />
      </Inline>}
    </Stack></Card>}
  </Collection>
}

export default function ExpressionWorkbench() {
  const model = useExpressionModel()
  const denied = [model.list.error, model.stats.error, model.chats.error].find(accessRevoked)
  if (model.view === 'list' && denied) return <Text role="alert">{learningError(denied)}</Text>
  const dialog = model.dialog
  const close = () => model.showDialog(undefined)
  const onSaved = () => { model.setReceipt('表达已保存。'); close() }
  const openExpression = (id: number) => model.showDialog({ kind: 'edit', id })
  return <Stack>
    <Tabs aria-label="表达方式管理" value={model.view} onValueChange={model.openView} items={[
      { id: 'list', label: '表达列表', content: model.view === 'list' && <ExpressionRows model={model} /> },
      { id: 'quality', label: '表达质检记录', content: model.view === 'quality' && <ExpressionQuality /> },
      { id: 'clusters', label: '表达方式簇', content: model.view === 'clusters' && <ExpressionClusters openExpression={openExpression} /> },
    ]} />
    {dialog?.kind === 'create' && <ExpressionEditor chat={model.chatId} close={close} onSaved={onSaved} />}
    {dialog?.kind === 'edit' && <ExpressionDetail id={dialog.id} close={close} onSaved={onSaved} />}
    {dialog?.kind === 'legacy' && <LegacyImportDialog close={close} />}
    {dialog?.kind === 'package' && <ExpressionPackageDialog close={close} />}
    {dialog?.kind === 'selected-import' && <SelectedImportDialog chatId={model.chatId} close={close} />}
    {dialog?.kind === 'delete' && <ConfirmDialog open danger title={dialog.ids.length > 1 ? '批量移入回收站 · 表达方式' : '移入回收站 · 表达方式'}
      message={<Stack><Text>将这 {dialog.ids.length} 条表达方式移入回收站？恢复时保留原启用状态。</Text><ExpressionError error={model.deletion.error} /></Stack>}
      pending={model.deletion.isPending} onCancel={close} onConfirm={() => model.deletion.mutate(dialog.ids)} />}
  </Stack>
}
