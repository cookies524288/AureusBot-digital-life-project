import { SearchForm } from '../../../ui/Forms'
import { Collection, CollectionFeedback, CollectionFields } from '../../../ui/Collection'
import { Recovery } from '../Recovery'
import { LoadingDots, Badge, ButtonGroup, Card, CardHeading, Checkbox, EmptyState, Field, IconButton, Inline,
  Input, ListRow, Metrics, Pager, RecordList, Select, Stack, Text, WorkbenchFeedback } from '../../../ui'
import { LearningScope, LearningSort, SessionLearning } from '../learning-scope'
import { accessRevoked, learningError } from '../api'
import { jargonBatchLimit, jargonPageSizes, jargonStatuses, type Jargon } from './jargon-data'
import { JargonDialogs } from './jargon-dialogs'
import { useJargon, type JargonBrowser } from './use-jargon'

function JargonRow({ item, browser }: { item: Jargon; browser: JargonBrowser }) {
  const selected = browser.selected.has(item.id)
  return <ListRow layout="entry" inert={browser.list.isPlaceholderData}>
    <CardHeading title={item.content} status={<Inline gap="xs">
      <Badge tone={item.is_jargon ? 'ok' : 'neutral'}>{item.is_jargon ? '黑话' : item.jargon_status === 'non_jargon' ? '无黑话' : '待确认'}</Badge>
      {!item.is_enabled && <Badge tone="warn">已停用</Badge>}
    </Inline>} actions={
      <Inline gap="xs" wrap={false} role="group" aria-label={`黑话 ${item.id} 操作`}>
        <Checkbox hideLabel label={`选择 ${item.content}`} checked={selected}
          disabled={!selected && browser.selected.size >= jargonBatchLimit}
          onCheckedChange={checked => browser.toggleSelection([item.id], checked)} />
        <IconButton icon="edit" label={`详情与编辑黑话 ${item.id}`} title="详情与编辑" onClick={() => browser.showDialog({ kind: 'detail', id: item.id })} />
        <IconButton icon={item.is_enabled ? 'pause' : 'play'} label={item.is_enabled ? '停用' : '启用'} size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'enable', item })} />
        <IconButton icon="trash" label={`移入回收站 · 黑话 ${item.id}`} title="将黑话移入回收站" variant="danger" disabled={browser.busy}
          onClick={() => browser.showDialog({ kind: 'delete', ids: [item.id], title: `移入回收站 ·「${item.content}」` })} />
      </Inline>
    } />
    <Text>{item.meaning || '未填写含义'}</Text>
    <Inline gap="xs">
      <Badge>{item.chat_name || '无来源名称'}</Badge>
      <Text>{item.count} 次</Text>
      <Text>{item.created_by === 'MANUAL' ? '手动记录' : '学习记录'}</Text>
    </Inline>
  </ListRow>
}

function JargonFilters({ browser }: { browser: JargonBrowser }) {
  const { filters, stats } = browser
  return <CollectionFields>
      <SearchForm label="搜索黑话" onSubmit={() => browser.setFilter('jargonSearch', browser.draftSearch.trim())}>
        <Field label="搜索黑话"><Input type="search" maxLength={200} value={browser.draftSearch}
          onChange={event => { browser.setDraftSearch(event.currentTarget.value); if (!event.currentTarget.value) browser.setFilter('jargonSearch', '') }} /></Field>
        <IconButton icon="search" label="搜索黑话" type="submit" />
      </SearchForm>
      <Field label="状态"><Select value={filters.status} onChange={event => browser.setFilter('jargonStatus', event.currentTarget.value)}
        options={Object.entries(jargonStatuses).map(([value, label]) => {
          const count = stats.data?.data[value as keyof typeof jargonStatuses]
          return { value, label: count === undefined ? label : `${label}（${count}）` }
        })} /></Field>
      <LearningSort value={filters.sort} onChange={sort => browser.setFilter('jargonSort', sort)} />
      <Field label="每页条数"><Select value={filters.pageSize} onChange={event => browser.setFilter('jargonSize', event.currentTarget.value)}
        options={jargonPageSizes.map(size => ({ value: String(size), label: String(size) }))} /></Field>
  </CollectionFields>
}

export function JargonView({ browser }: { browser: JargonBrowser }) {
  const { list, stats: statistics } = browser
  const failure = list.error ?? statistics.error
  const commandError = !browser.dialog && browser.error
  const rows = list.data?.data ?? []
  const ids = rows.map(item => item.id)
  const selected = [...browser.selected]
  const allSelected = ids.length > 0 && ids.every(id => browser.selected.has(id))
  const stats = browser.stats.data?.data
  const activeChat = (browser.chats.data?.data ?? []).find(chat => chat.session_id === browser.filters.source)
  const denied = [list.error, statistics.error, browser.chats.error].find(accessRevoked)
  if (denied) return <Text role="alert">{learningError(denied)}</Text>
  return <Collection directory={
    <LearningScope label="黑话" active={browser.filters.source} total={stats?.total} pending={browser.chats.isPending}
      chats={(browser.chats.data?.data ?? []).map(chat => ({ id: chat.session_id, chat, count: chat.jargon_count }))}
      select={id => browser.setFilter('jargonSource', id)} />}>
    <Card><Stack>
      <Metrics items={[
        { label: '全部黑话', value: stats?.total ?? '—' },
        { label: '已确认', value: stats ? stats.confirmed_jargon ?? 0 : '—' },
        { label: '待确认', value: stats ? stats.pending ?? 0 : '—' },
        { label: '停用', value: stats?.disabled_count ?? '—' },
      ]} />
      <Inline justify="between">
        <ButtonGroup aria-label="黑话管理">
          <IconButton icon="plus" label="新增黑话" variant="primary" onClick={() => browser.showDialog({ kind: 'create' })} />
          <IconButton icon="autoLearn" label="自动学习黑话" onClick={browser.learnText} />
          <Recovery kind="jargon" />
        </ButtonGroup>
        <ButtonGroup aria-label="黑话导入导出">
          <IconButton icon="upload" label="导入黑话" onClick={() => browser.showDialog({ kind: 'import' })} />
          <IconButton icon="download" label="导出黑话" onClick={() => browser.showDialog({ kind: 'export' })} />
        </ButtonGroup>
      </Inline>
      <JargonFilters browser={browser} />
      <SessionLearning chat={activeChat} directory={browser.chats} />
    </Stack></Card>
    <WorkbenchFeedback>
      <CollectionFeedback change={{
        operation: '黑话操作', phase: commandError ? 'error' : browser.message ? 'success' : 'idle',
        message: commandError || browser.message,
      }} read={{
        operation: '黑话列表', phase: failure ? 'error' : list.isPending || list.isPlaceholderData ? 'pending' : 'idle',
        message: failure ? learningError(failure) : list.isPlaceholderData ? <LoadingDots inline label="正在读取黑话…" /> : undefined,
        action: failure ? { label: '重新读取黑话', onClick: () => { void list.refetch(); void statistics.refetch() },
          pending: list.isFetching || statistics.isFetching } : undefined,
      }} />
    </WorkbenchFeedback>
    {(list.isPending || list.data) && <Card><Stack aria-busy={list.isPending || list.isPlaceholderData}>
      <Inline gap="sm" justify="between" inert={list.isPlaceholderData}>
        <Inline gap="sm">
          <Checkbox label="选择本页" checked={allSelected} disabled={!ids.length} onCheckedChange={checked => browser.toggleSelection(ids, checked)} />
          <Text role="status">共 {list.data?.total ?? '—'} 条</Text><Badge>已选 {selected.length} 条（最多 {jargonBatchLimit} 条）</Badge>
        </Inline>
        {!!selected.length && <ButtonGroup aria-label="黑话批量操作">
          <IconButton icon="deselect" label="清除选择" size="sm" onClick={browser.clearSelection} />
          <IconButton icon="star" label="批量设为黑话" size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'mark', ids: selected, value: true })} />
          <IconButton icon="starOff" label="批量取消黑话" size="sm" disabled={browser.busy} onClick={() => browser.act({ kind: 'mark', ids: selected, value: false })} />
          <IconButton icon="trash" label="批量移入回收站" size="sm" variant="danger" disabled={browser.busy}
            onClick={() => browser.showDialog({ kind: 'delete', ids: selected, title: '批量移入回收站 · 黑话' })} />
        </ButtonGroup>}
      </Inline>
      {list.isPending ? <LoadingDots label="正在读取黑话…" /> : !rows.length ? <EmptyState title="没有符合筛选条件的黑话" /> : <RecordList layout="entries" label="黑话列表">
        {rows.map(item => <JargonRow key={item.id} item={item} browser={browser} />)}
      </RecordList>}
      {list.data && <Pager page={Math.min(browser.shownPage, browser.totalPages)} disabled={list.isPlaceholderData} totalPages={browser.totalPages} jumpLabel="跳转黑话页码"
        onPageChange={page => browser.setFilter('jargonPage', String(page), false)} />}
    </Stack></Card>}
    <JargonDialogs browser={browser} />
  </Collection>
}

export default function JargonPage() {
  const browser = useJargon()
  return <JargonView browser={browser} />
}
