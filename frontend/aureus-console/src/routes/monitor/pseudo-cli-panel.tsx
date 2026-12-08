import { Card, Disclosure, Grid, Inline, Stack } from '../../ui'
import type { PseudoCliSnapshot } from './monitor-data'

const categories = ['发声与互动', '窗口与翻页', '记忆与助手', '大厅行动']

export function PseudoCliPanel({ snapshot }: { snapshot: PseudoCliSnapshot }) {
  const memory = snapshot.working_memory
  return <Card className="monitor-pseudo-cli" role="region" aria-label="伪 CLI 视野">
    <header className="monitor-card-bar">
      <h2>伪 CLI 视野</h2>
      <Inline gap="sm" wrap>
        <span>{snapshot.mode === 'in_conversation' ? snapshot.active_scope : snapshot.mode === 'lobby' ? '大厅' : '待机'}</span>
        {snapshot.updated_at && <time dateTime={snapshot.updated_at}>更新于 {new Date(snapshot.updated_at).toLocaleTimeString()}</time>}
      </Inline>
    </header>
    <Grid className="monitor-pseudo-cli-grid">
      <Stack className="monitor-pseudo-cli-screen" aria-label="Bot 当前看到的界面">
        <pre>{snapshot.full_screen_text}</pre>
      </Stack>
      <Stack className="monitor-pseudo-cli-memory">
        <Disclosure summary={`精选工作记忆${memory.items.length ? ` · ${memory.items.length}` : ''}`}>
          {memory.summary && <p className="monitor-pseudo-cli-summary">{memory.summary}</p>}
          {memory.items.length ? <ul>{memory.items.map(item => <li key={item.record_id}>
            <p>{item.content}</p><small>{item.why} · {item.scope || item.source}</small>
          </li>)}</ul> : <p>目前没有精选条目。</p>}
        </Disclosure>
        <Disclosure summary="最近行为轨迹">
          {memory.activities.length ? <ol>{memory.activities.map((activity, index) =>
            <li key={`${activity.timestamp}-${index}`}><time dateTime={activity.timestamp}>{new Date(activity.timestamp).toLocaleTimeString()}</time> {activity.summary}</li>
          )}</ol> : <p>暂无行为记录。</p>}
        </Disclosure>
        <Disclosure summary="最近三条独白">
          {memory.monologues.length ? <ol>{memory.monologues.map((line, index) => <li key={index}>{line}</li>)}</ol>
            : <p>暂无独白。</p>}
        </Disclosure>
      </Stack>
    </Grid>
    <div className="monitor-pseudo-cli-tools" aria-label="当前可用工具">
      {categories.map(category => {
        const tools = snapshot.tools_by_category[category] ?? []
        return tools.length ? <section key={category} aria-label={category}>
          <h3>{category}</h3><ul>{tools.map(tool => <li key={tool.name}><code>{tool.name}</code><span>{tool.brief}</span></li>)}</ul>
        </section> : null
      })}
    </div>
  </Card>
}
