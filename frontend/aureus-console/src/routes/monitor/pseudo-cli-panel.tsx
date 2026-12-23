import { Disclosure, IconButton } from '../../ui'
import { MemoryPanel } from './memory-panel'
import { ShellIcon } from '../../shell-icons'
import { useEffect, useState } from 'react'
import { ApiError } from '../../lib/api'
import { errorMessage, readRequestImage, type PseudoCliSnapshot, type RequestImage } from './monitor-data'

function RequestImageBody({ image }: { image: RequestImage }) {
  const [url, setUrl] = useState<string>()
  const [failure, setFailure] = useState<string>()
  useEffect(() => {
    const controller = new AbortController()
    let objectUrl: string | undefined
    void readRequestImage(image.image_ref, controller.signal).then(file => {
      if (controller.signal.aborted) return
      objectUrl = URL.createObjectURL(file)
      setUrl(objectUrl)
    }).catch(error => {
      if (!controller.signal.aborted) setFailure(error instanceof ApiError && error.status === 404
        ? '该请求的图片已失效。' : errorMessage(error))
    })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [image.image_ref])
  if (failure) return <p role="alert">{failure}</p>
  return url ? <img src={url} alt={image.label} /> : <p role="status">正在读取图片…</p>
}

function RequestImagePanel({ image }: { image: RequestImage }) {
  const [open, setOpen] = useState(false)
  return <Disclosure className="monitor-request-image" summary={'查看图片 ' + image.position + ' · ' + image.label}
    onToggle={event => setOpen(event.currentTarget.open)}>
    {open && <RequestImageBody image={image} />}
  </Disclosure>
}

export function resolveTerminalLayers(snapshot: PseudoCliSnapshot): string[] {
  if (snapshot.layers && snapshot.layers.length > 0) return snapshot.layers
  if (snapshot.mode === 'in_conversation') {
    return snapshot.active_scope ? ['大厅', snapshot.active_scope] : ['大厅']
  }
  if (snapshot.mode === 'lobby') return ['大厅']
  return ['待机']
}

function CopyRequest({ text }: { text: string }) {
  const [copied, setCopied] = useState<boolean>()
  async function copyContext() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  return <>
    {copied !== undefined && <span className="monitor-terminal-status" role="status">
      {copied ? '已复制' : '复制失败，可选中文本手动复制'}
    </span>}
    <IconButton className="monitor-terminal-copy" icon="copy" label="复制上下文"
      disabled={!text} onClick={() => void copyContext()} />
  </>
}

export function PseudoCliPanel({ snapshot }: { snapshot: PseudoCliSnapshot }) {
  const [inspect, setInspect] = useState(false)
  const text = snapshot.model_context_text || '[暂无可显示的已发出请求]'
  const status = snapshot.request_status && { completed: '已完成', failed: '调用失败', cancelled: '已取消' }[snapshot.request_status]
  const layers = resolveTerminalLayers(snapshot)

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
        <CopyRequest key={snapshot.request_started_at || text} text={snapshot.model_context_text} />
        <span className="monitor-terminal-chrome" aria-hidden="true">
          <span className="monitor-terminal-win-btn">─</span>
          <span className="monitor-terminal-win-btn">□</span>
          <span className="monitor-terminal-win-btn">×</span>
        </span>
      </div>
    </header>
    <div className="monitor-pseudo-cli-screen monitor-terminal-screen" role="region" tabIndex={0} aria-label="最近一次有调用记录的请求">
      {snapshot.model_context_text && <p className="monitor-terminal-origin">
        最近发出的 Planner 请求 · {snapshot.request_source || '来源未记录'} · {status || '结果未知'}
        {snapshot.request_started_at && <time dateTime={snapshot.request_started_at}>
          {' · 发起于 '}{new Date(snapshot.request_started_at).toLocaleString()}
        </time>}
        <br />含私密内容，仅供已登录的维护者查看。
      </p>}
      {snapshot.model_context_text && snapshot.request_images?.map(image =>
        <RequestImagePanel key={image.image_ref} image={image} />)}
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
