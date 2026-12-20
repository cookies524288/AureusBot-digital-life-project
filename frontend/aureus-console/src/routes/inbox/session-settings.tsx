import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'

import { apiData, jsonPost } from '../../lib/api'
import { learningResourceKeys, queryKeys } from '../../lib/query'
import { Badge, Button, ConfirmDialog, Dialog, Disclosure, Field, IconButton, Inline, ListRow, NoticeSurface, Stack, Switch, Textarea } from '../../ui'
import { isAccessDenied, queryErrorMessage, type Conversation } from './inbox-data'
import { GroupModeration, type Moderation } from './group-moderation'
import './session-settings.css'

type Settings = { enabled: boolean; manual_prompt: string; notes_locked: boolean; learning_enabled: boolean }
type Note = { id: number; content: string; source: string }
type Audit = { id: number; action: string; before_content: string | null; after_content: string | null }
type Snapshot = Settings & { moderation: Moderation; notes: Note[]; audit: Audit[] }
export function sessionSettingsPath(key: Conversation['key']) {
  const scope = JSON.stringify([key.platform, key.account_id, key.kind, key.recipient_id, key.temporary_group_id ?? ''])
  return `/api/sessions/${encodeURIComponent(scope)}`
}

type NoteDraft = { id?: number; content: string }
type Confirmation = { remove: Note } | { restore: Audit }

export function SessionSettingsDialog({ conversation, open, onOpenChange, title = '会话设置' }: {
  conversation: Conversation['key']; open: boolean; onOpenChange: (open: boolean) => void; title?: string
}) {
  const path = sessionSettingsPath(conversation)
  return open && <SessionEditor conversation={conversation} key={path} path={path} title={title} close={() => onOpenChange(false)} />
}

function SessionEditor({ conversation, path, title, close }: { conversation: Conversation['key']; path: string; title: string; close: () => void }) {
  const client = useQueryClient()
  const queryKey = [...queryKeys.sessionSettings, path]
  const query = useQuery({ queryKey, staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => apiData<Snapshot>(`${path}/settings`, { signal }) })
  // Only locally edited fields shadow the live snapshot. Notes are an independent draft.
  const [draft, setDraft] = useState<Partial<Settings>>({})
  const [note, setNote] = useState<NoteDraft>({ content: '' })
  const [confirmation, setConfirmation] = useState<Confirmation>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>()
  const [receipt, setReceipt] = useState<'settings' | 'note'>()
  const noteInput = useRef<HTMLTextAreaElement>(null)
  const denied = isAccessDenied(query.error) || isAccessDenied(error)
  const snapshot = denied ? undefined : query.data
  const blocked = busy || query.isError
  const settings = snapshot && {
    enabled: draft.enabled ?? snapshot.enabled,
    manual_prompt: draft.manual_prompt ?? snapshot.manual_prompt,
    notes_locked: draft.notes_locked ?? snapshot.notes_locked,
    learning_enabled: draft.learning_enabled ?? snapshot.learning_enabled,
  }

  async function save(action: 'settings' | 'note' | Confirmation) {
    if (blocked || !settings || !snapshot) return
    const owner = client.getQueryCache().find({ queryKey })
    const current = () => owner?.isActive() && !isAccessDenied(owner.state.error)
    setBusy(true)
    setError(undefined)
    setReceipt(undefined)
    try {
      if (action === 'settings') {
        const result = await apiData<Snapshot>(`${path}/settings`, { ...jsonPost(settings), method: 'PUT' })
        if (!current()) return
        await client.cancelQueries({ queryKey })
        if (!current()) return
        client.setQueryData(queryKey, result)
        if (snapshot.learning_enabled !== result.learning_enabled) {
          for (const queryKey of [learningResourceKeys.expression, learningResourceKeys.jargon]) {
            void client.invalidateQueries({ queryKey, refetchType: 'none' })
          }
        }
        setDraft(current => Object.fromEntries(Object.entries(current).filter(([key, value]) => settings[key as keyof Settings] !== value)))
        setReceipt('settings')
      } else {
        if (action === 'note') {
          const suffix = note.id == null ? 'notes' : `notes/${note.id}`
          await apiData(`${path}/${suffix}`, { ...jsonPost({ content: note.content }), method: note.id == null ? 'POST' : 'PUT' })
          setNote(current => current === note ? { content: '' } : current)
        } else if ('remove' in action) {
          await apiData(`${path}/notes/${action.remove.id}`, { method: 'DELETE' })
        } else {
          await apiData(`${path}/notes/rollback`, jsonPost({ audit_id: action.restore.id }))
        }
        if (!current()) return
        setReceipt('note')
        await query.refetch()
      }
    } catch (failure) {
      setError(failure)
    } finally {
      setConfirmation(undefined)
      setBusy(false)
    }
  }

  return <Dialog open title={<span className="session-title" title={title}>{title}</span>} className="session-settings" dismissible={!busy} onOpenChange={close}
    headerAction={<IconButton icon="close" className="session-close" label="关闭会话设置" disabled={busy} onClick={close} />}>
    <Stack>
      {error != null && <NoticeSurface tone="danger">{queryErrorMessage(error)}</NoticeSurface>}
      {query.error && <NoticeSurface tone="danger"><Inline>{queryErrorMessage(query.error)}
        {!denied && <Button loading={query.isFetching} onClick={() => void query.refetch()}>重试</Button>}
      </Inline></NoticeSurface>}
      {query.isPending && <p role="status">正在读取会话设置…</p>}
      {snapshot && settings && <>
        <form className="ui-stack" onSubmit={event => { event.preventDefault(); void save('settings') }}>
          <Field className="session-toggle" label="启用自动回复">
            <Switch checked={settings.enabled} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} />
          </Field>
          <Field className="session-toggle" label="允许学习表达与黑话" description="关闭后不会从本会话学习新的表达方式和黑话。">
            <Switch checked={settings.learning_enabled} onChange={event => setDraft({ ...draft, learning_enabled: event.target.checked })} />
          </Field>
          <Field className="session-toggle" label="禁止 Bot 修改注意事项">
            <Switch checked={settings.notes_locked} onChange={event => setDraft({ ...draft, notes_locked: event.target.checked })} />
          </Field>
          <Field label="人工固定提示词">
            <Textarea rows={3} value={settings.manual_prompt} maxLength={1500}
              onChange={event => setDraft({ ...draft, manual_prompt: event.target.value })} />
          </Field>
          <Inline justify="end">
            {receipt === 'settings' && <span role="status">会话设置已保存。</span>}
            <Button type="submit" variant="primary" disabled={blocked}>保存设置</Button>
          </Inline>
        </form>
        {conversation.platform === 'qq' && conversation.kind === 'group' && <GroupModeration
          key={snapshot.moderation} account={conversation.account_id} group={conversation.recipient_id}
          saved={snapshot.moderation} blocked={blocked} save={async level => {
            setBusy(true)
            setError(undefined)
            try {
              await apiData(path + '/moderation', { ...jsonPost({ level, expected: snapshot.moderation }), method: 'PUT' })
            } catch (failure) {
              setError(failure)
            } finally {
              await query.refetch()
              setBusy(false)
            }
          }} />}
        <h3>会话注意事项</h3>
        {!snapshot.notes.length && <p className="session-empty">暂无会话注意事项</p>}
        {!!snapshot.notes.length && <ul>{snapshot.notes.map(item => <ListRow key={item.id}>
          <p>{item.content}</p>
          <Inline gap="xs" justify="end">
            <Badge>{item.source === 'bot' ? 'Bot' : '维护者'}</Badge>
            <IconButton icon="edit" label={`编辑注意事项 ${item.id}`} disabled={blocked || Boolean(note.content) || note.id != null}
              onClick={() => { setNote({ id: item.id, content: item.content }); noteInput.current?.focus() }} />
            <IconButton icon="trash" variant="danger" label={`移除注意事项 ${item.id}`} disabled={blocked || note.id === item.id}
              onClick={() => setConfirmation({ remove: item })} />
          </Inline>
        </ListRow>)}</ul>}
        <form className="ui-stack" onSubmit={event => { event.preventDefault(); void save('note') }}>
          <Field label={note.id == null ? '新增注意事项' : '编辑注意事项'}>
            <Textarea ref={noteInput} rows={3} value={note.content} maxLength={200} required
              onChange={event => setNote({ ...note, content: event.target.value })} />
          </Field>
          <Inline justify="end">
            {receipt === 'note' && <span role="status">会话注意事项已更新。</span>}
            {(note.id != null || note.content) && <Button disabled={busy} onClick={() => setNote({ content: '' })}>
              {note.id != null ? '取消编辑' : '清空草稿'}
            </Button>}
            <Button type="submit" disabled={blocked || !note.content.trim()}>保存注意事项</Button>
          </Inline>
        </form>
        <Disclosure summary="修改历史">
          {!snapshot.audit.length && <p className="session-empty">暂无修改记录</p>}
          <ul>{snapshot.audit.map(item => <ListRow key={item.id}>
            <p>{item.before_content ?? '空'} → {item.after_content ?? '空'}</p>
            {item.action !== 'rejected' && <Button size="sm" disabled={blocked || note.id != null}
              onClick={() => setConfirmation({ restore: item })}>恢复此操作前</Button>}
          </ListRow>)}</ul>
        </Disclosure>
        {confirmation && <ConfirmDialog open pending={busy} danger
          title={'remove' in confirmation ? '移除这条注意事项？' : '恢复到此操作前？'}
          message={'remove' in confirmation ? confirmation.remove.content : `恢复内容：${confirmation.restore.before_content ?? '空'}`}
          onCancel={() => setConfirmation(undefined)} onConfirm={() => save(confirmation)} />}
      </>}
    </Stack>
  </Dialog>
}

/** @deprecated use SessionSettingsDialog with an explicit trigger. */
export function SessionSettingsPanel({ conversation, title = '会话设置' }: { conversation: Conversation['key']; title?: string }) {
  const [open, setOpen] = useState(false)
  return <><Button type="button" onClick={() => setOpen(true)}>{title}</Button><SessionSettingsDialog conversation={conversation} title={title} open={open} onOpenChange={setOpen} /></>
}
