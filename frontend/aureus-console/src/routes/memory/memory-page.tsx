import { Outlet, useRouterState } from '@tanstack/react-router'
import type { ReactNode } from 'react'

import { ResourcePage, RoutePanel } from '../../ui'
import { TabStrip } from '../../ui/Tabs'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH,
  PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH,
} from './paths'

const destinations = [
  [TEXT_MEMORY_PATH, '文字记忆'],
  [PROFILE_MAINTENANCE_PATH, '人物画像'],
  [GRAPH_MEMORY_PATH, '关系图'],
  [PICTURE_MEMORY_PATH, '图片记忆'],
  [MEMORY_FLOW_PATH, '记忆流'],
] as const

export function MemoryPageHeader({ current }: { current: string }) {
  return <TabStrip links label="长期记忆工作台" current={current}
    items={destinations.map(([id, label]) => ({ id, label }))} />
}

export default function MemoryWorkbench() {
  const pathname = useRouterState({ select: state => state.matches.at(-1)?.pathname })
  // The home alias opens the text directory.
  const current = destinations.find(([path]) => path === pathname)?.[0] ?? TEXT_MEMORY_PATH
  return <ResourcePage workbench panelFeedback title="长期记忆" headingId="memory-page-title"
    tools={<MemoryPageHeader current={current} />} panel={<Outlet />} />
}

export function MemoryPanel({ title, children }: { title: string; children: ReactNode }) {
  return <RoutePanel scrollable title={title}>{children}</RoutePanel>
}
