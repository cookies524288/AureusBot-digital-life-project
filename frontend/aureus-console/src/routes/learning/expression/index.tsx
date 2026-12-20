import { Recovery } from '../Recovery'
import { Badge, Button, ButtonGroup, Card, ConfirmDialog, EmptyState, Field, IconButton, Inline, Input, NoticeSurface, Pager, SearchField, Select, Stack, Tabs } from '../../../ui'
import { Icon } from '../../../ui/icons/Icon'
import { LearningScope, SessionLearning } from '../learning-scope'
import { pageSizes, sortLabels, type Expression, type Filters } from './expression-api'
import { expressionDate, useExpressionModel } from './expression-data'
import { ClusterGrantDialog, ExpressionDetail, ExpressionEditor, ExpressionError, ExpressionPackageDialog,
  LegacyImportDialog, SelectedImportDialog } from './expression-dialogs'
import { ExpressionClusters, ExpressionQuality } from './expression-operations'

type Model = ReturnType<typeof useExpressionModel>

function ExpressionStats({ model }: { model: Model }) {
  const stats = model.stats.data
  if (!stats) return null
  return <dl className="learning-stats">
    <div className="learning-stat"><dt>全部表达</dt><dd>{stats.total}</dd></div>
    <div className="learning-stat"><dt>近七天新增</dt><dd>{stats.recent_7days}</dd></div>
    <div className="learning-stat"><dt>已停用</dt><dd>{stats.disabled_count}</dd></div>
    <div className="learning-stat"><dt>来源会话</dt><dd>{stats.chat_count}</dd></div>
  </dl>
}

function ExpressionRow({ item, model }: { item: Expression; model: Model }) {
  return <li className="learning-entry">
    <div className="learning-entry-head">
      <div className="learning-entry-title">
        <Input type="checkbox" aria-label={`选择表达 ${item.id}`} checked={model.selected.has(item.id)}
          onChange={event => model.toggle([item.id], event.currentTarget.checked)} />
        <strong>{item.situation}</strong>
        <Badge tone={item.is_enabled ? 'ok' : 'warn'}>{item.is_enabled ? '启用' : '停用'}</Badge>
        {item.checked && <Badge>已审核</Badge>}
        {item.modified_by && <Badge>{item.modified_by === 'user' ? '用户修订' : '模型修订'}</Badge>}
      </div>
      <div className="learning-entry-actions">
        <IconButton icon="edit" title="编辑表达" label={`编辑表达 ${item.id}`} onClick={() => model.showDialog({ kind: 'edit', id: item.id })} />
        <Button size="sm" disabled={model.enable.isPending} onClick={() => model.enable.mutate(item)}>{item.is_enabled ? '停用表达' : '启用表达'}</Button>
        {!!item.entry_key && <Button size="sm" onClick={() => model.showDialog({ kind: 'grant', expression: item })}>展示授权</Button>}
        <IconButton icon="trash" variant="danger" title="移入回收站 · 表达" label={`移入回收站 · 表达 ${item.id}`} onClick={() => model.showDialog({ kind: 'delete', ids: [item.id] })} />
      </div>
    </div>
    <p className="learning-entry-body">{item.style}</p>
    <p className="learning-entry-meta">{item.chat_name || item.chat_id || '全局共享'} · 创建 {expressionDate(item.create_date)}
      {item.last_active_time > (item.create_date ?? 0) && <> · 最近活动 {expressionDate(item.last_active_time)}</>}</p>
  </li>
}

function ExpressionRows({ model }: { model: Model }) {
  const items = model.list.data?.data ?? []
  return <div className="learning-browser-layout">
    <LearningScope label="表达方式" active={model.chatId ?? ''} total={model.stats.data?.total} pending={model.chats.isPending}
      chats={(model.chats.data ?? []).map(chat => ({ id: chat.chat_id, chat, count: chat.expression_count }))}
      select={id => model.move({ scope: id ? `chat:${id}` : '' })} />
    <Stack className="learning-browser-main">
    <Card><Stack>
      <ExpressionStats model={model} />
      <ExpressionError error={model.stats.error} />
      <Inline gap="sm" justify="between" className="learning-toolbar">
        <ButtonGroup>
          <Button variant="primary" onClick={() => model.showDialog({ kind: 'create' })}><Icon name="plus" />手动新增</Button>
          <Button onClick={model.openTextLearning}><Icon name="sparkle" />自动学习</Button>
        </ButtonGroup>
        <ButtonGroup className="learning-secondary-actions">
          <Recovery kind="expression" />
          <Button onClick={() => model.showDialog({ kind: 'legacy' })}><Icon name="upload" />从旧版本导入</Button>
          <Button onClick={() => model.showDialog({ kind: 'package' })}>表达包导入导出</Button>
          <Button onClick={() => model.showDialog({ kind: 'selected-import' })}>导入表达列表 JSON</Button>
        </ButtonGroup>
      </Inline>
      <div className="learning-filters learning-expression-filters">
        <Field label="搜索表达方式"><SearchField aria-label="搜索表达方式" placeholder="搜索情境、风格或上下文…" maxLength={200}
          value={model.filters.search} onChange={event => model.move({ search: event.target.value })} /></Field>
        <Field label="排序"><Select value={model.filters.sort} onChange={event => model.move({ sort: event.target.value as Filters['sort'] })}>
          {Object.entries(sortLabels).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
        </Select></Field>
        <Field label="每页条数"><Select value={model.filters.size} onChange={event => model.move({ size: Number(event.target.value) })}>
          {pageSizes.map(size => <option key={size} value={size}>{size}</option>)}
        </Select></Field>
      </div>
      <SessionLearning chat={model.chat} directory={model.chats} />
    </Stack></Card>
    {model.list.isFetching && !model.list.data && <NoticeSurface>正在读取表达方式…</NoticeSurface>}
    <ExpressionError error={model.list.error} />
    {model.list.data && <Card><Stack gap="sm">
      <Inline gap="sm" justify="between" className="learning-toolbar">
        <Inline gap="sm">
          <label className="learning-check"><Input type="checkbox" disabled={!items.length} checked={items.length > 0 && items.every(item => model.selected.has(item.id))}
            onChange={event => model.toggle(items.map(item => item.id), event.target.checked)} /> 选择本页</label>
          <span role="status">本页 {items.length} 条{!!model.selected.size && ` · 已选择 ${model.selected.size} 条`}</span>
        </Inline>
        {model.selected.size > 0 && <ButtonGroup>
          <Button size="sm" onClick={model.clear}>取消选择</Button>
          <Button size="sm" loading={model.exportRows.isPending} onClick={() => model.exportRows.mutate()}>导出所选</Button>
          <Button size="sm" variant="danger" onClick={() => model.showDialog({ kind: 'delete', ids: [...model.selected] })}>批量移入回收站</Button>
        </ButtonGroup>}
      </Inline>
      <ExpressionError error={model.exportRows.error || model.enable.error} />
      {items.length === 0 ? <EmptyState title="没有符合条件的表达方式" description="可以调整范围或搜索条件。" /> : <ul className="learning-list" aria-label="表达方式列表">
        {items.map(item => <ExpressionRow key={item.id} item={item} model={model} />)}
      </ul>}
      <Inline justify="between"><span>共 {model.list.data?.total ?? 0} 条</span>
        <Pager page={model.filters.page} totalPages={Math.max(1, Math.ceil((model.list.data?.total ?? 0) / model.filters.size))}
          jumpLabel="表达方式列表跳页" onPageChange={page => model.move({ page })} />
      </Inline>
    </Stack></Card>}
    </Stack>
  </div>
}

export default function ExpressionWorkbench() {
  const model = useExpressionModel()
  const dialog = model.dialog
  const close = () => model.showDialog(undefined)
  const openExpression = (id: number) => model.showDialog({ kind: 'edit', id })
  return <Stack>
    <Tabs aria-label="表达方式管理" value={model.view} onValueChange={model.openView} items={[
      { id: 'list', label: '表达列表', content: model.view === 'list' && <ExpressionRows model={model} /> },
      { id: 'quality', label: '表达质检记录', content: model.view === 'quality' && <ExpressionQuality /> },
      { id: 'clusters', label: '表达方式簇', content: model.view === 'clusters' && <ExpressionClusters openExpression={openExpression} /> },
    ]} />
    {dialog?.kind === 'create' && <ExpressionEditor chat={model.chatId} close={close} />}
    {dialog?.kind === 'edit' && <ExpressionDetail id={dialog.id} close={close} />}
    {dialog?.kind === 'legacy' && <LegacyImportDialog close={close} />}
    {dialog?.kind === 'package' && <ExpressionPackageDialog close={close} />}
    {dialog?.kind === 'selected-import' && <SelectedImportDialog chatId={model.chatId} close={close} />}
    {dialog?.kind === 'grant' && <ClusterGrantDialog entry={dialog.expression} close={close} />}
    {dialog?.kind === 'delete' && <ConfirmDialog open danger title={dialog.ids.length > 1 ? '批量移入回收站 · 表达方式' : '移入回收站 · 表达方式'}
      message={<Stack><p>将这 {dialog.ids.length} 条表达方式移入回收站？恢复时保留原启用状态。</p><ExpressionError error={model.deletion.error} /></Stack>}
      pending={model.deletion.isPending} onCancel={close} onConfirm={() => model.deletion.mutate(dialog.ids)} />}
  </Stack>
}
