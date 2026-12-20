import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link, useBlocker } from '@tanstack/react-router'

import { apiData, jsonPost } from '../../lib/api'
import { validateLearningSearch } from '../learning/learning-search'
import { EDIT_DELAY } from '../config/runtime-draft'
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

type NoteDraft = { id?: number; content: string; original?: string }
type Confirmation = { remove: Note } | { restore: Audit }

function NavigationGuard({ dirty, busy, onBlock }: { dirty: boolean; busy: boolean; onBlock: (blocked: boolean) => void }) {
  const blocker = useBlocker({ shouldBlockFn: () => dirty || busy, withResolver: true, enableBeforeUnload: dirty || busy })
  useEffect(() => onBlock(blocker.status === 'blocked'), [blocker.status, onBlock])
  if (blocker.status !== 'blocked') return null
  return <ConfirmDialog open danger pending={busy} title="离开会话设置？"
    message={busy ? '正在保存，请等待结果。' : dirty ? '离开将丢弃本会话尚未保存的修改。' : '已完成保存。'}
    confirmLabel={dirty ? '放弃并离开' : '离开'} cancelLabel="继续编辑" onCancel={blocker.reset} onConfirm={blocker.proceed} />
}

export function SessionSettingsDialog({ conversation, open, onOpenChange, title = '会话设置' }: {
  conversation: Conversation['key']; open: boolean; onOpenChange: (open: boolean) => void; title?: string
}) {
  const path = sessionSettingsPath(conversation)
  return open && <SessionEditor conversation={conversation} key={path} path={path} title={title} close={() => onOpenChange(false)} />
}

function SessionEditor({ conversation, path, title, close }: { conversation: Conversation['key']; path: string; title: string; close: () => void }) {
  const client = useQueryClient()
  const scope = conversation.kind === 'local' ? JSON.stringify([conversation.platform, 'local'])
    : decodeURIComponent(path.slice('/api/sessions/'.length))
  const queryKey = [...queryKeys.sessionSettings, path]
  const query = useQuery({ queryKey, staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => apiData<Snapshot>(`${path}/settings`, { signal }) })
  // Only locally edited fields shadow the live snapshot. Notes are an independent draft.
  const [draft, setDraft] = useState<Partial<Settings>>({})
  const [note, setNote] = useState<NoteDraft>({ content: '' })
  const [confirmation, setConfirmation] = useState<Confirmation>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>()
  const edited = useRef<Partial<Settings>>({})
  const original = useRef<Partial<Settings>>({})
  const [savedSettings, setSavedSettings] = useState<{ undo: Partial<Settings>; after: Settings }>()
  const [savedNote, setSavedNote] = useState(false)
  const [settingsError, setSettingsError] = useState<unknown>()
  const [noteError, setNoteError] = useState<unknown>()
  const [leaving, setLeaving] = useState(false)
  const [discard, setDiscard] = useState(false)
  const [immediate, setImmediate] = useState(false)
  const posting = useRef(false)
  const noteInput = useRef<HTMLTextAreaElement>(null)
  const denied = [query.error, error, settingsError, noteError].some(isAccessDenied)
  const snapshot = denied ? undefined : query.data
  const blocked = busy || query.isError
  const settings = snapshot && {
    enabled: draft.enabled ?? snapshot.enabled,
    manual_prompt: draft.manual_prompt ?? snapshot.manual_prompt,
    notes_locked: draft.notes_locked ?? snapshot.notes_locked,
    learning_enabled: draft.learning_enabled ?? snapshot.learning_enabled,
  }

  const dirtySettings = Object.keys(draft).length > 0
  const dirtyNote = note.content !== (note.original ?? '')
  const dirty = dirtySettings || dirtyNote
  const gated = leaving || discard || blocked || !snapshot || Boolean(confirmation)
  function requestClose() {
    if (!busy && dirty && !denied) setDiscard(true)
    else if (!busy) close()
  }
  function editSettings(change: Partial<Settings>) {
    if (!snapshot) return
    const keys = Object.keys(change) as (keyof Settings)[]
    const baseline = Object.fromEntries(keys.map(key => [key, snapshot[key]]))
    original.current = { ...baseline, ...original.current }
    edited.current = { ...edited.current, ...change }
    setDraft(edited.current)
    setSettingsError(undefined)
    setSavedSettings(undefined)
    setImmediate(!('manual_prompt' in change))
  }
  function editNote(next: NoteDraft) {
    setNote(next)
    setNoteError(undefined)
    setSavedNote(false)
  }
  useEffect(() => {
    if (gated || !dirtySettings || settingsError) return
    const timer = setTimeout(() => void save('settings', immediate), immediate ? 0 : EDIT_DELAY)
    return () => clearTimeout(timer)
  }, [gated, draft, settingsError, immediate])
  useEffect(() => {
    if (gated || !dirtyNote || !note.content.trim() || noteError) return
    const timer = setTimeout(() => void save('note'), EDIT_DELAY)
    return () => clearTimeout(timer)
  }, [gated, note, noteError])

  async function save(action: 'settings' | 'note' | Confirmation, switchesOnly = false) {
    if (blocked || !settings || !snapshot || posting.current) return
    posting.current = true
    const owner = client.getQueryCache().find({ queryKey })
    const current = () => owner?.isActive() && !isAccessDenied(owner.state.error)
    setBusy(true)
    setError(undefined)
    try {
      if (action === 'settings') {
        setSettingsError(undefined)
        const undo = { ...original.current }
        const sent = { ...settings }
        if (switchesOnly) {
          delete undo.manual_prompt
          sent.manual_prompt = snapshot.manual_prompt
          setImmediate(false)
        }
        const expected = { ...sent, ...undo }
        const result = await apiData<Snapshot>(path + '/settings', { ...jsonPost({ ...sent, expected }), method: 'PUT' })
        if (!current()) return
        await client.cancelQueries({ queryKey })
        if (!current()) return
        client.setQueryData(queryKey, result)
        if (snapshot.learning_enabled !== result.learning_enabled) {
          for (const queryKey of [learningResourceKeys.expression, learningResourceKeys.jargon]) {
            void client.invalidateQueries({ queryKey, refetchType: 'none' })
          }
        }
        edited.current = Object.fromEntries(Object.entries(edited.current).filter(([key, value]) => !(key in undo) || sent[key as keyof Settings] !== value))
        original.current = Object.fromEntries(Object.keys(edited.current).map(name => [name, name in undo ? sent[name as keyof Settings] : original.current[name as keyof Settings]]))
        setDraft(edited.current)
        setSavedSettings({ undo, after: sent })
      } else {
        setNoteError(undefined)
        if (action === 'note') {
          const suffix = note.id == null ? 'notes' : 'notes/' + note.id
          const result = await apiData<{ id: number }>(path + '/' + suffix, {
            ...jsonPost({ content: note.content, expected_content: note.original }), method: note.id == null ? 'POST' : 'PUT',
          })
          if (!current()) return
          // Continue typing into the same row even when an initial POST finishes late.
          setNote(latest => ({ ...latest, id: result.id, original: note.content.trim(),
            content: latest === note ? note.content.trim() : latest.content }))
        } else if ('remove' in action) {
          await apiData(path + '/notes/' + action.remove.id, { method: 'DELETE' })
        } else {
          await apiData(path + '/notes/rollback', jsonPost({ audit_id: action.restore.id }))
        }
        if (!current()) return
        setSavedNote(true)
        await query.refetch()
      }
    } catch (failure) {
      if (action === 'settings') setSettingsError(failure)
      else if (action === 'note') setNoteError(failure)
      else setError(failure)
    } finally {
      posting.current = false
      setConfirmation(undefined)
      setBusy(false)
    }
  }

  return <Dialog open title={<span className="session-title" title={title}>{title}</span>} className="session-settings" dismissible={!busy} onOpenChange={requestClose}
    headerAction={<IconButton icon="close" className="session-close" label="关闭会话设置" disabled={busy} onClick={requestClose} />}>
    <Stack>
      {error != null && <NoticeSurface tone="danger">{queryErrorMessage(error)}</NoticeSurface>}
      {query.error && <NoticeSurface tone="danger"><Inline>{queryErrorMessage(query.error)}
        {!denied && <Button loading={query.isFetching} onClick={() => void query.refetch()}>重试</Button>}
      </Inline></NoticeSurface>}
      {denied && !query.error && !error && <NoticeSurface tone="danger">{queryErrorMessage(settingsError ?? noteError)}</NoticeSurface>}
      {query.isPending && <p role="status">正在读取会话设置…</p>}
      {snapshot && settings && <>
        <NavigationGuard dirty={dirty} busy={busy} onBlock={setLeaving} />
        <p role="status">{busy ? '正在保存本会话修改…' : '会话开关立即保存，文字暂停输入后自动保存。'}</p>
        <ConfirmDialog open={discard} danger title="放弃本会话未保存的修改？"
          message="已保存的设置和注意事项会保留，尚未保存的内容将丢弃。"
          confirmLabel="放弃并关闭" cancelLabel="继续编辑" onCancel={() => setDiscard(false)} onConfirm={close} />
        <form className="ui-stack" onSubmit={event => { event.preventDefault(); void save('settings') }}>
          <Field className="session-toggle" label="启用自动回复" description={conversation.platform === 'qq'
            ? '关闭后不自动回复，也不主动联系。获准的 QQ 来信仍会记录并标为已读，符合条件的来信仍可作为反思素材。学习权限单独设置。'
            : '关闭后不自动回复，也不主动联系。已有记录会保留，学习权限单独设置。'}>
            <Switch checked={settings.enabled} onChange={event => editSettings({ enabled: event.target.checked })} />
          </Field>
          <Field className="session-toggle" label="允许学习表达与黑话" description="关闭后停止从本会话学习新的表达方式和黑话，保留已学内容。与学习页共用这个开关。">
            <Switch checked={settings.learning_enabled} onChange={event => editSettings({ learning_enabled: event.target.checked })} />
          </Field>
          <Link to="/learning" search={validateLearningSearch({ tab: 'expression', expressionScope: 'chat:' + scope })}>查看本会话学习权限和已学表达</Link>
          <Field className="session-toggle" label="允许助手自动更新注意事项" description="关闭后原有笔记仍可读取，你仍可手动编辑。固定规则始终只能由你修改。">
            <Switch checked={!settings.notes_locked} onChange={event => editSettings({ notes_locked: !event.target.checked })} />
          </Field>
          <Field label="人工固定提示词" description="你为本会话指定的固定规则，优先于注意事项。">
            <Textarea rows={3} value={settings.manual_prompt} maxLength={1500}
              onChange={event => editSettings({ manual_prompt: event.target.value })} />
          </Field>
          <Inline justify="end">
            {settingsError != null && <p role="alert">{queryErrorMessage(settingsError)} 草稿已保留。</p>}
            {savedSettings && !dirtySettings && (Object.keys(savedSettings.undo) as (keyof Settings)[]).every(key => settings[key] === savedSettings.after[key]) && <>
              <span role="status">会话设置已保存。</span>
              <Button type="button" disabled={blocked} onClick={() => editSettings(savedSettings.undo)}>撤销设置修改</Button>
            </>}
            {dirtySettings && <Button type="button" disabled={busy} onClick={() => {
              edited.current = {}; original.current = {}; setDraft({}); setSettingsError(undefined); setSavedSettings(undefined)
              void query.refetch()
            }}>放弃会话设置草稿</Button>}
            <Button type="submit" variant="primary" disabled={blocked || !dirtySettings}>保存设置</Button>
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
        <p>这些笔记会随本会话提供给助手，不能覆盖固定规则。可以在修改历史中撤销。</p>
        {!snapshot.notes.length && <p className="session-empty">暂无会话注意事项</p>}
        {!!snapshot.notes.length && <ul>{snapshot.notes.map(item => <ListRow key={item.id}>
          <p>{item.content}</p>
          <Inline gap="xs" justify="end">
            <Badge>{item.source === 'bot' ? 'Bot' : '维护者'}</Badge>
            <IconButton icon="edit" label={`编辑注意事项 ${item.id}`} disabled={blocked || Boolean(note.content) || note.id != null}
              onClick={() => { editNote({ id: item.id, content: item.content, original: item.content }); noteInput.current?.focus() }} />
            <IconButton icon="trash" variant="danger" label={`移除注意事项 ${item.id}`} disabled={blocked || note.id === item.id}
              onClick={() => setConfirmation({ remove: item })} />
          </Inline>
        </ListRow>)}</ul>}
        <form className="ui-stack" onSubmit={event => { event.preventDefault(); void save('note') }}>
          <Field label={note.id == null ? '新增注意事项' : '编辑注意事项'}>
            <Textarea ref={noteInput} rows={3} value={note.content} maxLength={200} required
              onChange={event => editNote({ ...note, content: event.target.value })} />
          </Field>
          <Inline justify="end">
            {noteError != null && <p role="alert">{queryErrorMessage(noteError)} 草稿已保留。</p>}
            {dirtyNote && !note.content.trim() && <p role="alert">注意事项不能为空。删除现有笔记请使用移除按钮。</p>}
            {savedNote && !dirtyNote && <span role="status">会话注意事项已更新。{note.id != null && '点击「完成编辑」后可在下方「修改历史」中恢复。'}</span>}
            {(note.id != null || note.content) && <Button disabled={busy} type="button" onClick={() => editNote({ content: '' })}>
              {note.id != null ? dirtyNote || !savedNote ? '取消编辑' : '完成编辑' : '清空草稿'}
            </Button>}
            <Button type="submit" disabled={blocked || !dirtyNote || !note.content.trim()}>保存注意事项</Button>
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
