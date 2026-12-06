import { Badge, Button, Card, EmptyState, Field, Inline, Input, ListRow, NoticeSurface, Pager, SearchField, Select, Stack } from '../../../ui'
import { learningError } from '../api'
import { jargonBatchLimit, jargonPageSizes, jargonSorts, jargonStatuses, type Jargon } from './jargon-data'
import { JargonDialogs } from './jargon-dialogs'
import { useJargon, type JargonBrowser } from './use-jargon'

function JargonRow({ item, browser }: { item: Jargon; browser: JargonBrowser }) {
  const selected = browser.selected.has(item.id)
  return <ListRow><Stack gap="xs">
    <Inline justify="between">
      <Inline gap="sm">
        <Input type="checkbox" aria-label={`选择 ${item.content}`} checked={selected}
          disabled={!selected && browser.selected.size >= jargonBatchLimit}
          onChange={event => browser.toggleSelection([item.id], event.currentTarget.checked)} />
        <strong>{item.content}</strong>
        <Badge tone={item.is_jargon ? 'ok' : 'neutral'}>{item.is_jargon ? '黑话' : item.jargon_status === 'non_jargon' ? '无黑话' : '待确认'}</Badge>
        {!item.is_enabled && <Badge tone="warn">已停用</Badge>}
      </Inline>
      <Inline gap="sm">
        <Button size="sm" onClick={() => browser.showDialog({ kind: 'detail', id: item.id })}>详情与编辑</Button>
        <Button size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'enable', item })}>{item.is_enabled ? '停用' : '恢复'}</Button>
        <Button size="sm" variant="danger" disabled={browser.busy}
          onClick={() => browser.showDialog({ kind: 'delete', ids: [item.id], title: `移除「${item.content}」` })}>移除</Button>
      </Inline>
    </Inline>
    <span>{item.meaning || '未填写含义'}</span>
    <span>{item.chat_name || '无来源名称'} · {item.count} 次 · {item.created_by === 'MANUAL' ? '手动记录' : '学习记录'}</span>
  </Stack></ListRow>
}

function JargonFilters({ browser }: { browser: JargonBrowser }) {
  const { filters, chats, stats } = browser
  const sources = chats.data?.data.filter(chat => chat.jargon_count === undefined || chat.jargon_count > 0) ?? []
  return <Stack gap="sm">
    <form onSubmit={event => { event.preventDefault(); browser.setFilter('jargonSearch', browser.draftSearch.trim()) }}>
      <Inline align="end">
        <Field label="搜索黑话"><SearchField maxLength={200} value={browser.draftSearch}
          onChange={event => { browser.setDraftSearch(event.currentTarget.value); if (!event.currentTarget.value) browser.setFilter('jargonSearch', '') }} /></Field>
        <Button type="submit">搜索</Button>
      </Inline>
    </form>
    <Inline align="end">
      <Field label="状态"><Select value={filters.status} onChange={event => browser.setFilter('jargonStatus', event.currentTarget.value)}>
        {Object.entries(jargonStatuses).map(([value, label]) => {
          const count = stats.data?.data[value as keyof typeof jargonStatuses]
          return <option key={value} value={value}>{label}{count === undefined ? '' : `（${count}）`}</option>
        })}
      </Select></Field>
      <Field label="来源"><Select value={filters.source} onChange={event => browser.setFilter('jargonSource', event.currentTarget.value)}>
        <option value="">全部来源</option>
        {filters.source && !sources.some(source => source.session_id === filters.source) && <option value={filters.source}>当前来源</option>}
        {sources.map(source => <option key={source.session_id} value={source.session_id}>
          {source.chat_name}{source.account_id ? `（账号 ${source.account_id}）` : ''}{source.jargon_count === undefined ? '' : ` · ${source.jargon_count} 条`}
        </option>)}
      </Select></Field>
      <Field label="排序"><Select value={filters.sort} onChange={event => browser.setFilter('jargonSort', event.currentTarget.value)}>
        {Object.entries(jargonSorts).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </Select></Field>
      <Field label="每页条数"><Select value={filters.pageSize} onChange={event => browser.setFilter('jargonSize', event.currentTarget.value)}>
        {jargonPageSizes.map(size => <option key={size} value={size}>{size}</option>)}
      </Select></Field>
    </Inline>
    {(chats.error || stats.error) && <NoticeSurface tone="danger">{learningError(chats.error ?? stats.error)}</NoticeSurface>}
  </Stack>
}

export function JargonView({ browser }: { browser: JargonBrowser }) {
  const rows = browser.list.data?.data ?? []
  const ids = rows.map(item => item.id)
  const selected = [...browser.selected]
  const allSelected = ids.length > 0 && ids.every(id => browser.selected.has(id))
  return <Stack gap="lg">
    <Card><Stack>
      <Inline justify="between"><h2>黑话管理</h2><Inline gap="sm">
        <Button variant="primary" onClick={() => browser.showDialog({ kind: 'create' })}>新增黑话</Button>
        <Button onClick={browser.learnText}>自动学习黑话</Button>
        <Button onClick={() => browser.showDialog({ kind: 'import' })}>导入黑话</Button>
        <Button onClick={() => browser.showDialog({ kind: 'export' })}>导出黑话</Button>
      </Inline></Inline>
      <JargonFilters browser={browser} />
    </Stack></Card>
    {browser.message && <NoticeSurface tone="ok">{browser.message}</NoticeSurface>}
    {browser.error && !browser.dialog && <NoticeSurface tone="danger">{browser.error}</NoticeSurface>}
    {browser.list.isPending && <p role="status">正在读取黑话…</p>}
    {browser.list.error && <NoticeSurface tone="danger"><Inline>{learningError(browser.list.error)}
      <Button size="sm" onClick={() => void browser.list.refetch()}>重新读取黑话</Button></Inline></NoticeSurface>}
    {browser.list.data && <Card><Stack>
      <Inline gap="sm">
        <label><Input type="checkbox" checked={allSelected} disabled={!ids.length}
          onChange={event => browser.toggleSelection(ids, event.currentTarget.checked)} />选择本页</label>
        <span>共 {browser.list.data.total} 条 · 已选 {selected.length} 条（最多 {jargonBatchLimit} 条）</span>
        {!!selected.length && <>
          <Button size="sm" onClick={browser.clearSelection}>清除选择</Button>
          <Button size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'mark', ids: selected, value: true })}>批量设为黑话</Button>
          <Button size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'mark', ids: selected, value: false })}>批量取消黑话</Button>
          <Button size="sm" variant="danger" disabled={browser.busy}
            onClick={() => browser.showDialog({ kind: 'delete', ids: selected, title: '批量移除黑话' })}>批量移除</Button>
        </>}
      </Inline>
      {!rows.length ? <EmptyState title="没有符合筛选条件的黑话" /> : <Stack>
        <ul aria-label="黑话列表">{rows.map(item => <JargonRow key={item.id} item={item} browser={browser} />)}</ul>
      </Stack>}
      <Pager page={Math.min(browser.filters.page, browser.totalPages)} totalPages={browser.totalPages} jumpLabel="跳转黑话页码"
        onPageChange={page => browser.setFilter('jargonPage', String(page), false)} />
    </Stack></Card>}
    <JargonDialogs browser={browser} />
  </Stack>
}

export default function JargonPage() {
  const browser = useJargon()
  return <JargonView browser={browser} />
}
