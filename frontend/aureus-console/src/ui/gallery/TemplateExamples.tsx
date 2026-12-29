import { useState } from 'react'

import {
  Card, CardHeading, Checkbox, DashboardPage, EmptyState, Facts, IconButton,
  FilterBar, ListRow, Pager, ResourcePage, SelectableRow, SettingsLayout, SettingsPage, Stack,
  Summary, Tabs, Text,
} from '..'
import { ResourceExamples } from './ResourceExamples'
import { EditingExamples } from './EditingExamples'
import { ManagementExamples } from './ManagementExamples'
import { DashboardExamples } from './DashboardExamples'
import { InboxExamples } from './InboxExamples'
import { ConversationExample, EventExample } from './StreamExamples'
import { MemoryExamples } from './MemoryExamples'
import { LearningExamples } from './LearningExamples'
import { MediaExamples } from './MediaExamples'
import { ShellExamples } from './ShellExamples'
import { TaskExamples } from './TaskExamples'

const sections = [
  { key: 'mail', title: '邮件提醒', path: ['通知'] },
  { key: 'desktop', title: '桌面提醒', path: ['通知'] },
]

function SettingsExample() {
  const [selected, select] = useState('mail')
  const [search, setSearch] = useState('')
  const [enabled, update] = useState<string[]>([])
  return <SettingsPage title="通知偏好">
    <SettingsLayout tabs={sections} selected={selected} selectSection={select} draftCounts={new Map()}
      searchLabel="示例搜索" search={search} setSearch={setSearch}
      matches={sections.filter(item => search && item.title.includes(search))}
      locate={item => { select(item.key); setSearch('') }} busy={false}>
      <Checkbox label="启用提醒" checked={enabled.includes(selected)}
        onCheckedChange={checked => update(checked ? [...enabled, selected] : enabled.filter(key => key !== selected))} />
    </SettingsLayout>
  </SettingsPage>
}

const samples = ['月度归档', '周末阅读计划', '上周归档']

function ResourceExample() {
  const [query, search] = useState('')
  const [selected, select] = useState<string>()
  const [page, setPage] = useState(1)
  const [drawer, showDrawer] = useState(false)
  const visible = samples.filter(name => name.includes(query))
  const details = selected && <Card><Stack>
    <CardHeading title={selected} actions={<IconButton icon="chevronUp" label="收起详情" onClick={() => select(undefined)} />} />
    <Facts items={[{ label: '文档编号', value: 'archive_2026_december_reference_materials_long_identifier' }]} />
  </Stack></Card>
  const list = visible.slice((page - 1) * 2, page * 2).map(name => <ListRow key={name}>
    <SelectableRow label={name} selected={selected === name} onSelect={() => select(name)} />
  </ListRow>)
  return <ResourcePage title="文档目录" listLabel="示例文档" list={list}
    tools={<FilterBar label="筛选文档" value={query} onValueChange={value => {
      search(value); setPage(1); select(undefined)
    }} />}
    actions={<IconButton icon="folder" label="目录信息" onClick={() => showDrawer(true)} />}
    paging={visible.length > 2 && <Pager page={page} totalPages={2} onPageChange={value => {
      setPage(value); select(undefined)
    }} />}
    empty={!visible.length && <EmptyState compact title="没有匹配的文档" />}
    detail={details} placeholder={<EmptyState compact title="选择文档" />}
    onBack={() => select(undefined)}
    drawer={drawer ? { title: '文档总数', content: <Text>{samples.length} 份</Text>,
      onClose: () => showDrawer(false) } : undefined} />
}

export function TemplateExamples({ page, onSelect }: { page?: string; onSelect?: (next: string) => void }) {
  return <Tabs aria-label="页面模板" value={page} onValueChange={onSelect} items={[
    { id: 'resources', label: '资料', content: <ResourceExample /> },
    { id: 'settings', label: '编辑', content: <SettingsExample /> },
    { id: 'dashboard', label: '看板', content: <DashboardPage title="阅读统计" cards={<>
      <Card><CardHeading title="本周" /><Summary text="读完 3 篇" detail={<Facts items={[
        { label: '短篇', value: 2 }, { label: '长篇', value: 1 },
      ]} />} /></Card>
      <Card><CardHeading title="待读" /><Text>12 篇</Text></Card>
    </>} /> },
    { id: 'stream', label: '会话', content: <ConversationExample /> },
    { id: 'task', label: '单项', content: <TaskExamples /> },
    { id: 'shell', label: '外壳', content: <ShellExamples /> },
    { id: 'catalog', label: '表格与选择', content: <ResourceExamples /> },
    { id: 'editing', label: '表单编辑', content: <EditingExamples /> },
    { id: 'management', label: '目录与编辑', content: <ManagementExamples /> },
    { id: 'metrics', label: '看板组件', content: <DashboardExamples /> },
    { id: 'threads', label: '会话目录', content: <InboxExamples /> },
    { id: 'events', label: '事件流', content: <EventExample /> },
    { id: 'memory', label: '关系与目录', content: <MemoryExamples /> },
    { id: 'learning', label: '资料与操作', content: <LearningExamples /> },
    { id: 'media', label: '相册', content: <MediaExamples /> },
  ]} />
}
