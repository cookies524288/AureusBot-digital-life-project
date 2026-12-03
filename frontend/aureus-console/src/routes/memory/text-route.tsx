import { useNavigate, useRouter } from '@tanstack/react-router'

import { offerGraphQuery } from './graph-handoff'
import { MemoryPageHeader } from './memory-page'
import { GRAPH_MEMORY_PATH } from './paths'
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
    <MemoryPageHeader current="text" subtitle="文字记录" subnav="text" />
    <div className="console-memory-text-body">
      <section className="console-memory-query-panel" aria-label="记忆查询">
        <TextMemoryView focusSearch hideHeading openGraph={openGraph} />
      </section>
    </div>
  </section>
}
