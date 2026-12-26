import { useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { queryClient, queryKeys } from '../../lib/query'
import { Button, Card, ConfirmDialog, Dialog, EmptyState, FormRow, IconButton, NoticeSurface, Stack, Textarea } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { formatRecordTime } from '../timeline-data'
import { createMemo, deleteMemo, errorMessage, memoConflict, monitorKeys, permissionDenied, updateMemo,
  type Memo, type MemoTarget } from './monitor-data'

const maxMemoLength = 200

type MemoAction = { mode: 'create' } | { mode: 'edit' | 'delete'; memo: MemoTarget }

function refreshMemos() {
  void Promise.all([
    queryClient.invalidateQueries({ queryKey: monitorKeys.status }),
    queryClient.invalidateQueries({ queryKey: queryKeys.overview }),
  ])
}

function MemoDialog({ action, close, paused }: {
  action: MemoAction; close: (message?: string) => void; paused: boolean
}) {
  const [draft, setDraft] = useState(action.mode === 'edit' ? action.memo.content : '')
  const [latest, setLatest] = useState<MemoTarget>()
  const [error, setError] = useState<string>()
  const [missing, setMissing] = useState(false)
  const [saving, setSaving] = useState(false)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const trimmed = draft.trim()

  async function submit() {
    if (saving || missing || paused || (action.mode !== 'delete' && !trimmed)) return
    setSaving(true)
    setError(undefined)
    try {
      if (action.mode === 'create') await createMemo(trimmed)
      else if (action.mode === 'edit') await updateMemo(latest ?? action.memo, trimmed)
      else await deleteMemo(latest ?? action.memo)
      close()
      refreshMemos()
    } catch (failure) {
      if (permissionDenied(failure)) {
        close(errorMessage(failure))
        refreshMemos()
        return
      }
      if (failure instanceof ApiError && failure.detail?.code === 'memo_over_capacity') refreshMemos()
      if (action.mode !== 'create') {
        const conflict = memoConflict(failure, latest ?? action.memo)
        if (conflict) {
          setLatest(conflict)
          refreshMemos()
          textarea.current?.focus()
          return
        }
        if (failure instanceof ApiError && failure.status === 404) {
          refreshMemos()
          if (action.mode === 'delete') close('这条备忘录已被删除或替换。')
          else {
            setMissing(true)
            setLatest(undefined)
            textarea.current?.focus()
          }
          return
        }
      }
      const message = failure instanceof ApiError && failure.status === 422
        ? '请核对内容和版本。若页面已过期，请先复制草稿，再刷新页面。'
        : errorMessage(failure)
      if (action.mode === 'delete') close(message)
      else setError(message)
    } finally {
      setSaving(false)
    }
  }

  if (action.mode === 'delete') {
    const target = latest ?? action.memo
    return <ConfirmDialog
      key={target.revision}
      open
      title={latest ? '重新确认删除' : '删除备忘录'}
      message={<Stack gap="sm">
        {latest && <NoticeSurface tone="warn">内容已更新，请核对最新内容。</NoticeSurface>}
        <p className="monitor-memo-content">备忘录 #{target.id}「{target.content}」</p>
        删除后无法恢复。
      </Stack>}
      confirmLabel={latest ? '删除最新版本' : '确认删除'}
      danger
      pending={saving}
      onCancel={() => { if (!saving) close() }}
      onConfirm={submit}
    />
  }

  return <Dialog
    open
    title={action.mode === 'edit' ? `编辑备忘录 #${action.memo.id}` : '新增备忘录'}
    dismissible={!saving}
    onOpenChange={open => { if (!open && !saving) close() }}
    actions={<>
      <Button disabled={saving} onClick={() => close()}>{missing ? '关闭' : '取消'}</Button>
      {!missing && <Button variant="primary" loading={saving} disabled={paused || !trimmed} onClick={() => void submit()}>
        {latest ? '已核对，保存我的草稿' : '保存'}
      </Button>}
    </>}
  >
    <Stack gap="sm">
      {latest && <NoticeSurface tone="warn">
        内容已更新。保存草稿会覆盖以下最新内容。
        <p className="monitor-memo-content">{latest.content}</p>
      </NoticeSurface>}
      {missing && <NoticeSurface tone="danger">这条备忘录已被删除或替换，无法保存。你仍可复制草稿。</NoticeSurface>}
      <FormRow label={latest || missing ? '我的草稿' : '事项内容'}
        description={`长期保留，不会按时间过期 · ${trimmed.length} / ${maxMemoLength}`}>
        <Textarea
          ref={textarea}
          rows={4}
          maxLength={maxMemoLength}
          value={draft}
          readOnly={saving || missing}
          placeholder="记下正在推进的事…"
          onChange={event => {
            setDraft(event.target.value)
            setError(undefined)
          }}
        />
      </FormRow>
      {paused ? <NoticeSurface tone="warn">备忘录已超出上限，暂停新增。请先复制草稿，再前往设置调整上限。</NoticeSurface>
        : error && <NoticeSurface tone="danger">{error}</NoticeSurface>}
    </Stack>
  </Dialog>
}

export function MemoCard({ memos, enabled, maxItems, overCapacity }: {
  memos: Memo[]; enabled: boolean; maxItems: number; overCapacity: boolean
}) {
  const [action, setAction] = useState<MemoAction | null>(null)
  const [error, setError] = useState<string>()

  function open(next: MemoAction) {
    setError(undefined)
    setAction(next)
  }

  function close(message?: string) {
    setAction(null)
    setError(message)
  }

  return <>
    <Card role="region" className="monitor-card monitor-memo-card" aria-label="备忘录">
      <header className="monitor-card-bar">
        <h2>备忘录 · {memos.length} / {maxItems}</h2>
        {enabled && (
          <Button
            size="sm"
            variant="ghost"
            className="monitor-memo-add"
            aria-label="新增备忘录"
            disabled={overCapacity}
            onClick={() => open({ mode: 'create' })}
          >
            <Icon name="edit" />新增
          </Button>
        )}
      </header>
      <div className="monitor-card-body monitor-memo-body">
        {enabled && overCapacity && <NoticeSurface tone="warn" className="monitor-memo-error">
          备忘录已超出上限，暂停新增。可继续编辑、删除，或前往<a href="/config?focus=heartbeat.memos_max_items">设置</a>调整上限。
        </NoticeSurface>}
        {error && <NoticeSurface tone="danger" className="monitor-memo-error">{error}</NoticeSurface>}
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
                      onClick={() => open({ mode: 'edit', memo })}
                    />
                    <IconButton
                      size="sm"
                      variant="ghost"
                      icon="trash"
                      label={`删除备忘录 #${memo.id}`}
                      onClick={() => open({ mode: 'delete', memo })}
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

    {enabled && action && <MemoDialog action={action} close={close} paused={action.mode === 'create' && overCapacity} />}
  </>
}
