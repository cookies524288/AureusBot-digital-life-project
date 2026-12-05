import { Button, Input } from '../../ui'
import { type FormEvent, useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'

import { ApiError } from '../../lib/api'
import { graphGrantChannel, graphGrantChoices, listGraphGrants, saveGraphGrant, type GraphBatch, type GraphCategory } from './graph-data'

const choices = Object.entries(graphGrantChoices) as [GraphCategory, string][]

function BatchForm({ batch, busy, save }: {
  batch: GraphBatch; busy: boolean; save(categories: GraphCategory[], password: string): void
}) {
  const form = useRef<HTMLFormElement>(null)

  function submit(revoke: boolean, event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault()
    if (busy || !form.current?.reportValidity()) return
    const values = new FormData(form.current)
    const password = form.current.elements.namedItem('password') as HTMLInputElement
    password.value = ''
    save(revoke ? [] : choices.filter(([category]) => values.has(category)).map(([category]) => category), String(values.get('password')))
  }

  return <form ref={form} onSubmit={event => submit(false, event)}>
    <fieldset className="stack" disabled={busy}>
      <legend>{batch.instance}</legend>
      {choices.map(([category, label]) => <label key={category} className="row">
        <input type="checkbox" className="ui-input" name={category} defaultChecked={batch.categories.includes(category)} />{label}
      </label>)}
      <label>确认当前网页密码<Input type="password" name="password" autoComplete="current-password" required /></label>
      <div className="console-graph-actions">
        <Button type="submit">保存展示授权</Button>
        <Button type="button" disabled={!batch.categories.length} onClick={() => submit(true)}>撤回本批授权</Button>
      </div>
    </fieldset>
  </form>
}

export function GraphGrantManager({ onSaving }: { onSaving(saving: boolean, changed?: boolean): void }) {
  const [expanded, setExpanded] = useState(false)
  const [result, setResult] = useState<Awaited<ReturnType<typeof listGraphGrants>>>()
  const [generation, setGeneration] = useState(0)
  const [busy, setBusy] = useState(false)
  const [receipt, setReceipt] = useState('')
  const [error, setError] = useState('')
  const [listError, setListError] = useState('')
  const write = useRef<AbortController>(null)

  useEffect(() => {
    if (!expanded) { setResult(undefined); setListError(''); return }
    const request = new AbortController()
    setListError('')
    setResult(undefined)
    void listGraphGrants(request.signal).then(value => {
      if (!request.signal.aborted) setResult(value)
    }, (failure: Error) => {
      if (!request.signal.aborted) setListError(failure.message)
    })
    return () => { request.abort() }
  }, [expanded, generation])

  useEffect(() => {
    function close() { setExpanded(false); setReceipt(''); setError('') }
    function visibility() { if (document.hidden) close() }
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('pagehide', close)
    return () => {
      document.removeEventListener('visibilitychange', visibility)
      window.removeEventListener('pagehide', close)
      write.current?.abort()
    }
  }, [])

  async function save(batch: string, categories: GraphCategory[], password: string) {
    if (write.current) return
    const request = new AbortController()
    write.current = request
    flushSync(() => { setBusy(true); setReceipt(''); setError(''); onSaving(true) })
    let succeeded = false
    try {
      await saveGraphGrant(batch, categories, password, request.signal)
      if (request.signal.aborted) return
      succeeded = true
      const updates = new BroadcastChannel(graphGrantChannel)
      updates.postMessage('changed')
      updates.close()
      setReceipt(categories.length ? '图谱展示授权已更新。' : '本批图谱展示授权已撤回。')
      setGeneration(value => value + 1)
    } catch (failure) {
      if (request.signal.aborted) return
      setError(failure instanceof Error ? failure.message : '无法保存图谱展示授权。')
      if (failure instanceof ApiError && failure.status === 404) setGeneration(value => value + 1)
    } finally {
      write.current = null
      if (!request.signal.aborted) { setBusy(false); onSaving(false, succeeded) }
    }
  }

  return <details className="stack" open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>管理图谱展示授权</summary>
    {expanded && <div className="stack">
      <p>只列已登记的发布批次，不预览内容。浏览授权不改变资料本身或内部召回。</p>
      {listError ? <div role="alert">{listError} <Button type="button" onClick={() => setGeneration(value => value + 1)}>重试读取批次</Button></div>
        : !result ? <p role="status">正在读取发布批次…</p>
        : !result.enabled ? <p role="status">当前未接入展示授权管理。</p>
        : result.items.length ? result.items.map(batch => <BatchForm key={`${generation}:${batch.batch_id}`} batch={batch} busy={busy}
          save={(categories, password) => { void save(batch.batch_id, categories, password) }} />)
        : <p role="status">没有可授权的发布批次。旧批次需从原已校验来源重新发布。</p>}
    </div>}
    {busy && <p role="status">正在保存图谱展示授权…</p>}
    {receipt && <p role="status">{receipt}</p>}
    {error && <p role="alert">{error}</p>}
  </details>
}
