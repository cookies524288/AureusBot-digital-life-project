import { useNavigate, useRouter } from '@tanstack/react-router'

import { offerGraphQuery } from './graph-handoff'
import { GRAPH_MEMORY_PATH } from './paths'
import TextMemoryView from './text'

export default function TextMemoryRoute() {
  const router = useRouter()
  const navigate = useNavigate()

  function openGraph(query: string) {
    const clear = offerGraphQuery(query, cancel => router.subscribe('onBeforeNavigate', event => {
      if (event.toLocation.pathname !== GRAPH_MEMORY_PATH) cancel()
    }))
    void navigate({ to: GRAPH_MEMORY_PATH }).catch(clear)
  }

  return <TextMemoryView openGraph={openGraph} />
}
