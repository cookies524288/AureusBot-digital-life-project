import { IconButton } from '../../ui'
import { ShellIcon } from '../../shell-icons'
import { useState } from 'react'
import type { PseudoCliSnapshot } from './monitor-data'

export function resolveTerminalLayers(snapshot: PseudoCliSnapshot): string[] {
  if (snapshot.layers && snapshot.layers.length > 0) return snapshot.layers
  if (snapshot.mode === 'in_conversation') {
    return snapshot.active_scope ? ['大厅', snapshot.active_scope] : ['大厅']
  }
  if (snapshot.mode === 'lobby') return ['大厅']
  return ['待机']
}

export function PseudoCliPanel({ snapshot }: { snapshot: PseudoCliSnapshot }) {
  const [copyResult, setCopyResult] = useState<{ text: string; success: boolean }>()
  const text = snapshot.model_context_text || '[待机中 · 等待新来信或下次大厅巡检]'
  const layers = resolveTerminalLayers(snapshot)

  async function copyContext() {
    try {
      await navigator.clipboard.writeText(text)
      setCopyResult({ text, success: true })
    } catch {
      setCopyResult({ text, success: false })
    }
  }

  return <section className="monitor-pseudo-cli monitor-terminal" aria-label="伪 CLI 视野">
    <h2 className="ui-sr-only">伪 CLI 视野</h2>
    <header className="monitor-terminal-bar">
      <div className="monitor-terminal-tabs-area">
        <span className="monitor-terminal-app-icon" aria-hidden="true">
          <ShellIcon name="terminal" />
        </span>
        <ol className="monitor-terminal-tabs" aria-label="当前所在层级">
          {layers.map((layer, index) => {
            const active = index === layers.length - 1
            return <li key={`${index}-${layer}`} className="monitor-terminal-tab" data-active={active || undefined}
              aria-current={active ? 'location' : undefined} title={layer}>
              {active && <span className="monitor-terminal-tab-icon" aria-hidden="true"><ShellIcon name="terminal" /></span>}
              <span className="monitor-terminal-tab-label">{layer}</span>
            </li>
          })}
        </ol>
      </div>
      <div className="monitor-terminal-actions">
        {snapshot.updated_at && <time className="monitor-terminal-time" dateTime={snapshot.updated_at}>
          更新于 {new Date(snapshot.updated_at).toLocaleTimeString()}
        </time>}
        {copyResult?.text === text && copyResult.success && <span className="monitor-terminal-status" role="status">已复制</span>}
        {copyResult?.text === text && !copyResult.success && <span className="monitor-terminal-status" role="status">复制失败，可选中文本手动复制</span>}
        <IconButton className="monitor-terminal-copy" icon="copy" label="复制上下文"
          disabled={!snapshot.model_context_text} onClick={() => void copyContext()} />
        <span className="monitor-terminal-chrome" aria-hidden="true">
          <span className="monitor-terminal-win-btn">─</span>
          <span className="monitor-terminal-win-btn">□</span>
          <span className="monitor-terminal-win-btn">×</span>
        </span>
      </div>
    </header>
    <div className="monitor-pseudo-cli-screen monitor-terminal-screen" role="region" tabIndex={0} aria-label="Bot 最近一次实际收到的上下文">
      <pre>{text}</pre>
    </div>
  </section>
}
