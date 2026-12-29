import { useRef, useState } from 'react'

import {
  Badge, Button, ButtonGroup, Card, CardHeading, DashboardPage, Field, ResourcePage,
  IconButton, Inline, Section, Select, SettingsPage, Stack,
} from '../../ui'
import { parseDescription } from '../description'
import { PluginControl, PluginSections, type PluginControls } from '../PluginSections'

// Exercise the same parser as activation without registering anything in the running console.
const books = parseDescription({
  schemaVersion: 1,
  routes: [
    { id: 'list', path: '/extensions/gallery-books', title: '阅读清单', template: 'resource', sections: [
      { type: 'facts', title: '正在读', items: [
        { label: '书名', value: '城市花园观察手册' }, { label: '进度', value: '第 3 章' },
      ] },
      { type: 'actions', items: [{ label: '查看同步状态', action: { kind: 'open_route', route: 'sync' } }] },
    ] },
    { id: 'preferences', path: '/extensions/gallery-books/preferences', title: '阅读设置', template: 'settings', sections: [
      { type: 'text', text: '新书默认加入「待读」。' },
      { type: 'facts', title: '清单排序', items: [{ label: '顺序', value: '最近阅读优先' }] },
    ] },
    { id: 'sync', path: '/extensions/gallery-books/sync', title: '同步状态', template: 'status', sections: [
      { type: 'facts', title: '控制台', items: [{ label: '增量更新', binding: 'incremental_updates' }] },
      { type: 'actions', items: [
        { label: '刷新示例', action: { kind: 'refresh_status' } },
        { label: '查看插件命令', action: { kind: 'open_plugins' } },
      ] },
    ] },
  ],
  navigation: [
    { id: 'list', route: 'list', label: '阅读清单' },
    { id: 'preferences', route: 'preferences', label: '阅读设置' },
    { id: 'sync', route: 'sync', label: '同步状态' },
  ],
  panels: [{ id: 'today', title: '插件面板', slot: 'plugins', sections: [
    { type: 'text', text: '今天读完了 2 篇短文。' },
  ] }],
  settings: [{ id: 'library', label: '设置区', sections: [
    { type: 'facts', title: '个人书架', items: [{ label: '每周目标', value: '3 篇' }] },
  ] }],
  commands: [{ id: 'resume', label: '继续阅读', action: { kind: 'open_route', route: 'list' } }],
}, 'gallery-books', ['console.read'])

const results = {
  unavailable: { label: '不可用', status: 'unavailable' },
  enabled: { label: '开启', status: true },
  disabled: { label: '关闭', status: false },
  pending: { label: '读取中', status: 'pending' },
  failed: { label: '读取失败', status: 'failed' },
} as const
const options = Object.entries(results).map(([value, { label }]) => ({ value, label }))

type Location = { route?: string; origin?: string }
type Reading = keyof typeof results

export function PluginExamples() {
  const [location, navigate] = useState<Location>({})
  const [reading, select] = useState<Reading>('unavailable')
  return <Section aria-label="插件预览">
    <CardHeading title="插件预览" status={<Badge>本地示例</Badge>} />
    <PluginExampleView location={location} navigate={navigate} reading={reading} select={select} />
  </Section>
}

export function PluginExampleView({ location, navigate, reading, select }: {
  location: Location; navigate: (next: Location) => void
  reading: Reading; select: (result: Reading) => void
}) {
  const picker = useRef<HTMLSelectElement>(null)
  const route = books.routes.find(item => item.id === location.route)
  const back = () => navigate({ origin: location.origin })
  const controls: PluginControls = {
    status: results[reading].status,
    refresh() {
      if (reading === 'failed') picker.current?.focus()
      select('enabled')
    },
    destination(label, action) {
      if (action.kind === 'open_plugins') return <IconButton icon="plugin" label={label} onClick={back} />
      return <IconButton icon={action.route === 'sync' ? 'pulse' : 'play'} label={label}
        autoFocus={!route && location.origin === label}
        onClick={() => navigate({ route: action.route, origin: route ? location.origin : label })} />
    },
  }

  if (!route) return <Stack>
    <ButtonGroup aria-label="扩展导航">{books.navigation.map(item =>
      <Button key={item.id} autoFocus={location.origin === item.label}
        onClick={() => navigate({ route: books.routes.find(page => page.path === item.href)?.id, origin: item.label })}>
        {item.label}
      </Button>)}</ButtonGroup>
    {books.panels.map(panel => <Card key={panel.id}>
      <CardHeading title={panel.title} />
      <PluginSections contribution={panel} controls={controls} />
    </Card>)}
    {books.settings.map(settings => <Card key={settings.id}>
      <CardHeading title={settings.label} />
      <PluginSections contribution={settings} controls={controls} />
    </Card>)}
    <Inline role="group" aria-label="插件命令" justify="end">{books.commands.map(command =>
      <PluginControl key={command.id} label={command.label} action={command.action} controls={controls} />)}
    </Inline>
  </Stack>

  const actions = <IconButton icon="chevronLeft" label="返回插件页" autoFocus onClick={back} />
  const content = <Card><PluginSections contribution={route} controls={controls} /></Card>
  if (route.template === 'settings') return <SettingsPage title={route.title} actions={actions}>{content}</SettingsPage>
  if (route.template === 'status') return <DashboardPage title={route.title} actions={actions} panel={content}
    tools={<Field label="模拟读取结果"><Select ref={picker} value={reading} options={options}
      onChange={event => select(event.currentTarget.value as Reading)} /></Field>} />
  return <ResourcePage title={route.title} actions={actions} list={content} />
}
