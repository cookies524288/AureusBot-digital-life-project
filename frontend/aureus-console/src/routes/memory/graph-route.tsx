import { useNavigate } from '@tanstack/react-router'
import { useLayoutEffect, useRef, useState } from 'react'

import { useConsoleLive } from '../../lib/console-live'
import GraphMemoryView from './graph'
import { takeGraphQuery } from './graph-handoff'
import { MemoryPageHeader, MemoryQueryHeader } from './memory-page'
import { TEXT_MEMORY_PATH } from './paths'

export default function GraphMemoryRoute() {
  const navigate = useNavigate()
  const live = useConsoleLive()
  const consumed = useRef(false)
  const [query, setQuery] = useState<string>()
  useLayoutEffect(() => {
    if (consumed.current) return
    consumed.current = true
    setQuery(takeGraphQuery())
  }, [])

  if (query === undefined) return null
  return <section className="console-memory-home console-memory-subpage" aria-label="关系图">
    <MemoryPageHeader current="text" />
    <section className="console-memory-query-panel console-memory-panel">
      <MemoryQueryHeader />
      <GraphMemoryView initialQuery={query} live={live}
        onReturnToText={() => { void navigate({ to: TEXT_MEMORY_PATH }) }} />
    </section>
  </section>
}
