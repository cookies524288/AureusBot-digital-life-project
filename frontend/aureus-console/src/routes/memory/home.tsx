import { Link } from '@tanstack/react-router'

import '../console-pages.css'
import './home.css'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH,
  MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH,
} from './paths'
import TextMemoryRoute from './text-route'

export default function MemoryHome() {
  return <section className="console-memory-home" aria-labelledby="memory-home-title">
    <header className="console-page-header"><h1 id="memory-home-title">长期记忆</h1></header>
    <nav aria-label="长期记忆工作台" className="console-memory-home-tabs">
      <a className="console-page-button" aria-current="location" href="#memory-home-query">记忆查询</a>
      <Link preload={false} className="console-page-button" to={PICTURE_MEMORY_PATH}>图片记忆</Link>
      <Link preload={false} className="console-page-button" to={MEMORY_FLOW_PATH}>记忆流</Link>
      <Link preload={false} className="console-page-button" to={MEMORY_TRANSFER_PATH}>导入导出</Link>
      <div role="group" aria-label="记忆维护" className="console-memory-home-tabs">
        <Link preload={false} className="console-page-button" to={MEMORY_INSPECTION_PATH}>记忆检修</Link>
        <Link preload={false} className="console-page-button" to={MEMORY_OPERATIONS_PATH}>记忆移除</Link>
      </div>
    </nav>
    <section id="memory-home-query" aria-label="记忆查询">
      <nav className="console-memory-home-tabs console-memory-home-subtabs" aria-label="查询内容">
        <Link preload={false} to={TEXT_MEMORY_PATH}>文字记录</Link>
        <Link preload={false} to={PROFILE_MAINTENANCE_PATH}>人物画像</Link>
        <Link preload={false} to={GRAPH_MEMORY_PATH}>关系图</Link>
      </nav>
      <TextMemoryRoute embedded />
    </section>
  </section>
}
