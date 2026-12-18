import { useNavigate, useRouter } from '@tanstack/react-router'

import { offerGraphQuery } from './graph-handoff'
import { MemoryPanel } from './memory-page'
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

  return <MemoryPanel className="console-memory-text-page" title="文字记忆">
    <TextMemoryView focusSearch={focusSearch} hideHeading openGraph={openGraph} />
  </MemoryPanel>
}
