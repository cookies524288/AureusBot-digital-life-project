import { useNavigate, useRouter } from '@tanstack/react-router'

import { offerGraphQuery } from './graph-handoff'
import { MemoryPageHeader } from './memory-page'
import { GRAPH_MEMORY_PATH } from './paths'
import TextMemoryView from './text'

export default function TextMemoryRoute({ focusSearch = true }: { focusSearch?: boolean } = {}) {
  const router = useRouter()
  const navigate = useNavigate()

  function openGraph(query: string) {
    const clear = offerGraphQuery(query, cancel => router.subscribe('onBeforeNavigate', event => {
      if (event.toLocation.pathname !== GRAPH_MEMORY_PATH) cancel()
    }))
    void navigate({ to: GRAPH_MEMORY_PATH }).catch(clear)
  }

  return <section className="console-memory-text-page" aria-labelledby="memory-page-title">
    <MemoryPageHeader current="text" subtitle="文字记忆" subnav="text" />
    <TextMemoryView focusSearch={focusSearch} hideHeading openGraph={openGraph} />
  </section>
}
