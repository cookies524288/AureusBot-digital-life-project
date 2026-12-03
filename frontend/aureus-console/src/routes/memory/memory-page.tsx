import { Link } from '@tanstack/react-router'

import '../console-pages.css'
import './home.css'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH,
  MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH,
} from './paths'

type MemoryTab = 'text' | 'pictures' | 'flow' | 'transfer' | 'inspection' | 'operations'

/** 旧版长期记忆页头与六项主导航；各子页共用，保证标题、页签与内容区起点一致（D122）。 */
export function MemoryPageHeader({ current }: { current: MemoryTab }) {
  const currentTab = (tab: MemoryTab) => current === tab ? 'location' as const : undefined
  return <>
    <header className="console-page-header"><h2>长期记忆</h2></header>
    <nav aria-label="长期记忆工作台" className="console-memory-home-tabs">
      <Link preload={false} className="console-page-button" to={TEXT_MEMORY_PATH} aria-current={currentTab('text')}>记忆查询</Link>
      <Link preload={false} className="console-page-button" to={PICTURE_MEMORY_PATH} aria-current={currentTab('pictures')}>图片记忆</Link>
      <Link preload={false} className="console-page-button" to={MEMORY_FLOW_PATH} aria-current={currentTab('flow')}>记忆流</Link>
      <Link preload={false} className="console-page-button" to={MEMORY_TRANSFER_PATH} aria-current={currentTab('transfer')}>导入导出</Link>
      <div role="group" aria-label="记忆维护" className="console-memory-home-tabs">
        <Link preload={false} className="console-page-button" to={MEMORY_INSPECTION_PATH} aria-current={currentTab('inspection')}>记忆检修</Link>
        <Link preload={false} className="console-page-button" to={MEMORY_OPERATIONS_PATH} aria-current={currentTab('operations')}>记忆移除</Link>
      </div>
    </nav>
  </>
}

/** 旧版“查询内容”子页签与关系图入口，用于关系图所在的查询面板。 */
export function MemoryQueryHeader() {
  return <div className="console-memory-query-head">
    <nav className="console-memory-subtabs" aria-label="查询内容">
      <Link preload={false} to={TEXT_MEMORY_PATH}>文字记录</Link>
      <Link preload={false} to={PROFILE_MAINTENANCE_PATH}>人物画像</Link>
    </nav>
    <Link preload={false} className="console-memory-graph-link" to={GRAPH_MEMORY_PATH} aria-current="page">关系图</Link>
  </div>
}
