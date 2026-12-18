import { IconButton, Card, Inline } from '../../ui'
import { useState } from 'react'
import type { PseudoCliSnapshot } from './monitor-data'

export function PseudoCliPanel({ snapshot }: { snapshot: PseudoCliSnapshot }) {
  const [copyResult, setCopyResult] = useState<{ text: string; success: boolean }>()
  const text = snapshot.model_context_text || '[待机中 · 等待新来信或下次大厅巡检]'

  async function copyContext() {
    try {
      await navigator.clipboard.writeText(text)
      setCopyResult({ text, success: true })
    } catch {
      setCopyResult({ text, success: false })
    }
  }

  return <Card className="monitor-pseudo-cli" role="region" aria-label="伪 CLI 视野">
    <header className="monitor-card-bar">
      <h2>伪 CLI 视野</h2>
      <Inline gap="sm" wrap>
        <span>{snapshot.mode === 'in_conversation' ? snapshot.active_scope : snapshot.mode === 'lobby' ? '大厅' : '待机'}</span>
        {snapshot.updated_at && <time dateTime={snapshot.updated_at}>更新于 {new Date(snapshot.updated_at).toLocaleTimeString()}</time>}
        <IconButton icon="copy" label="复制上下文" disabled={!snapshot.model_context_text} onClick={() => void copyContext()} />
        {copyResult?.text === text && copyResult.success && <span role="status">已复制</span>}
        {copyResult?.text === text && !copyResult.success && <span role="status">复制失败，可选中文本手动复制</span>}
      </Inline>
    </header>
    <div className="monitor-pseudo-cli-screen" role="region" tabIndex={0} aria-label="Bot 最近一次实际收到的上下文">
      <pre>{text}</pre>
    </div>
  </Card>
}
