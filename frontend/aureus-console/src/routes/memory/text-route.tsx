import { Link, useNavigate, useRouter } from '@tanstack/react-router'

import { offerGraphQuery } from './graph-handoff'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH,
  MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH,
} from './paths'
import TextMemoryView from './text'

export default function TextMemoryRoute({ embedded = false }: { embedded?: boolean } = {}) {
  const router = useRouter()
  const navigate = useNavigate()

  function openGraph(query: string) {
    const clear = offerGraphQuery(query, cancel => router.subscribe('onBeforeNavigate', event => {
      if (event.toLocation.pathname !== GRAPH_MEMORY_PATH) cancel()
    }))
    void navigate({ to: GRAPH_MEMORY_PATH }).catch(clear)
  }

  if (embedded) return <TextMemoryView focusSearch={false} homeView openGraph={openGraph} />
  return <section className="console-memory-text-page" aria-label="长期记忆文字记录">
    <header className="console-memory-text-heading"><h1>长期记忆</h1></header>
    <div className="console-memory-text-body">
      <nav className="console-memory-main-tabs" aria-label="长期记忆工作台">
        <Link aria-current="location" to={TEXT_MEMORY_PATH}>记忆查询</Link>
        <Link to={PICTURE_MEMORY_PATH}>图片记忆</Link>
        <Link to={MEMORY_FLOW_PATH}>记忆流</Link>
        <Link to={MEMORY_TRANSFER_PATH}>导入导出</Link>
        <span className="console-memory-maintenance" role="group" aria-label="记忆维护">
          <Link to={MEMORY_INSPECTION_PATH}>记忆检修</Link>
          <Link to={MEMORY_OPERATIONS_PATH}>记忆移除</Link>
        </span>
      </nav>
      <section className="console-memory-query-panel" aria-label="记忆查询">
        <div className="console-memory-query-head">
          <nav className="console-memory-subtabs" aria-label="查询内容">
            <Link aria-current="page" to={TEXT_MEMORY_PATH}>文字记录</Link>
            <Link to={PROFILE_MAINTENANCE_PATH}>人物画像</Link>
          </nav>
          <Link className="console-memory-graph-link" to={GRAPH_MEMORY_PATH}>关系图</Link>
        </div>
        <TextMemoryView focusSearch hideHeading openGraph={openGraph} />
      </section>
    </div>
  </section>
}
