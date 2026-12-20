import { Recovery } from '../Recovery'
import { Badge, Button, ButtonGroup, Card, EmptyState, Field, IconButton, Inline, Input, NoticeSurface, Pager, Select, Stack } from '../../../ui'
import { Icon } from '../../../ui/icons/Icon'
import { LearningScope, SessionLearning } from '../learning-scope'
import { learningError } from '../api'
import { jargonBatchLimit, jargonPageSizes, jargonSorts, jargonStatuses, type Jargon } from './jargon-data'
import { JargonDialogs } from './jargon-dialogs'
import { useJargon, type JargonBrowser } from './use-jargon'

function JargonRow({ item, browser }: { item: Jargon; browser: JargonBrowser }) {
  const selected = browser.selected.has(item.id)
  return <li className="learning-entry">
    <div className="learning-entry-head">
      <div className="learning-entry-title">
        <Input type="checkbox" aria-label={`选择 ${item.content}`} checked={selected}
          disabled={!selected && browser.selected.size >= jargonBatchLimit}
          onChange={event => browser.toggleSelection([item.id], event.currentTarget.checked)} />
        <strong>{item.content}</strong>
        <Badge tone={item.is_jargon ? 'ok' : 'neutral'}>{item.is_jargon ? '黑话' : item.jargon_status === 'non_jargon' ? '无黑话' : '待确认'}</Badge>
        {!item.is_enabled && <Badge tone="warn">已停用</Badge>}
      </div>
      <div className="learning-entry-actions">
        <IconButton icon="edit" label={`详情与编辑黑话 ${item.id}`} title="详情与编辑" onClick={() => browser.showDialog({ kind: 'detail', id: item.id })} />
        <Button size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'enable', item })}>{item.is_enabled ? '停用' : '启用'}</Button>
        <IconButton icon="trash" label={`移入回收站 · 黑话 ${item.id}`} title="移入回收站 · 黑话" variant="danger" disabled={browser.busy}
          onClick={() => browser.showDialog({ kind: 'delete', ids: [item.id], title: `移入回收站 ·「${item.content}」` })} />
      </div>
    </div>
    <p className="learning-entry-body">{item.meaning || '未填写含义'}</p>
    <p className="learning-entry-meta">{item.chat_name || '无来源名称'} · {item.count} 次 · {item.created_by === 'MANUAL' ? '手动记录' : '学习记录'}</p>
  </li>
}

function JargonFilters({ browser }: { browser: JargonBrowser }) {
  const { filters, stats } = browser
  return <Stack gap="sm">
    <div className="learning-filters learning-jargon-filters">
      <form onSubmit={event => { event.preventDefault(); browser.setFilter('jargonSearch', browser.draftSearch.trim()) }}>
        <Field label="搜索黑话"><Input type="search" maxLength={200} value={browser.draftSearch}
          onChange={event => { browser.setDraftSearch(event.currentTarget.value); if (!event.currentTarget.value) browser.setFilter('jargonSearch', '') }} /></Field>
        <IconButton icon="search" label="搜索黑话" type="submit" />
      </form>
      <Field label="状态"><Select value={filters.status} onChange={event => browser.setFilter('jargonStatus', event.currentTarget.value)}>
        {Object.entries(jargonStatuses).map(([value, label]) => {
          const count = stats.data?.data[value as keyof typeof jargonStatuses]
          return <option key={value} value={value}>{label}{count === undefined ? '' : `（${count}）`}</option>
        })}
      </Select></Field>
      <Field label="排序"><Select value={filters.sort} onChange={event => browser.setFilter('jargonSort', event.currentTarget.value)}>
        {Object.entries(jargonSorts).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </Select></Field>
      <Field label="每页条数"><Select value={filters.pageSize} onChange={event => browser.setFilter('jargonSize', event.currentTarget.value)}>
        {jargonPageSizes.map(size => <option key={size} value={size}>{size}</option>)}
      </Select></Field>
    </div>
    {stats.error && <NoticeSurface tone="danger">{learningError(stats.error)}</NoticeSurface>}
  </Stack>
}

export function JargonView({ browser }: { browser: JargonBrowser }) {
  const rows = browser.list.data?.data ?? []
  const ids = rows.map(item => item.id)
  const selected = [...browser.selected]
  const allSelected = ids.length > 0 && ids.every(id => browser.selected.has(id))
  const stats = browser.stats.data?.data
  const activeChat = (browser.chats.data?.data ?? []).find(chat => chat.session_id === browser.filters.source)
  return <div className="learning-browser-layout">
    <LearningScope label="黑话" active={browser.filters.source} total={stats?.total} pending={browser.chats.isPending}
      chats={(browser.chats.data?.data ?? []).map(chat => ({ id: chat.session_id, chat, count: chat.jargon_count }))}
      select={id => browser.setFilter('jargonSource', id)} />
    <Stack className="learning-browser-main">
    <Card><Stack>
      {stats && <dl className="learning-stats">
        <div className="learning-stat"><dt>全部黑话</dt><dd>{stats.total}</dd></div>
        <div className="learning-stat"><dt>已确认</dt><dd>{stats.confirmed_jargon ?? 0}</dd></div>
        <div className="learning-stat"><dt>待确认</dt><dd>{stats.pending ?? 0}</dd></div>
        <div className="learning-stat"><dt>停用</dt><dd>{stats.disabled_count}</dd></div>
      </dl>}
      <Inline justify="between" className="learning-toolbar">
        <ButtonGroup>
          <Button variant="primary" onClick={() => browser.showDialog({ kind: 'create' })}><Icon name="plus" />新增黑话</Button>
          <Button onClick={browser.learnText}><Icon name="sparkle" />自动学习黑话</Button>
        </ButtonGroup>
        <ButtonGroup className="learning-secondary-actions">
          <Recovery kind="jargon" />
          <Button onClick={() => browser.showDialog({ kind: 'import' })}><Icon name="upload" />导入黑话</Button>
          <Button onClick={() => browser.showDialog({ kind: 'export' })}><Icon name="download" />导出黑话</Button>
        </ButtonGroup>
      </Inline>
      <JargonFilters browser={browser} />
      <SessionLearning chat={activeChat} directory={browser.chats} />
    </Stack></Card>
    {browser.message && <NoticeSurface tone="ok">{browser.message}</NoticeSurface>}
    {browser.error && !browser.dialog && <NoticeSurface tone="danger">{browser.error}</NoticeSurface>}
    {browser.list.isPending && <p role="status">正在读取黑话…</p>}
    {browser.list.error && <NoticeSurface tone="danger"><Inline>{learningError(browser.list.error)}
      <Button size="sm" onClick={() => void browser.list.refetch()}>重新读取黑话</Button></Inline></NoticeSurface>}
    {browser.list.data && <Card><Stack>
      <Inline gap="sm" justify="between" className="learning-toolbar">
        <Inline gap="sm">
          <label className="learning-check"><Input type="checkbox" checked={allSelected} disabled={!ids.length}
            onChange={event => browser.toggleSelection(ids, event.currentTarget.checked)} />选择本页</label>
          <span role="status">共 {browser.list.data.total} 条 · 已选 {selected.length} 条（最多 {jargonBatchLimit} 条）</span>
        </Inline>
        {!!selected.length && <ButtonGroup>
          <Button size="sm" onClick={browser.clearSelection}>清除选择</Button>
          <Button size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'mark', ids: selected, value: true })}>批量设为黑话</Button>
          <Button size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'mark', ids: selected, value: false })}>批量取消黑话</Button>
          <Button size="sm" variant="danger" disabled={browser.busy}
            onClick={() => browser.showDialog({ kind: 'delete', ids: selected, title: '批量移入回收站 · 黑话' })}>批量移入回收站</Button>
        </ButtonGroup>}
      </Inline>
      {!rows.length ? <EmptyState title="没有符合筛选条件的黑话" /> : <ul className="learning-list" aria-label="黑话列表">
        {rows.map(item => <JargonRow key={item.id} item={item} browser={browser} />)}
      </ul>}
      <Pager page={Math.min(browser.filters.page, browser.totalPages)} totalPages={browser.totalPages} jumpLabel="跳转黑话页码"
        onPageChange={page => browser.setFilter('jargonPage', String(page), false)} />
    </Stack></Card>}
    <JargonDialogs browser={browser} />
    </Stack>
  </div>
}

export default function JargonPage() {
  const browser = useJargon()
  return <JargonView browser={browser} />
}
