import { Button, Disclosure, Field, Switch, Textarea } from '../../ui'
import { useEffect, useState } from 'react'
import { apiData, jsonPost } from '../../lib/api'
import type { Conversation } from './inbox-data'

type Settings = { enabled: boolean; manual_prompt: string; notes_locked: boolean }
type Note = { id: number; content: string; source: string }
type Audit = { id: number; action: string; before_content: string | null; after_content: string | null }
type Snapshot = Settings & { notes: Note[]; audit: Audit[] }
export function sessionSettingsPath(key: Conversation['key']) {
  const scope = JSON.stringify([key.platform, key.account_id, key.kind, key.recipient_id, key.temporary_group_id ?? ''])
  return `/api/sessions/${encodeURIComponent(scope)}`
}

export function SessionSettingsPanel({ conversation, title = "会话设置" }: { conversation: Conversation["key"]; title?: string }) {
  const path = sessionSettingsPath(conversation)
  const [open, setOpen] = useState(false)
  const [snapshot, setSnapshot] = useState<Snapshot>()
  const [draft, setDraft] = useState<Settings>()
  const [editing, setEditing] = useState<number>()
  const [content, setContent] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  function load(data: Snapshot) {
    setSnapshot(data)
    setDraft({ enabled: data.enabled, manual_prompt: data.manual_prompt, notes_locked: data.notes_locked })
  }
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    void apiData<Snapshot>(`${path}/settings`, { signal: controller.signal }).then(load).catch(failure => {
      if (!controller.signal.aborted) setError(String(failure.message ?? failure))
    })
    return () => controller.abort()
  }, [open, path])

  async function change(suffix: string, options: RequestInit) {
    setBusy(true)
    setError('')
    try {
      await apiData(`${path}/${suffix}`, options)
      load(await apiData<Snapshot>(`${path}/settings`))
      setEditing(undefined)
      setContent('')
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure))
    } finally { setBusy(false) }
  }
  return <Disclosure summary={title} onToggle={event => setOpen(event.currentTarget.open)}>
    {error && <p role="alert">{error}</p>}
    {open && !snapshot && !error && <p role="status">正在读取会话设置…</p>}
    {open && snapshot && draft && <>
      <form onSubmit={event => { event.preventDefault(); void change('settings', { ...jsonPost(draft), method: 'PUT' }) }}>
        <Field label="启用自动回复"><Switch checked={draft.enabled} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} /></Field>
        <Field label="锁定 Bot 修改"><Switch checked={draft.notes_locked} onChange={event => setDraft({ ...draft, notes_locked: event.target.checked })} /></Field>
        <label>人工固定提示词<Textarea value={draft.manual_prompt} maxLength={1500} onChange={event => setDraft({ ...draft, manual_prompt: event.target.value })} /></label>
        <Button type="submit" disabled={busy}>保存设置</Button>
      </form>
      <h3>会话注意事项</h3>
      <ul>{snapshot.notes.map(note => <li key={note.id}>{note.content} · {note.source === 'bot' ? 'Bot' : '维护者'}
        <Button type="button" disabled={busy} onClick={() => { setEditing(note.id); setContent(note.content) }}>编辑</Button>
        <Button type="button" disabled={busy} onClick={() => void change(`notes/${note.id}`, { method: 'DELETE' })}>移除</Button>
      </li>)}</ul>
      <form onSubmit={event => { event.preventDefault(); void change(editing == null ? 'notes' : `notes/${editing}`, { ...jsonPost({ content }), method: editing == null ? 'POST' : 'PUT' }) }}>
        <label>{editing == null ? '新增注意事项' : '编辑注意事项'}<Textarea value={content} maxLength={200} required onChange={event => setContent(event.target.value)} /></label>
        <Button type="submit" disabled={busy || !content.trim()}>保存注意事项</Button>
      </form>
      <Disclosure summary="修改历史"><ul>{snapshot.audit.map(item => <li key={item.id}>
        {item.before_content ?? '空'} → {item.after_content ?? '空'}
        {item.action !== 'rejected' && <Button type="button" disabled={busy} onClick={() => void change('notes/rollback', jsonPost({ audit_id: item.id }))}>恢复此操作前</Button>}
      </li>)}</ul></Disclosure>
    </>}
  </Disclosure>
}
