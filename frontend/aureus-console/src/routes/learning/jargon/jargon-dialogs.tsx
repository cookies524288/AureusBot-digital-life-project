import { EditForm } from '../../../ui/Editing'
import { useState } from 'react'

import { LoadingDots, Badge, DecisionButton, IconButton, Checkbox, ConfirmDialog, Dialog, Disclosure, EmptyState, Field, FilePicker, Inline,
  Input, ListRow, NoticeSurface, RecordList, Select, Stack, Text, Textarea } from '../../../ui'
import { accessRevoked, learningError } from '../api'
import { readJargonPackage, type Jargon, type JargonChat } from './jargon-data'
import type { JargonBrowser } from './use-jargon'

function chatOptions(chats: JargonChat[]) {
  return chats.map(chat => ({ value: chat.session_id,
    label: chat.account_id ? `${chat.chat_name}（账号 ${chat.account_id}）` : chat.chat_name }))
}

function JargonEditor({ browser, item }: { browser: JargonBrowser; item?: Jargon }) {
  const [content, setContent] = useState(item?.content ?? '')
  const [meaning, setMeaning] = useState(item?.meaning ?? '')
  const [source, setSource] = useState(browser.filters.source)
  function save() { browser.act({ kind: 'save', id: item?.id, draft: { content, meaning, source } }) }
  return <EditForm id="jargon-editor" onSubmit={event => { event.preventDefault(); save() }}><Stack>
    <Field label="黑话"><Input required maxLength={80} value={content} disabled={browser.busy}
      onChange={event => setContent(event.currentTarget.value)} /></Field>
    <Field label="含义"><Textarea maxLength={160} rows={3} value={meaning} disabled={browser.busy}
      onChange={event => setMeaning(event.currentTarget.value)} /></Field>
    {!item && <>
      <Field label="聊天来源（可选）" description="仅用于管理和去重，可跨会话使用。"><Select value={source} disabled={browser.busy} onChange={event => setSource(event.currentTarget.value)}
        options={[{ value: '', label: '共享资料' }, ...chatOptions(browser.chats.data?.data ?? [])]} /></Field>
      {browser.chats.error && <NoticeSurface tone="danger">{learningError(browser.chats.error)}</NoticeSurface>}
    </>}
    {item && <Stack gap="sm">
      <Inline gap="xs">
        <Text>来源</Text>
        {[...new Set([item.chat_name, ...item.chat_names].filter(Boolean))].map(name => <Badge key={name}>{name}</Badge>)}
        {!item.chat_name && !item.chat_names.some(Boolean) && <Text>无来源名称</Text>}
      </Inline>
      <Inline><Badge>{item.created_by === 'MANUAL' ? '手动记录' : '学习记录'}</Badge>
        <Text>出现 {item.count} 次</Text><Text>{item.is_global ? '不标注来源' : '标注来源'}</Text>
        <Text>{item.is_enabled ? '已启用' : '已停用'}</Text></Inline>
      {item.created_timestamp != null && <Text>创建时间：{new Date(item.created_timestamp * 1000).toLocaleString('zh-CN')}</Text>}
      {item.updated_timestamp != null && <Text>最近活动：{new Date(item.updated_timestamp * 1000).toLocaleString('zh-CN')}</Text>}
      <Disclosure summary="证据与上下文">
        {browser.evidence.isLoading && <LoadingDots label="正在读取证据…" />}
        {browser.evidence.error && <NoticeSurface tone="danger">{learningError(browser.evidence.error)}</NoticeSurface>}
        {browser.evidence.data && !browser.evidence.error && <Stack gap="xs">
          {browser.evidence.data.example && <Text>{browser.evidence.data.example}</Text>}
          {browser.evidence.data.package_source && <Text>资料包来源：{browser.evidence.data.package_source}</Text>}
          {browser.evidence.data.evidence_ids.length > 0 && <Inline gap="xs">
            <Text>消息编号</Text>
            {browser.evidence.data.evidence_ids.map(id => <Badge key={id}>{id}</Badge>)}
          </Inline>}
          {browser.evidence.data.source_refs.length > 0 && <RecordList label="证据来源">{browser.evidence.data.source_refs.map(reference =>
            <ListRow key={reference}>{reference}</ListRow>)}</RecordList>}
        </Stack>}
        {(browser.evidence.data === null || (browser.evidence.data && !browser.evidence.data.example && !browser.evidence.data.package_source
          && !browser.evidence.data.evidence_ids.length && !browser.evidence.data.source_refs.length)) && <Text>没有可显示的证据。</Text>}
      </Disclosure>
    </Stack>}
  </Stack></EditForm>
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
    <DecisionButton choice="cancel" disabled={busy} onClick={dismiss} />
    <IconButton icon="upload" label="导入" variant="primary" loading={busy} disabled={!file || (!global && !sources.length)} onClick={() => void submit()} />
  </>}><Stack>
    <Field label="黑话 JSON 文件"><FilePicker accept=".json,application/json" disabled={busy}
      onChange={event => { setFile(event.currentTarget.files?.[0]); setError('') }} /></Field>
    <Checkbox label="不标注来源" checked={global} disabled={busy} onCheckedChange={checked => setGlobal(checked)} />
    <Text>来源仅用于管理和去重，可跨会话使用。</Text>
    {!global && <Field label="来源聊天" description="可选多个聊天。"><Select multiple value={sources} disabled={busy}
      onChange={event => setSources(Array.from(event.currentTarget.selectedOptions, option => option.value))}
        options={chatOptions(browser.chats.data?.data ?? [])} /></Field>}
    <Field label="重复项处理"><Select value={conflict} disabled={busy}
      onChange={event => setConflict(event.currentTarget.value === 'overwrite' ? 'overwrite' : 'skip')}
        options={[{ value: 'skip', label: '跳过重复' }, { value: 'overwrite', label: '覆盖重复' }]} /></Field>
    {(error || browser.error) && <NoticeSurface tone="danger">{error || browser.error}</NoticeSurface>}
  </Stack></Dialog>
}

function ExportJargons({ browser }: { browser: JargonBrowser }) {
  const [selectedOnly, setSelectedOnly] = useState(browser.selected.size > 0)
  const [includeChatInfo, setIncludeChatInfo] = useState(false)
  return <Dialog open title="导出黑话" dismissible={!browser.busy} onOpenChange={() => browser.showDialog()} actions={<>
    <DecisionButton choice="cancel" disabled={browser.busy} onClick={() => browser.showDialog()} />
    <IconButton icon="download" label="导出" variant="primary" loading={browser.busy} onClick={() => browser.act({ kind: 'export',
      ids: selectedOnly ? [...browser.selected] : undefined, includeChatInfo })} />
  </>}><Stack>
    <Field label="导出范围"><Select value={selectedOnly ? 'selected' : 'all'} disabled={browser.busy}
      onChange={event => setSelectedOnly(event.currentTarget.value === 'selected')}
        options={[{ value: 'all', label: '全部黑话' },
          { value: 'selected', disabled: !browser.selected.size, label: `所选 ${browser.selected.size} 条` }]} /></Field>
    <Checkbox label="包含聊天目标信息" checked={includeChatInfo} disabled={browser.busy} onCheckedChange={checked => setIncludeChatInfo(checked)} />
    {browser.error && <NoticeSurface tone="danger">{browser.error}</NoticeSurface>}
  </Stack></Dialog>
}

export function JargonDialogs({ browser }: { browser: JargonBrowser }) {
  const { dialog, busy, error, detail } = browser
  const close = () => browser.showDialog()
  if (!dialog) return null
  if (dialog.kind === 'import') return <ImportJargons browser={browser} />
  if (dialog.kind === 'export') return <ExportJargons browser={browser} />
  if (dialog.kind === 'delete') return <ConfirmDialog open danger pending={busy} title={dialog.title} confirmLabel="移入回收站"
    message={<Stack><Text>将 {dialog.ids.length} 条黑话移入回收站？恢复时保留原启用状态。</Text>
      {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}</Stack>}
    onCancel={close} onConfirm={() => browser.act({ kind: 'delete', ids: dialog.ids })} />
  const item = dialog.kind === 'detail' && !accessRevoked(detail.error) ? detail.data?.data : undefined
  return <Dialog open title={dialog.kind === 'detail' ? '黑话详情' : '新增黑话'} dismissible={!busy} onOpenChange={close}
    actions={<><IconButton icon="close" label="关闭" disabled={busy} onClick={close} />
      <IconButton icon="save" label="保存" variant="primary" loading={busy} disabled={dialog.kind === 'detail' && !item}
        type="submit" form="jargon-editor" /></>}>
    <Stack>
      {dialog.kind === 'detail' && detail.isPending && <LoadingDots label="正在读取黑话详情…" />}
      {dialog.kind === 'detail' && detail.error && <NoticeSurface tone="danger">{learningError(detail.error)}</NoticeSurface>}
      {dialog.kind === 'detail' && detail.isSuccess && !item && <EmptyState title="没有这条黑话" />}
      {(dialog.kind === 'create' || item) && <JargonEditor key={item?.id ?? 'new'} item={item} browser={browser} />}
      {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}
    </Stack>
  </Dialog>
}
