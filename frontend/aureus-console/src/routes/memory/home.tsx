import '../console-pages.css'
import './home.css'
import { MemoryPageHeader } from './memory-page'
import TextMemoryRoute from './text-route'

export default function MemoryHome() {
  return <section className="console-memory-home" aria-label="长期记忆">
    <MemoryPageHeader current="text" subtitle="记忆查询" subnav="text" />
    <section id="memory-home-query" aria-label="记忆查询">
      <TextMemoryRoute embedded />
    </section>
  </section>
}
