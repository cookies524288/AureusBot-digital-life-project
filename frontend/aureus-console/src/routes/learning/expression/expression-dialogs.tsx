import { ApiError } from '../../../lib/api'
import { LoadingDots, Badge, DecisionButton, IconButton, Dialog, Facts, FilePicker, FormRow, Inline, Metrics, NoticeSurface,
  Select, Stack, Text, Textarea } from '../../../ui'
import { CollectionNotice } from '../../../ui/Collection'
import { accessRevoked } from '../api'
import { chatLabel, expressionDate, legacyMatchedOption } from './expression-data'
import { useExpressionDetail, useExpressionEditor, useLegacyImport, usePackageImport, useSelectedImport } from './expression-dialog-data'

export function ExpressionError({ error }: { error: Error | null }) {
  return error && error.name !== 'AbortError' ? <NoticeSurface tone="danger">{error.message}</NoticeSurface> : null
}

interface ExpressionEditorProps {
  details?: ReturnType<typeof useExpressionDetail>
  chat?: string
  close: () => void
  onSaved: () => void
}

export function ExpressionEditor({ details, chat = '', close, onSaved }: ExpressionEditorProps) {
  const entry = accessRevoked(details?.error) ? undefined : details?.data
  const model = useExpressionEditor(entry, chat, !details, onSaved)
  const editable = !details || !!entry
  const readError = details?.error ?? model.targets.error
  const saveError = model.save.error
  const requestError = saveError instanceof ApiError ? saveError : readError
  const busy = model.save.isPending
  return <Dialog open title={details ? '编辑表达方式' : '手动新增表达方式'} dismissible={!busy} onOpenChange={close}
    actions={<><DecisionButton choice="cancel" onClick={close} disabled={busy} />
      <IconButton icon="save" label="保存表达" variant="primary" loading={busy} disabled={!editable || (!details && model.targets.isPending)}
        onClick={() => model.save.mutate()} /></>}>
    <Stack>
      {details?.isPending && <LoadingDots label="正在读取表达详情…" />}
      {editable && <>
      {entry ? <Facts items={[{ label: '来源', value: entry.chat_name || entry.chat_id || '全局共享' },
        { label: '创建于', value: expressionDate(entry.create_date) }]} />
        : <FormRow label="聊天来源（可选）" description="来源用于管理和去重，可在其他会话使用。"><Select value={model.scope} onChange={event => model.setScope(event.target.value)}
        options={[{ value: '', label: '不标注来源' },
            ...(model.targets.data ?? []).map(target => ({ value: target.chat_id, label: chatLabel(target) }))]} /></FormRow>}
      <FormRow label="情境"><Textarea rows={3} disabled={busy} required value={model.situation}
        onChange={event => model.setSituation(event.target.value)} /></FormRow>
      <FormRow label="表达方式"><Textarea rows={3} disabled={busy} required value={model.style}
        onChange={event => model.setStyle(event.target.value)} /></FormRow>
      </>}
      {!(saveError instanceof ApiError) && <ExpressionError error={saveError} />}
      <CollectionNotice operation="表达编辑" phase={requestError ? 'error' : 'idle'} message={requestError?.message} />
    </Stack>
  </Dialog>
}

export function ExpressionDetail({ id, close, onSaved }: {
  id: number; close: () => void; onSaved: () => void
}) {
  const details = useExpressionDetail(id)
  return <ExpressionEditor key={id} details={details} close={close} onSaved={onSaved} />
}

export function LegacyImportDialog({ close }: { close: () => void }) {
  const model = useLegacyImport()
  const pending = model.preview.isPending || model.write.isPending
  const source = model.file
  const preview = model.preview.data
  const receipt = model.write.data
  return <Dialog open title="从旧版本导入表达方式" dismissible={!pending} onOpenChange={close} actions={<>
    <IconButton icon="close" label="关闭" disabled={pending} onClick={close} />
    <IconButton icon="eye" label="预览" disabled={!source || pending} loading={model.preview.isPending}
      onClick={() => { if (source) { model.write.reset(); model.preview.mutate(source) } }} />
    <DecisionButton choice="confirm" label="确认导入" variant="primary" disabled={!model.mappings.length || pending || model.targets.isError || model.targets.isPending}
      loading={model.write.isPending} onClick={() => model.write.mutate()} />
  </>}>
    <Stack>
      <FormRow label="数据库文件"><FilePicker accept=".db,.sqlite,.sqlite3" disabled={pending}
        onChange={event => { model.setFile(event.target.files?.[0]); model.reset() }} /></FormRow>
      <ExpressionError error={model.preview.error} />
      <ExpressionError error={model.write.error} />
      <ExpressionError error={model.targets.error} />
      {receipt && <Metrics label="导入结果" items={[
        { label: '已导入', value: receipt.imported_count },
        { label: '跳过', value: receipt.skipped_count },
        { label: '失败', value: receipt.failed_count },
        { label: '忽略来源', value: receipt.ignored_group_count },
      ]} />}
      {preview && <>
        <Metrics items={[
          { label: '总计', value: preview.total_count },
          { label: '已匹配', value: preview.matched_count },
          { label: '未匹配', value: preview.unmatched_count },
        ]} />
        {preview.groups.map(group => {
          const targets = new Map(group.matched_sessions.map(match => [match.session_id, match.chat_name]))
          model.targets.data?.forEach(chat => targets.set(chat.chat_id, chatLabel(chat)))
          return <FormRow key={group.old_chat_id} label={group.matched_chat_name || group.old_chat_id}
            description={<Inline gap="xs"><Text>{group.expression_count} 条</Text>
              {group.target_id && <Badge>{group.target_id}</Badge>}</Inline>}>
            <Select value={model.mapping[group.old_chat_id] ?? ''} disabled={pending} onChange={event => {
              model.setMapping({ ...model.mapping, [group.old_chat_id]: event.target.value })
            }}
        options={[{ value: '', label: '跳过此来源' },
                ...(group.matched_sessions.length > 1 ? [{ value: legacyMatchedOption, label: '全部匹配聊天' }] : []),
                ...[...targets].map(([id, label]) => ({ value: id, label }))]} />
          </FormRow>
        })}
      </>}
    </Stack>
  </Dialog>
}

export function ExpressionPackageDialog({ close }: { close: () => void }) {
  const model = usePackageImport()
  const busy = model.preview.isPending || model.write.isPending || model.download.isPending
  const preview = model.preview.data
  const receipt = model.write.data
  return <Dialog open title="表达包导入导出" dismissible={!busy} onOpenChange={close}
    headerAction={<IconButton icon="download" label="导出表达包" disabled={busy} loading={model.download.isPending}
      onClick={() => model.download.mutate()} />} actions={<>
    <IconButton icon="close" label="关闭" disabled={busy} onClick={close} />
    <IconButton icon="eye" label="预览表达包" disabled={busy || !model.file} loading={model.preview.isPending} onClick={() => {
      if (model.file) { model.write.reset(); model.preview.mutate(model.file) }
    }} />
    <DecisionButton choice="confirm" label="确认导入" variant="primary" disabled={busy || !preview} loading={model.write.isPending}
      onClick={() => { if (preview) model.write.mutate(preview) }} />
  </>}>
    <Stack>
      <FormRow label="表达包文件"><FilePicker accept=".json,application/json" disabled={busy}
        onChange={event => model.choose(event.target.files?.[0])} /></FormRow>
      {preview && <Metrics label="导入预览" items={[
        { label: '可导入', value: preview.report.can_save },
        { label: '可参与召回', value: preview.report.can_recall },
      ]} />}
      {receipt && <Metrics label="导入结果" items={[
        { label: '已导入', value: receipt.added },
        { label: '跳过', value: receipt.skipped },
        { label: '可参与召回', value: receipt.can_recall ?? '暂无法统计' },
      ]} />}
      <ExpressionError error={model.preview.error || model.write.error || model.download.error} />
    </Stack>
  </Dialog>
}

export function SelectedImportDialog({ chatId, close }: { chatId?: string; close: () => void }) {
  const model = useSelectedImport(chatId)
  const receipt = model.write.data
  return <Dialog open title="导入表达列表 JSON" onOpenChange={close} dismissible={!model.write.isPending} actions={<>
    <IconButton icon="close" label="关闭" disabled={model.write.isPending} onClick={close} />
    <IconButton icon="upload" label="导入所选文件" variant="primary" loading={model.write.isPending} disabled={!model.file || model.write.isSuccess}
      onClick={() => { if (model.file) model.write.mutate(model.file) }} />
  </>}>
    <Stack>
      <FormRow label="表达列表文件" description={chatId ? '标注当前聊天为来源，可跨会话使用。' : '不标注来源，可跨会话使用。'}>
        <FilePicker accept=".json,application/json" disabled={model.write.isPending} onChange={event => {
          model.write.reset(); model.setFile(event.target.files?.[0])
        }} />
      </FormRow>
      <ExpressionError error={model.write.error} />
      {receipt && <Metrics label="导入结果" items={[
        { label: '已导入', value: receipt.imported_count },
        { label: '跳过', value: receipt.skipped_count },
        { label: '失败', value: receipt.failed_count },
      ]} />}
    </Stack>
  </Dialog>
}
