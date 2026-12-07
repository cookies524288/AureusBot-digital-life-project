import { Badge, Button, Dialog, Disclosure, EmptyState, Field, Inline, ListRow, NoticeSurface, Stack, Switch, Textarea } from '../../ui'
import { useEffect, useState } from 'react'
import { apiData, jsonPost } from '../../lib/api'
import type { Conversation } from './inbox-data'

type Settings = { enabled: boolean; manual_prompt: string; notes_locked: boolean; learning_enabled: boolean }
type Note = { id: number; content: string; source: string }
type Audit = { id: number; action: string; before_content: string | null; after_content: string | null }
type Snapshot = Settings & { notes: Note[]; audit: Audit[] }
export function sessionSettingsPath(key: Conversation['key']) {
  const scope = JSON.stringify([key.platform, key.account_id, key.kind, key.recipient_id, key.temporary_group_id ?? ''])
  return `/api/sessions/${encodeURIComponent(scope)}`
}

export function SessionSettingsDialog({ conversation, open, onOpenChange, title = "会话设置" }: { conversation: Conversation["key"]; open: boolean; onOpenChange: (open: boolean) => void; title?: string }) {
  const path = sessionSettingsPath(conversation)
  const [snapshot, setSnapshot] = useState<Snapshot>()
  const [draft, setDraft] = useState<Settings>()
  const [editing, setEditing] = useState<number>()
  const [content, setContent] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  function load(data: Snapshot) {
    setSnapshot(data)
    setDraft({
      enabled: data.enabled,
      manual_prompt: data.manual_prompt,
      notes_locked: data.notes_locked,
      learning_enabled: Boolean(data.learning_enabled),
    })
  }
  useEffect(() => {
    setSnapshot(undefined)
    setDraft(undefined)
    setEditing(undefined)
    setContent('')
    setError('')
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
  return <Dialog open={open} title={title} onOpenChange={onOpenChange} headerAction={<Button onClick={() => onOpenChange(false)}>关闭</Button>}><Stack>
    {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}
    {open && !snapshot && !error && <p role="status">正在读取会话设置…</p>}
    {open && snapshot && draft && <>
      <form className="ui-stack" onSubmit={event => { event.preventDefault(); void change('settings', { ...jsonPost(draft), method: 'PUT' }) }}>
        <Field label="启用自动回复"><Switch checked={draft.enabled} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} /></Field>
        <Field label="允许学习表达与黑话" description="关闭后不会从本会话学习新的表达方式和黑话；默认关闭。">
          <Switch checked={draft.learning_enabled} onChange={event => setDraft({ ...draft, learning_enabled: event.target.checked })} />
        </Field>
        <Field label="锁定 Bot 修改"><Switch checked={draft.notes_locked} onChange={event => setDraft({ ...draft, notes_locked: event.target.checked })} /></Field>
        <Field label="人工固定提示词"><Textarea value={draft.manual_prompt} maxLength={1500} onChange={event => setDraft({ ...draft, manual_prompt: event.target.value })} /></Field>
        <Button type="submit" disabled={busy}>保存设置</Button>
      </form>
      <h3>会话注意事项</h3>{!snapshot.notes.length && <EmptyState title="暂无会话注意事项" />}
      <ul className="ui-list">{snapshot.notes.map(note => <ListRow key={note.id}><Stack><p>{note.content}</p><Inline><Badge>{note.source === 'bot' ? 'Bot' : '维护者'}</Badge>
        <Button type="button" disabled={busy} onClick={() => { setEditing(note.id); setContent(note.content) }}>编辑</Button>
        <Button type="button" disabled={busy} onClick={() => void change(`notes/${note.id}`, { method: 'DELETE' })}>移除</Button>
      </Inline></Stack></ListRow>)}</ul>
      <form className="ui-stack" onSubmit={event => { event.preventDefault(); void change(editing == null ? 'notes' : `notes/${editing}`, { ...jsonPost({ content }), method: editing == null ? 'POST' : 'PUT' }) }}>
        <Field label={editing == null ? '新增注意事项' : '编辑注意事项'}><Textarea value={content} maxLength={200} required onChange={event => setContent(event.target.value)} /></Field>
        <Button type="submit" disabled={busy || !content.trim()}>保存注意事项</Button>
      </form>
      <Disclosure summary="修改历史"><ul>{snapshot.audit.map(item => <li key={item.id}>
        {item.before_content ?? '空'} → {item.after_content ?? '空'}
        {item.action !== 'rejected' && <Button type="button" disabled={busy} onClick={() => void change('notes/rollback', jsonPost({ audit_id: item.id }))}>恢复此操作前</Button>}
      </li>)}</ul></Disclosure>
    </>}
  </Stack></Dialog>
}

/** @deprecated use SessionSettingsDialog with an explicit trigger. */
export function SessionSettingsPanel({ conversation, title = '会话设置' }: { conversation: Conversation['key']; title?: string }) {
  const [open, setOpen] = useState(false)
  return <><Button type="button" onClick={() => setOpen(true)}>{title}</Button><SessionSettingsDialog conversation={conversation} title={title} open={open} onOpenChange={setOpen} /></>
}
