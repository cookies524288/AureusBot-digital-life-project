import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useBlocker } from '@tanstack/react-router'

import { apiData, jsonPost } from '../../lib/api'
import { beginActiveRequest } from '../../lib/wait'
import { validateLearningSearch } from '../learning/learning-search'
import { EDIT_DELAY } from '../config/runtime-draft'
import { learningResourceKeys, queryKeys } from '../../lib/query'
import { LoadingDots, Badge, CardHeading, ConfirmDialog, Dialog, Disclosure, Facts, Field, DecisionButton, IconButton, Inline,
  ListRow, RecordList, Stack, Switch, Text, Textarea } from '../../ui'
import { CollectionNotice } from '../../ui/Collection'
import { isAccessDenied, queryErrorMessage, type Conversation } from './inbox-data'
import { GroupModeration, type Moderation } from './group-moderation'
import { EditForm, OptionRow } from '../../ui/Editing'
import { Destination } from '../../ui/NavItem'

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
    const finish = beginActiveRequest('save')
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
      finish()
      posting.current = false
      setConfirmation(undefined)
      setBusy(false)
    }
  }

  const failure = error ?? query.error ?? (denied ? settingsError ?? noteError : undefined)
  const settingsSaved = settings && savedSettings && !dirtySettings &&
    (Object.keys(savedSettings.undo) as (keyof Settings)[]).every(key => settings[key] === savedSettings.after[key])
  const noteSaved = savedNote && !dirtyNote
  const blank = dirtyNote && !note.content.trim()
  const phase = failure ? 'error' : query.isPending || busy ? 'pending' : 'idle'
  const showRetry = !denied && (query.isError || (query.isPending && query.errorUpdateCount > 0))
  return <Dialog open title={title} dismissible={!busy} onOpenChange={requestClose}
    headerAction={<>
      <CollectionNotice operation="会话设置" phase={phase} message={failure ? queryErrorMessage(failure) : undefined}
        action={showRetry ? { label: '重试', pending: query.isFetching,
          onClick: () => void query.refetch() } : undefined} />
      <IconButton icon="close" label="关闭会话设置" disabled={busy} onClick={requestClose} />
    </>}>
    <Stack>
      {query.isPending && <LoadingDots label="正在读取会话设置…" />}
      {snapshot && settings && <>
        <NavigationGuard dirty={dirty} busy={busy} onBlock={setLeaving} />
        <ConfirmDialog open={discard} danger title="放弃本会话未保存的修改？"
          message="已保存的设置和注意事项会保留，尚未保存的内容将丢弃。"
          confirmLabel="放弃并关闭" cancelLabel="继续编辑" onCancel={() => setDiscard(false)} onConfirm={close} />
        <EditForm onSubmit={event => { event.preventDefault(); void save('settings') }}>
          <OptionRow label="启用自动回复" description={conversation.platform === 'qq'
            ? '关闭后也不主动联系。获准的 QQ 来信仍会记录、标为已读，并可能用于反思。'
            : '关闭后也不主动联系，保留已有记录。'}>
            <Switch checked={settings.enabled} onChange={event => editSettings({ enabled: event.target.checked })} />
          </OptionRow>
          <OptionRow label="允许学习表达与黑话" description="关闭后保留已学内容。">
            <Switch checked={settings.learning_enabled} onChange={event => editSettings({ learning_enabled: event.target.checked })} />
          </OptionRow>
          <Destination to="/learning" search={validateLearningSearch({ tab: 'expression', expressionScope: 'chat:' + scope })}>查看已学表达</Destination>
          <OptionRow label="允许助手自动更新注意事项" description="关闭后仍可读取和手动编辑。">
            <Switch checked={!settings.notes_locked} onChange={event => editSettings({ notes_locked: !event.target.checked })} />
          </OptionRow>
          <Field label="人工固定提示词" description="仅你可改，优先于注意事项。">
            <Textarea rows={3} value={settings.manual_prompt} maxLength={1500}
              onChange={event => editSettings({ manual_prompt: event.target.value })} />
          </Field>
          <CollectionNotice operation="自动保存会话设置" phase={settingsError ? 'error' : settingsSaved ? 'success' : 'idle'}
            message={settingsError ? queryErrorMessage(settingsError) + ' 草稿已保留。' : settingsSaved ? '会话设置已保存。' : undefined} />
          <Inline justify="end">
            {settingsSaved && savedSettings &&
              <IconButton icon="undo" label="撤销设置修改" type="button" disabled={blocked} onClick={() => editSettings(savedSettings.undo)} />}
            {dirtySettings && <IconButton icon="close" label="放弃会话设置草稿" type="button" disabled={busy} onClick={() => {
              edited.current = {}; original.current = {}; setDraft({}); setSettingsError(undefined); setSavedSettings(undefined)
              void query.refetch()
            }} />}
            <IconButton icon="save" label="保存设置" type="submit" variant="primary" disabled={blocked || !dirtySettings} />
          </Inline>
        </EditForm>
        {conversation.platform === 'qq' && conversation.kind === 'group' && <GroupModeration
          key={snapshot.moderation} account={conversation.account_id} group={conversation.recipient_id}
          saved={snapshot.moderation} blocked={blocked} save={async level => {
            setBusy(true)
            setError(undefined)
            const finish = beginActiveRequest('save')
            try {
              await apiData(path + '/moderation', { ...jsonPost({ level, expected: snapshot.moderation }), method: 'PUT' })
            } catch (failure) {
              setError(failure)
            } finally {
              finish()
              await query.refetch()
              setBusy(false)
            }
          }} />}
        <CardHeading title="会话注意事项" />
        {!!snapshot.notes.length && <RecordList label="会话注意事项">{snapshot.notes.map(item => <ListRow key={item.id}>
          <Text preserve>{item.content}</Text>
          <Inline gap="xs" justify="end">
            <Badge>{item.source === 'bot' ? 'AI伙伴' : '维护员'}</Badge>
            <IconButton icon="edit" label={`编辑注意事项 ${item.id}`} disabled={blocked || Boolean(note.content) || note.id != null}
              onClick={() => { editNote({ id: item.id, content: item.content, original: item.content }); noteInput.current?.focus() }} />
            <IconButton icon="trash" variant="danger" label={`移除注意事项 ${item.id}`} disabled={blocked || note.id === item.id}
              onClick={() => setConfirmation({ remove: item })} />
          </Inline>
        </ListRow>)}</RecordList>}
        <EditForm onSubmit={event => { event.preventDefault(); void save('note') }}>
          <Field label={note.id == null ? '新增注意事项' : '编辑注意事项'}
            description={blank && <Text role="alert">注意事项不能为空。删除现有笔记请使用移除按钮。</Text>}>
            <Textarea ref={noteInput} rows={3} value={note.content} maxLength={200} required aria-invalid={blank || undefined}
              onChange={event => editNote({ ...note, content: event.target.value })} />
          </Field>
          <CollectionNotice operation="自动保存注意事项" phase={noteError ? 'error' : noteSaved ? 'success' : 'idle'}
            message={noteError ? queryErrorMessage(noteError) + ' 草稿已保留。'
              : noteSaved ? '会话注意事项已更新。' : undefined} />
          <Inline justify="end">
            {note.id != null && !noteSaved ? <DecisionButton choice="cancel" label="取消编辑"
              disabled={busy} type="button" onClick={() => editNote({ content: '' })} /> : (note.id != null || note.content) &&
              <IconButton icon={note.id == null ? 'broom' : 'check'} label={note.id == null ? '清空草稿' : '完成编辑'}
                disabled={busy} type="button" onClick={() => editNote({ content: '' })} />}
            <IconButton icon="save" label="保存注意事项" type="submit" disabled={blocked || !dirtyNote || !note.content.trim()} />
          </Inline>
        </EditForm>
        {!!snapshot.audit.length && <Disclosure summary="修改历史">
          <RecordList label="修改历史">{snapshot.audit.map(item => <ListRow key={item.id}>
            <Facts items={[
              { label: '修改前', value: <Text preserve>{item.before_content ?? '空'}</Text> },
              { label: '修改后', value: <Text preserve>{item.after_content ?? '空'}</Text> },
            ]} />
            {item.action !== 'rejected' && <IconButton icon="undo" label="恢复此操作前" size="sm" disabled={blocked || note.id != null}
              onClick={() => setConfirmation({ restore: item })} />}
          </ListRow>)}</RecordList>
        </Disclosure>}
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
  return <>
    <IconButton icon="settings" label={title} type="button" onClick={() => setOpen(true)} />
    <SessionSettingsDialog conversation={conversation} title={title} open={open} onOpenChange={setOpen} />
  </>
}
