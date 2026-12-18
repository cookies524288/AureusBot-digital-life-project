import { Badge, Button, ButtonGroup, Card, ConfirmDialog, EmptyState, Field, IconButton, Inline, Input, NoticeSurface, Pager, ScrollEdge, SearchField, Select, Stack, Tabs } from '../../../ui'
import { Icon } from '../../../ui/icons/Icon'
import { LearningScope } from '../learning-scope'
import { pageSizes, sortLabels, type Chat, type Expression, type Filters } from './expression-api'
import { chatLabel, expressionDate, useExpressionModel } from './expression-data'
import { ClusterGrantDialog, ExpressionDetail, ExpressionEditor, ExpressionError, ExpressionPackageDialog,
  LegacyImportDialog, SelectedImportDialog } from './expression-dialogs'
import { ExpressionClusters, ExpressionQuality } from './expression-operations'

type Model = ReturnType<typeof useExpressionModel>

function ScopeStatus({ sources }: { sources: Chat[] }) {
  if (!sources.length) return null
  function badge(label: string, key: 'enable_learning' | 'use_expression') {
    const count = sources.filter(source => source[key]).length
    const labelState = count === sources.length ? '开启' : count === 0 ? '关闭' : '部分开启'
    return <Badge tone={count === sources.length ? 'ok' : count === 0 ? 'neutral' : 'warn'}>{label}：{labelState}</Badge>
  }
  return <Inline gap="sm">{badge('学习', 'enable_learning')}{badge('召回', 'use_expression')}</Inline>
}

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

function ExpressionScope({ model }: { model: Model }) {
  const chats = model.chats.data ?? []
  const groups = model.groups.data ?? []
  const selectedScope = model.filters.scope
  const scopeItem = (label: string, description: string, count: number | undefined, active: boolean, onSelect: () => void) =>
    <button type="button" className="learning-scope-item" aria-current={active ? 'true' : undefined} onClick={onSelect}>
      <span className="learning-scope-copy"><strong>{label}</strong><small>{description}</small></span>
      <span className="learning-scope-count">{count ?? '—'}</span>
    </button>
  const summary = model.browseMode === 'chat' ? `${chats.length} 个会话` : model.browseMode === 'group' ? `${groups.length} 个共享组` : '全部来源'
  return <LearningScope title="浏览范围" summary={summary} current={model.chat?.chat_name || model.group?.name || selectedScope || summary}>
    <div className="learning-scope-modes" role="group" aria-label="表达方式浏览范围">
      {(['chat', 'group', 'all'] as const).map(mode => <Button key={mode} size="sm" variant={model.browseMode === mode ? 'primary' : 'default'} aria-pressed={model.browseMode === mode} onClick={() => model.setBrowseMode(mode)}>
        {mode === 'chat' ? '会话' : mode === 'group' ? '共享组' : '全部'}
      </Button>)}
    </div>
    {(model.browseMode === 'chat' || model.browseMode === 'all') && <ScrollEdge><nav className="learning-scope-list" aria-label="表达方式会话范围">
      {chats.map(chat => scopeItem(chat.chat_name || chat.chat_id, [chat.account_id, chat.is_legacy ? '历史来源' : ''].filter(Boolean).join(' · ') || '会话', chat.expression_count,
        selectedScope === `chat:${chat.chat_id}`, () => model.move({ scope: `chat:${chat.chat_id}` })))}
      {!chats.length && <p className="learning-scope-empty">{model.chats.isPending ? '正在读取会话…' : '暂无可选会话'}</p>}
    </nav></ScrollEdge>}
    {model.browseMode === 'group' && <ScrollEdge><nav className="learning-scope-list" aria-label="表达方式共享组范围">
      {groups.map(group => scopeItem(group.name, group.is_global ? '全局共享组' : `${group.members.length} 个成员会话`, undefined,
        selectedScope === `group:${group.index}`, () => model.move({ scope: `group:${group.index}` })))}
      {!groups.length && <p className="learning-scope-empty">{model.groups.isPending ? '正在读取共享组…' : '暂无可选共享组'}</p>}
    </nav></ScrollEdge>}
    {model.browseMode === 'all' && <p className="learning-scope-empty">选择会话筛选；当前列表包含全部会话与共享组。</p>}
  </LearningScope>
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
        <Button size="sm" disabled={model.enable.isPending} onClick={() => model.enable.mutate(item)}>{item.is_enabled ? '停用表达' : '恢复表达'}</Button>
        {!!item.entry_key && <Button size="sm" onClick={() => model.showDialog({ kind: 'grant', expression: item })}>展示授权</Button>}
        <IconButton icon="trash" variant="danger" title="删除表达" label={`删除表达 ${item.id}`} onClick={() => model.showDialog({ kind: 'delete', ids: [item.id] })} />
      </div>
    </div>
    <p className="learning-entry-body">{item.style}</p>
    <p className="learning-entry-meta">{item.chat_name || item.chat_id || '全局共享'} · 创建 {expressionDate(item.create_date)} · 活跃 {expressionDate(item.last_active_time)}</p>
  </li>
}

function ExpressionRows({ model }: { model: Model }) {
  const items = model.list.data?.data ?? []
  const sources = model.chat ? [model.chat] : model.group?.members ?? []
  return <div className="learning-browser-layout">
    <ExpressionScope model={model} />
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
      {model.group && sources.length > 0 && <p className="learning-scope-summary">共享组成员：{sources.map(chatLabel).join('、')}</p>}
      {(sources.length > 0 || model.chatId) && <Inline gap="sm" justify="between">
        <ScopeStatus sources={sources} />
        {model.chatId && <Button size="sm" variant="danger" disabled={model.disableSession.isPending}
          onClick={() => model.showDialog({ kind: 'disable-session', scope: model.chatId!, name: model.chat?.chat_name || model.chatId! })}>停用本会话表达与黑话</Button>}
      </Inline>}
      {model.notice && <NoticeSurface tone="ok">{model.notice}</NoticeSurface>}
      <ExpressionError error={model.chats.error || model.groups.error} />
      {model.groupMissing && <NoticeSurface tone="warn">所选共享组已不存在，请选择其他来源。</NoticeSurface>}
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
          <Button size="sm" variant="danger" onClick={() => model.showDialog({ kind: 'delete', ids: [...model.selected] })}>批量删除</Button>
        </ButtonGroup>}
      </Inline>
      <ExpressionError error={model.exportRows.error || model.enable.error} />
      {items.length === 0 ? <EmptyState title={model.emptyGroup ? '这个共享组还没有成员' : '没有符合条件的表达方式'} description="可以调整范围或搜索条件。" /> : <ul className="learning-list" aria-label="表达方式列表">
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
      { id: 'clusters', label: '聚类', content: model.view === 'clusters' && <ExpressionClusters openExpression={openExpression} /> },
    ]} />
    {dialog?.kind === 'create' && <ExpressionEditor chat={model.chatId} close={close} />}
    {dialog?.kind === 'edit' && <ExpressionDetail id={dialog.id} close={close} />}
    {dialog?.kind === 'legacy' && <LegacyImportDialog close={close} />}
    {dialog?.kind === 'package' && <ExpressionPackageDialog close={close} />}
    {dialog?.kind === 'selected-import' && <SelectedImportDialog chatId={model.chatId} close={close} />}
    {dialog?.kind === 'grant' && <ClusterGrantDialog entry={dialog.expression} close={close} />}
    {dialog?.kind === 'delete' && <ConfirmDialog open danger title={dialog.ids.length > 1 ? '批量删除表达方式' : '删除表达方式'}
      message={<Stack><p>确定移除这 {dialog.ids.length} 条表达方式吗？</p><ExpressionError error={model.deletion.error} /></Stack>}
      pending={model.deletion.isPending} onCancel={close} onConfirm={() => model.deletion.mutate(dialog.ids)} />}
    {dialog?.kind === 'disable-session' && <ConfirmDialog open danger title="停用整个会话的表达方式和黑话" confirmLabel="确认停用"
      message={<Stack><p>确定停用「{dialog.name}」会话中全部已启用的表达方式和黑话吗？停用后它们不再参与召回，原件与编辑会保留，后续可逐条恢复。</p>
        <ExpressionError error={model.disableSession.error} /></Stack>}
      pending={model.disableSession.isPending} onCancel={close} onConfirm={() => model.disableSession.mutate(dialog.scope)} />}
  </Stack>
}
