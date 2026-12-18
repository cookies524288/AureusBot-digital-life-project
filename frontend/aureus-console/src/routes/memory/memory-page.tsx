import { Link, useLinkProps } from '@tanstack/react-router'

import './home.css'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH,
  MEMORY_HOME_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH,
} from './paths'

type MemoryTab = 'text' | 'pictures' | 'flow' | 'transfer'
export type MemorySubTab = 'text' | 'profiles' | 'graph'

const destinations = [
  ['text', TEXT_MEMORY_PATH, '文字记忆'],
  ['profiles', PROFILE_MAINTENANCE_PATH, '人物画像'],
  ['graph', GRAPH_MEMORY_PATH, '关系图'],
  ['pictures', PICTURE_MEMORY_PATH, '图片记忆'],
  ['flow', MEMORY_FLOW_PATH, '记忆流'],
  ['transfer', MEMORY_TRANSFER_PATH, '导入导出'],
] as const

export function MemoryPageHeader({ current, subtitle, subnav }: {
  current: MemoryTab
  subtitle?: string
  subnav?: MemorySubTab
}) {
  // The home URL is an alias of the text directory. Only mark its destination as current.
  const home = useLinkProps({ to: MEMORY_HOME_PATH, preload: false, activeOptions: { exact: true } })
  return <header className="console-memory-header ui-header-stitch">
    <h1 id="memory-page-title"><a {...home} aria-current={undefined}>长期记忆</a></h1>
    {subtitle && <h2 className="console-memory-subtitle ui-sr-only">{subtitle}</h2>}
    <nav className="console-memory-nav" aria-label="长期记忆工作台">
      {destinations.map(([key, path, label]) =>
        <Link key={key} className="ui-nav-item" preload={false} to={path}
          aria-current={(subnav ?? current) === key ? 'page' : undefined}>{label}</Link>)}
    </nav>
  </header>
}
