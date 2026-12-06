import { Link } from '@tanstack/react-router'

import { Inline } from '../../ui'
import '../console-pages.css'
import './home.css'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH,
  MEMORY_HOME_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH,
} from './paths'

type MemoryTab = 'text' | 'pictures' | 'flow' | 'transfer' | 'inspection' | 'operations'
export type MemorySubTab = 'text' | 'profiles' | 'graph'

/** 长期记忆的唯一页头：固定 h1、可选子页标题和两行页签（D288）。 */
export function MemoryPageHeader({ current, subtitle, subnav }: {
  current: MemoryTab
  subtitle?: string
  subnav?: MemorySubTab
}) {
  const mainCurrent = (tab: MemoryTab) => subnav
    ? (current === tab ? { 'data-current': 'section' } as const : {})
    : (current === tab ? { 'aria-current': 'page' } as const : {})
  return <header className="console-page-header console-memory-header">
    <Inline className="console-memory-title-row" align="baseline">
      <h1 id="memory-page-title">长期记忆</h1>
      {subtitle && <h2 className="console-memory-subtitle">{subtitle}</h2>}
    </Inline>
    <nav className="console-memory-nav" aria-label="长期记忆工作台">
      <Inline className="console-memory-main-tabs">
        <Link className="ui-nav-item" preload={false} to={MEMORY_HOME_PATH} {...mainCurrent('text')}>记忆查询</Link>
        <Link className="ui-nav-item" preload={false} to={PICTURE_MEMORY_PATH} {...mainCurrent('pictures')}>图片记忆</Link>
        <Link className="ui-nav-item" preload={false} to={MEMORY_FLOW_PATH} {...mainCurrent('flow')}>记忆流</Link>
        <Link className="ui-nav-item" preload={false} to={MEMORY_TRANSFER_PATH} {...mainCurrent('transfer')}>导入导出</Link>
        <Inline className="console-memory-maintenance" align="stretch" role="group" aria-label="记忆维护">
          <Link className="ui-nav-item" preload={false} to={MEMORY_INSPECTION_PATH} {...mainCurrent('inspection')}>记忆检修</Link>
          <Link className="ui-nav-item" preload={false} to={MEMORY_OPERATIONS_PATH} {...mainCurrent('operations')}>记忆移除</Link>
        </Inline>
      </Inline>
      {subnav && <Inline className="console-memory-subtabs" role="group" aria-label="查询内容">
        <Link className="ui-nav-item" preload={false} to={TEXT_MEMORY_PATH} aria-current={subnav === 'text' ? 'page' : undefined}>文字记忆</Link>
        <Link className="ui-nav-item" preload={false} to={PROFILE_MAINTENANCE_PATH} aria-current={subnav === 'profiles' ? 'page' : undefined}>人物画像</Link>
        <Link className="ui-nav-item" preload={false} to={GRAPH_MEMORY_PATH} aria-current={subnav === 'graph' ? 'page' : undefined}>关系图</Link>
      </Inline>}
    </nav>
  </header>
}
