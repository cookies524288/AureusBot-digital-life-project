import { useState } from 'react'

import { queryClient, queryKeys } from '../../lib/query'
import { Button, Card, ConfirmDialog, Dialog, EmptyState, FormRow, IconButton, NoticeSurface, Stack, Textarea } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { formatRecordTime } from '../timeline-data'
import { createMemo, deleteMemo, errorMessage, monitorKeys, updateMemo, type Memo } from './monitor-data'

const maxMemoLength = 200

type EditorState = { mode: 'create' } | { mode: 'edit'; memo: Memo }

function refreshMemos() {
  void Promise.all([
    queryClient.invalidateQueries({ queryKey: monitorKeys.status }),
    queryClient.invalidateQueries({ queryKey: queryKeys.overview }),
  ])
}

export function MemoCard({ memos, enabled = true }: { memos: Memo[]; enabled?: boolean }) {
  const [editor, setEditor] = useState<EditorState | null>(null)
  const [draft, setDraft] = useState('')
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [pendingDelete, setPendingDelete] = useState<Memo | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const trimmed = draft.trim()

  function openCreate() {
    setDraft('')
    setSaveError(null)
    setEditor({ mode: 'create' })
  }

  function openEdit(memo: Memo) {
    setDraft(memo.content)
    setSaveError(null)
    setEditor({ mode: 'edit', memo })
  }

  function closeEditor() {
    if (saving) return
    setEditor(null)
    setSaveError(null)
  }

  async function save() {
    if (!editor || saving) return
    if (!trimmed) {
      setSaveError('请填写备忘录内容。')
      return
    }
    setSaving(true)
    setSaveError(null)
    try {
      if (editor.mode === 'create') await createMemo(trimmed)
      else await updateMemo(editor.memo.id, trimmed)
      setEditor(null)
      refreshMemos()
    } catch (error) {
      setSaveError(errorMessage(error))
    } finally {
      setSaving(false)
    }
  }

  async function confirmDelete() {
    if (!pendingDelete || deleting) return
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteMemo(pendingDelete.id)
      setPendingDelete(null)
      refreshMemos()
    } catch (error) {
      setDeleteError(errorMessage(error))
      setPendingDelete(null)
    } finally {
      setDeleting(false)
    }
  }

  return <>
    <Card role="region" className="monitor-card monitor-memo-card" aria-label="备忘录">
      <header className="monitor-card-bar">
        <h2>备忘录 · {memos.length}</h2>
        {enabled && (
          <Button
            size="sm"
            variant="ghost"
            className="monitor-memo-add"
            aria-label="新增备忘录"
            onClick={openCreate}
          >
            <Icon name="edit" />新增
          </Button>
        )}
      </header>
      <div className="monitor-card-body monitor-memo-body">
        {deleteError && <NoticeSurface tone="danger" className="monitor-memo-error">{deleteError}</NoticeSurface>}
        {memos.length ? (
          <ul className="monitor-memo-list">
            {memos.map(memo => (
              <li key={memo.id} className="monitor-memo-item">
                <div className="monitor-memo-main">
                  <p className="monitor-memo-content">{memo.content}</p>
                  <p className="monitor-memo-meta">
                    #{memo.id} · 更新于 <time dateTime={memo.updated_at}>{formatRecordTime(memo.updated_at)}</time>
                  </p>
                </div>
                {enabled && (
                  <div className="monitor-memo-actions">
                    <IconButton
                      size="sm"
                      variant="ghost"
                      icon="edit"
                      label={`编辑备忘录 #${memo.id}`}
                      onClick={() => openEdit(memo)}
                    />
                    <IconButton
                      size="sm"
                      variant="ghost"
                      icon="trash"
                      label={`删除备忘录 #${memo.id}`}
                      onClick={() => setPendingDelete(memo)}
                    />
                  </div>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <div className="monitor-memo-empty">
            <EmptyState compact title={enabled ? '还没有记下备忘录。' : '备忘录当前未开启。'} />
          </div>
        )}
      </div>
    </Card>

    <Dialog
      open={editor !== null}
      title={editor?.mode === 'edit' ? `编辑备忘录 #${editor.memo.id}` : '新增备忘录'}
      dismissible={!saving}
      onOpenChange={open => { if (!open) closeEditor() }}
      actions={
        <>
          <Button disabled={saving} onClick={closeEditor}>取消</Button>
          <Button variant="primary" loading={saving} disabled={!trimmed} onClick={() => void save()}>
            保存
          </Button>
        </>
      }
    >
      <Stack gap="sm">
        <FormRow label="事项内容" description={`长期保留，不会按时间过期 · ${trimmed.length} / ${maxMemoLength}`}>
          <Textarea
            rows={4}
            maxLength={maxMemoLength}
            value={draft}
            placeholder="记下正在推进的事…"
            onChange={event => {
              setDraft(event.target.value)
              if (saveError) setSaveError(null)
            }}
          />
        </FormRow>
        {saveError && <NoticeSurface tone="danger">{saveError}</NoticeSurface>}
      </Stack>
    </Dialog>

    <ConfirmDialog
      open={pendingDelete !== null}
      title="删除备忘录"
      message={pendingDelete ? `确定删除备忘录 #${pendingDelete.id}「${pendingDelete.content}」吗？删除后无法恢复。` : ''}
      confirmLabel="确认删除"
      cancelLabel="取消"
      danger
      pending={deleting}
      onCancel={() => { if (!deleting) setPendingDelete(null) }}
      onConfirm={() => void confirmDelete()}
    />
  </>
}
