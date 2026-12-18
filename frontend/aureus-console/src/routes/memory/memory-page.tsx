import { Link, Outlet, useLinkProps, useRouterState } from '@tanstack/react-router'
import type { ReactNode } from 'react'

import { PageHeader, ScrollEdge, useTabIndicator } from '../../ui'
import './home.css'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_TRANSFER_PATH,
  PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH,
} from './paths'

const destinations = [
  [TEXT_MEMORY_PATH, '文字记忆'],
  [PROFILE_MAINTENANCE_PATH, '人物画像'],
  [GRAPH_MEMORY_PATH, '关系图'],
  [PICTURE_MEMORY_PATH, '图片记忆'],
  [MEMORY_FLOW_PATH, '记忆流'],
  [MEMORY_TRANSFER_PATH, '导入导出'],
] as const

export function MemoryPageHeader({ current }: { current: string }) {
  // The home URL is an alias of the text directory. Only mark its destination as current.
  const home = useLinkProps({ to: MEMORY_HOME_PATH, preload: false, activeOptions: { exact: true } })
  const indicator = useTabIndicator<HTMLElement>(current, destinations.length)
  return <div className="console-memory-header">
    <PageHeader headingId="memory-page-title" title={<a {...home} aria-current={undefined}>长期记忆</a>} />
    <nav {...indicator} className="console-memory-nav ui-tab-list" aria-label="长期记忆工作台">
      <span className="ui-tab-indicator" aria-hidden="true" />
      {destinations.map(([path, label]) =>
        <Link key={path} className="ui-nav-item" preload={false} to={path}
          aria-current={current === path ? 'page' : undefined}>{label}</Link>)}
    </nav>
  </div>
}

export default function MemoryWorkbench() {
  const pathname = useRouterState({ select: state => state.matches.at(-1)?.pathname })
  const current = destinations.find(([path]) => path === pathname)?.[0] ?? TEXT_MEMORY_PATH
  return <section className="console-memory-workbench" aria-labelledby="memory-page-title">
    <MemoryPageHeader current={current} />
    <ScrollEdge fill><Outlet /></ScrollEdge>
  </section>
}

/** Each child mounts its own scroll surface once, after the lazy route resolves. */
export function MemoryPanel({ title, className, children }: {
  title: string; className: string; children: ReactNode
}) {
  return <div className="console-memory-content ui-anim-tab-switch">
    <section className={className} aria-label={title}>
      <h2 className="console-memory-subtitle ui-sr-only">{title}</h2>
      {children}
    </section>
  </div>
}
