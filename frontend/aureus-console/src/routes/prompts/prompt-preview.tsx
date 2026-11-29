import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { useInitialReadWait } from '../../lib/wait'
import { denied, errorText, readPreview } from './prompt-data'
import './prompt-preview.css'

export function PromptPreview({ organ, close }: { organ: string; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const [selected, select] = useState('')
  const query = useQuery({ queryKey: ['prompts', 'preview', organ], staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => readPreview(organ, signal) })
  const scenes = denied(query.error) ? undefined : query.data?.scenes
  const scene = scenes?.find(item => item.id === selected) ?? scenes?.[0]
  useInitialReadWait(query.isFetching, Boolean(scenes))
  useEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="prompts-dialog" aria-labelledby="prompts-preview-title" onCancel={close}>
    <header className="console-page-card-heading"><h2 id="prompts-preview-title">{organ.toUpperCase()} · 完整提示词</h2>
      <button type="button" onClick={close}>关闭</button></header>
    <p className="console-page-muted">合成场景，仅预览组装后的提示词，不调用模型。</p>
    {query.isPending && <p role="status">正在读取预览…</p>}
    {query.error && <p className="console-page-error" role="alert">{errorText(query.error)} <button type="button"
      onClick={() => void query.refetch()}>重试预览</button></p>}
    {scene && <>
      <label>运行场景<select value={scene.id} onChange={event => {
        select(event.target.value)
        if (body.current) body.current.scrollTop = 0
      }}>{scenes?.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
      <div className="prompts-preview-body" ref={body}>
        {scene.note && <p className="console-page-muted">{scene.note}</p>}
        {scene.messages.map((message, index) => <section key={index}>
          <h3>{message.role}</h3>
          {typeof message.content === 'string' ? <pre>{message.content}</pre> : message.content.map((part, partIndex) =>
            part.type === 'image' ? <p className="console-page-muted" key={partIndex}>{part.label}</p>
              : <pre key={partIndex}>{part.text}</pre>)}
        </section>)}
      </div>
    </>}
    {scenes?.length === 0 && <p>当前器官没有可预览的场景。</p>}
  </dialog>
}
