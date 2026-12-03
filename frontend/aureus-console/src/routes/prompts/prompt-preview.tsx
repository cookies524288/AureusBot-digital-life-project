import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'

import { useInitialReadWait } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import { denied, errorText, readPreview } from './prompt-data'
import './prompt-preview.css'

export function PromptPreview({ organ, close, closeParent, restoreParentFocus }: {
  organ: string; close: () => void; closeParent?: () => void; restoreParentFocus?: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const descriptionId = useId()
  const [selected, select] = useState('')
  const query = useQuery({ queryKey: ['prompts', 'preview', organ], staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => readPreview(organ, signal) })
  const scenes = denied(query.error) ? undefined : query.data?.scenes
  const scene = scenes?.find(item => item.id === selected) ?? scenes?.[0]
  useInitialReadWait(query.isFetching, Boolean(scenes))
  const restoreFocus = useRef<HTMLElement | null>(null)
  const escapePending = useRef(false)
  const restoreFocusOnClose = useRef(true)
  useEffect(() => {
    const element = dialog.current
    restoreFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog ref={dialog} className="prompts-dialog" aria-labelledby={titleId} aria-describedby={descriptionId}
    closedby="any" onKeyDown={event => {
      if (closeParent && event.key === 'Escape') escapePending.current = true
    }} onKeyUp={event => {
      if (event.key === 'Escape') escapePending.current = false
    }} onCancel={event => {
      if (!closeParent) return
      event.preventDefault()
      const closeEditor = escapePending.current
      escapePending.current = false
      if (closeEditor) restoreFocusOnClose.current = false
      close()
      if (closeEditor) {
        closeParent()
        requestAnimationFrame(() => restoreParentFocus?.())
      }
    }} onClose={event => {
      if (event.currentTarget.open) return
      close()
      if (restoreFocusOnClose.current) restoreFocus.current?.focus()
    }}>
    <div className="prompts-preview-shell">
      <header className="prompts-preview-head"><h3 id={titleId}>{organ.toUpperCase()} · 完整提示词</h3>
        <form method="dialog"><button type="submit" className="prompts-preview-close" aria-label="关闭预览" autoFocus>
          <ShellIcon name="close" /></button></form></header>
      <p id={descriptionId} hidden>合成场景，仅预览组装后的提示词，不调用模型。</p>
      {scene && <label className="prompts-preview-scene"><span>运行场景</span><select aria-label="运行场景" value={scene.id} onChange={event => {
        select(event.target.value)
        if (body.current) body.current.scrollTop = 0
      }}>{scenes?.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>}
      <div className="prompts-preview-body" ref={body} tabIndex={0}>
        {query.isPending && <p role="status">正在加载…</p>}
        {query.error && <p className="prompts-preview-error" role="alert">{errorText(query.error)} <button type="button"
          onClick={() => void query.refetch()}>重试预览</button></p>}
        {scene && <div className="prompts-preview-messages">
          {scene.note && <p className="prompts-preview-note">{scene.note}</p>}
          {scene.messages.map((message, index) => <section key={index}>
            <h4>{message.role}</h4>
            {typeof message.content === 'string' ? <pre>{message.content}</pre> : message.content.map((part, partIndex) =>
              part.type === 'image' ? <p className="prompts-preview-muted" key={partIndex}>{part.label}</p>
                : <pre key={partIndex}>{part.text}</pre>)}
          </section>)}
        </div>}
        {scenes?.length === 0 && <p>当前器官没有可预览的场景。</p>}
      </div>
    </div>
  </dialog>
}
