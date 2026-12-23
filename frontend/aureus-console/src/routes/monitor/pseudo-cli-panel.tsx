import { Disclosure, IconButton } from '../../ui'
import { MemoryPanel } from './memory-panel'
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
  const [inspect, setInspect] = useState(false)
  const [copyResult, setCopyResult] = useState<{ text: string; success: boolean }>()
  const text = snapshot.model_context_text || '[暂无可显示的已发出请求]'
  const status = snapshot.request_status && { completed: '已完成', failed: '调用失败', cancelled: '已取消' }[snapshot.request_status]
  const layers = resolveTerminalLayers(snapshot)

  async function copyContext() {
    try {
      await navigator.clipboard.writeText(text)
      setCopyResult({ text, success: true })
    } catch {
      setCopyResult({ text, success: false })
    }
  }

  return <>
  <section className="monitor-pseudo-cli monitor-terminal" aria-label="伪 CLI 视野">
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
          视野更新于 {new Date(snapshot.updated_at).toLocaleTimeString()}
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
    <div className="monitor-pseudo-cli-screen monitor-terminal-screen" role="region" tabIndex={0} aria-label="最近一次有调用记录的请求">
      {snapshot.model_context_text && <p className="monitor-terminal-origin">
        最近发出的 Planner 请求（已脱敏） · {snapshot.request_source || '来源未记录'} · {status || '结果未知'}
        {snapshot.request_started_at && <time dateTime={snapshot.request_started_at}>
          {' · 发起于 '}{new Date(snapshot.request_started_at).toLocaleString()}
        </time>}
      </p>}
      <pre>{text}</pre>
    </div>
  </section>
  <div className="monitor-inspection">
    <Disclosure summary="瞬时记忆 · 当前视野">
      {snapshot.updated_at && <time dateTime={snapshot.updated_at}>视野更新于 {new Date(snapshot.updated_at).toLocaleString()}</time>}
      <div className="monitor-terminal-screen" role="region" aria-label="当前视野内容" tabIndex={0}>
        <pre>{snapshot.full_screen_text || '暂无视野内容'}</pre>
      </div>
    </Disclosure>
    <Disclosure summary="记忆" onToggle={event => setInspect(event.currentTarget.open)}>
      {inspect && <MemoryPanel />}
    </Disclosure>
  </div>
  </>
}
