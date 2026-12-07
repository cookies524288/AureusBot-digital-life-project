import { useState } from 'react'

import { Badge, Button, ConfirmDialog, Dialog, Disclosure, EmptyState, Field, FilePicker, Inline, Input,
  NoticeSurface, Select, Stack, Textarea } from '../../../ui'
import { learningError } from '../api'
import { readJargonPackage, type Jargon, type JargonChat } from './jargon-data'
import type { JargonBrowser } from './use-jargon'

function ChatOptions({ chats }: { chats: JargonChat[] }) {
  return <>{chats.map(chat => <option key={chat.session_id} value={chat.session_id}>
    {chat.chat_name}{chat.account_id ? `（账号 ${chat.account_id}）` : ''}
  </option>)}</>
}

function JargonEditor({ browser, item }: { browser: JargonBrowser; item?: Jargon }) {
  const [content, setContent] = useState(item?.content ?? '')
  const [meaning, setMeaning] = useState(item?.meaning ?? '')
  const [source, setSource] = useState(browser.filters.source)
  function save() { browser.act({ kind: 'save', id: item?.id, draft: { content, meaning, source } }) }
  return <form id="jargon-editor" onSubmit={event => { event.preventDefault(); save() }}><Stack>
    <Field label="黑话"><Input required maxLength={80} value={content} disabled={browser.busy}
      onChange={event => setContent(event.currentTarget.value)} /></Field>
    <Field label="含义"><Textarea maxLength={160} rows={3} value={meaning} disabled={browser.busy}
      onChange={event => setMeaning(event.currentTarget.value)} /></Field>
    {!item && <>
      <Field label="关联聊天"><Select value={source} disabled={browser.busy} onChange={event => setSource(event.currentTarget.value)}>
        <option value="">共享资料</option><ChatOptions chats={browser.chats.data?.data ?? []} />
      </Select></Field>
      {browser.chats.error && <NoticeSurface tone="danger">{learningError(browser.chats.error)}</NoticeSurface>}
    </>}
    {item && <Stack gap="sm">
      <p>来源：{[...new Set([item.chat_name, ...item.chat_names].filter(Boolean))].join('、') || '无来源名称'}</p>
      <Inline><Badge>{item.created_by === 'MANUAL' ? '手动记录' : '学习记录'}</Badge>
        <span>出现 {item.count} 次</span><span>{item.is_global ? '全局共享' : '限定来源'}</span>
        <span>{item.is_enabled ? '已启用' : '已停用'}</span></Inline>
      {item.created_timestamp != null && <p>创建时间：{new Date(item.created_timestamp * 1000).toLocaleString('zh-CN')}</p>}
      {item.updated_timestamp != null && <p>更新时间：{new Date(item.updated_timestamp * 1000).toLocaleString('zh-CN')}</p>}
      <Disclosure summary="证据与上下文">
        {browser.evidence.isFetching && <p role="status">正在读取证据…</p>}
        {browser.evidence.error && <NoticeSurface tone="danger">{learningError(browser.evidence.error)}</NoticeSurface>}
        {browser.evidence.data && <Stack gap="xs">
          {browser.evidence.data.example && <p>{browser.evidence.data.example}</p>}
          {browser.evidence.data.package_source && <p>资料包来源：{browser.evidence.data.package_source}</p>}
          {browser.evidence.data.evidence_ids.length > 0 && <p>消息编号：{browser.evidence.data.evidence_ids.join('、')}</p>}
          {browser.evidence.data.source_refs.length > 0 && <ul>{browser.evidence.data.source_refs.map(reference =>
            <li key={reference}>{reference}</li>)}</ul>}
        </Stack>}
        {(browser.evidence.data === null || (browser.evidence.data && !browser.evidence.data.example && !browser.evidence.data.package_source
          && !browser.evidence.data.evidence_ids.length && !browser.evidence.data.source_refs.length)) && <p>没有可显示的证据。</p>}
      </Disclosure>
    </Stack>}
  </Stack></form>
}

function ImportJargons({ browser }: { browser: JargonBrowser }) {
  const [file, setFile] = useState<File>()
  const [sources, setSources] = useState<string[]>([])
  const [global, setGlobal] = useState(false)
  const [conflict, setConflict] = useState<'skip' | 'overwrite'>('skip')
  const [error, setError] = useState('')
  const [reading, setReading] = useState(false)
  const busy = reading || browser.busy
  const dismiss = () => { if (!busy) browser.showDialog() }
  async function submit() {
    if (!file || busy || (!global && !sources.length)) return
    setReading(true); setError('')
    try {
      const records = await readJargonPackage(file)
      browser.act({ kind: 'import', records, sources: global ? [] : sources, conflict, global })
    } catch (cause) { setError(learningError(cause)) }
    finally { setReading(false) }
  }
  return <Dialog open title="导入黑话" dismissible={!busy} onOpenChange={dismiss} actions={<>
    <Button disabled={busy} onClick={dismiss}>取消</Button>
    <Button variant="primary" loading={busy} disabled={!file || (!global && !sources.length)} onClick={() => void submit()}>导入</Button>
  </>}><Stack>
    <Field label="黑话 JSON 文件"><FilePicker accept=".json,application/json" disabled={busy}
      onChange={event => { setFile(event.currentTarget.files?.[0]); setError('') }} /></Field>
    <label><Input type="checkbox" checked={global} disabled={busy} onChange={event => setGlobal(event.currentTarget.checked)} />作为共享资料导入</label>
    {!global && <Field label="关联聊天" description="可选多个聊天。"><Select multiple value={sources} disabled={busy}
      onChange={event => setSources(Array.from(event.currentTarget.selectedOptions, option => option.value))}>
      <ChatOptions chats={browser.chats.data?.data ?? []} />
    </Select></Field>}
    <Field label="重复项处理"><Select value={conflict} disabled={busy}
      onChange={event => setConflict(event.currentTarget.value === 'overwrite' ? 'overwrite' : 'skip')}>
      <option value="skip">跳过重复</option><option value="overwrite">覆盖重复</option>
    </Select></Field>
    {(error || browser.error) && <NoticeSurface tone="danger">{error || browser.error}</NoticeSurface>}
  </Stack></Dialog>
}

function ExportJargons({ browser }: { browser: JargonBrowser }) {
  const [selectedOnly, setSelectedOnly] = useState(browser.selected.size > 0)
  const [includeChatInfo, setIncludeChatInfo] = useState(false)
  return <Dialog open title="导出黑话" dismissible={!browser.busy} onOpenChange={() => browser.showDialog()} actions={<>
    <Button disabled={browser.busy} onClick={() => browser.showDialog()}>取消</Button>
    <Button variant="primary" loading={browser.busy} onClick={() => browser.act({ kind: 'export',
      ids: selectedOnly ? [...browser.selected] : undefined, includeChatInfo })}>导出</Button>
  </>}><Stack>
    <Field label="导出范围"><Select value={selectedOnly ? 'selected' : 'all'} disabled={browser.busy}
      onChange={event => setSelectedOnly(event.currentTarget.value === 'selected')}>
      <option value="all">全部黑话</option>
      <option value="selected" disabled={!browser.selected.size}>所选 {browser.selected.size} 条</option>
    </Select></Field>
    <label><Input type="checkbox" checked={includeChatInfo} disabled={browser.busy}
      onChange={event => setIncludeChatInfo(event.currentTarget.checked)} />包含聊天目标信息</label>
    {browser.error && <NoticeSurface tone="danger">{browser.error}</NoticeSurface>}
  </Stack></Dialog>
}

export function JargonDialogs({ browser }: { browser: JargonBrowser }) {
  const { dialog, busy, error, detail } = browser
  const close = () => browser.showDialog()
  if (!dialog) return null
  if (dialog.kind === 'import') return <ImportJargons browser={browser} />
  if (dialog.kind === 'export') return <ExportJargons browser={browser} />
  if (dialog.kind === 'delete') return <ConfirmDialog open danger pending={busy} title={dialog.title} confirmLabel="移除"
    message={<Stack><p>从学习工作台移除 {dialog.ids.length} 条记录，可在资料维护中恢复。</p>
      {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}</Stack>}
    onCancel={close} onConfirm={() => browser.act({ kind: 'delete', ids: dialog.ids })} />
  if (dialog.kind === 'disable-session') return <ConfirmDialog open danger pending={busy} title="停用整个会话的表达方式和黑话" confirmLabel="确认停用"
    message={<Stack><p>确定停用「{dialog.name}」会话中全部已启用的表达方式和黑话吗？停用后它们不再参与召回，原件与编辑会保留，后续可逐条恢复。</p>
      {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}</Stack>}
    onCancel={close} onConfirm={() => browser.act({ kind: 'disable-session', scope: dialog.scope })} />
  const item = dialog.kind === 'detail' ? detail.data?.data : undefined
  return <Dialog open title={dialog.kind === 'detail' ? '黑话详情' : '新增黑话'} dismissible={!busy} onOpenChange={close}
    actions={<><Button disabled={busy} onClick={close}>关闭</Button>
      <Button variant="primary" loading={busy} disabled={dialog.kind === 'detail' && !item}
        type="submit" form="jargon-editor">保存</Button></>}>
    <Stack>
      {dialog.kind === 'detail' && detail.isPending && <p role="status">正在读取黑话详情…</p>}
      {dialog.kind === 'detail' && detail.error && <NoticeSurface tone="danger">{learningError(detail.error)}</NoticeSurface>}
      {dialog.kind === 'detail' && detail.isSuccess && !item && <EmptyState title="没有这条黑话" />}
      {(dialog.kind === 'create' || item) && <JargonEditor key={item?.id ?? 'new'} item={item} browser={browser} />}
      {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}
    </Stack>
  </Dialog>
}
