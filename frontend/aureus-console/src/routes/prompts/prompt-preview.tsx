import { Button, Select } from '../../ui'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'

import { organLabel } from '../../lib/organ-labels'
import { useInitialReadWait } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import { denied, errorText, readPreview } from './prompt-data'
import './prompt-preview.css'

const roleLabels: Record<string, string> = {
  system: '系统提示',
  user: '用户输入',
  assistant: '助手回复',
  tool: '工具返回',
}

export function PromptPreview({ organ, close, nested = false }: {
  organ: string; close: () => void; nested?: boolean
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
  useEffect(() => {
    const element = dialog.current
    restoreFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    element?.showModal()
    return () => element?.close()
  }, [])
  function dismiss(element: HTMLDialogElement) {
    element.close()
    restoreFocus.current?.focus()
    close()
  }
  return <dialog ref={dialog} className="ui-dialog prompts-dialog" aria-labelledby={titleId} aria-describedby={descriptionId}
    closedby="any" onKeyDown={event => {
      if (event.key !== 'Escape') return
      event.stopPropagation()
      if (nested) {
        // 两个原生弹窗可能共享一次关闭请求。嵌套预览直接消费按键，只关自己（D313）。
        event.preventDefault()
        dismiss(event.currentTarget)
      }
    }} onCancel={event => {
      event.preventDefault()
      event.stopPropagation()
      dismiss(event.currentTarget)
    }} onClose={event => {
      if (event.currentTarget.open) return
      close()
      restoreFocus.current?.focus()
    }}>
    <div className="prompts-preview-shell">
      <header className="prompts-preview-head"><h3 id={titleId}>{organLabel(organ)} · 完整提示词</h3>
        <form method="dialog"><Button type="submit" className="prompts-preview-close" aria-label="关闭预览" autoFocus>
          <ShellIcon name="close" /></Button></form></header>
      <p id={descriptionId} className="prompts-preview-source">合成场景 · 按当前模板和示例输入组装，不调用模型。实际请求请查看「观察」。</p>
      {scene && <label className="prompts-preview-scene"><span>运行场景</span><Select aria-label="运行场景" value={scene.id} onChange={event => {
        select(event.target.value)
        if (body.current) body.current.scrollTop = 0
      }}>{scenes?.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</Select></label>}
      <div className="prompts-preview-body" ref={body} tabIndex={0}>
        {query.isPending && <p role="status">正在加载…</p>}
        {query.error && <p className="prompts-preview-error" role="alert">{errorText(query.error)} <Button type="button"
          onClick={() => void query.refetch()}>重试预览</Button></p>}
        {scene && <div className="prompts-preview-messages">
          {scene.note && <p className="prompts-preview-note" aria-live="polite">{scene.note}</p>}
          {scene.messages.map((message, index) => <section key={index}>
            <h4>{roleLabels[message.role] ?? message.role}</h4>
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
