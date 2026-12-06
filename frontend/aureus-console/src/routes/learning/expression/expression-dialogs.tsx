import { Button, Dialog, FilePicker, FormRow, Input, NoticeSurface, Select, Stack, Textarea } from '../../../ui'
import type { Expression } from './expression-api'
import { chatLabel, expressionDate, legacyMatchedOption } from './expression-data'
import { useClusterGrant, useExpressionDetail, useExpressionEditor, useLegacyImport, usePackageImport, useSelectedImport } from './expression-dialog-data'

export function ExpressionError({ error }: { error: Error | null }) {
  return error && error.name !== 'AbortError' ? <NoticeSurface tone="danger">{error.message}</NoticeSurface> : null
}

export function ExpressionEditor({ entry, chat = '', close }: { entry?: Expression; chat?: string; close: () => void }) {
  const model = useExpressionEditor(entry, chat, close)
  return <Dialog open title={entry ? '编辑表达方式' : '手动新增表达方式'} dismissible={!model.save.isPending} onOpenChange={close}
    actions={<><Button onClick={close} disabled={model.save.isPending}>取消</Button>
      <Button variant="primary" loading={model.save.isPending} disabled={!entry && model.targets.isPending}
        onClick={() => model.save.mutate()}>保存表达</Button></>}>
    <Stack>
      {entry ? <p>来源：{entry.chat_name || entry.chat_id || '全局共享'} · 创建于 {expressionDate(entry.create_date)}</p>
        : <FormRow label="来源范围"><Select value={model.scope} onChange={event => model.setScope(event.target.value)}>
          <option value="">全局共享（所有聊天）</option>
          {model.targets.data?.map(target => <option key={target.chat_id} value={target.chat_id}>{chatLabel(target)}</option>)}
        </Select></FormRow>}
      <ExpressionError error={model.targets.error} />
      <FormRow label="情境"><Textarea rows={3} required value={model.situation} onChange={event => model.setSituation(event.target.value)} /></FormRow>
      <FormRow label="表达方式"><Textarea rows={3} required value={model.style} onChange={event => model.setStyle(event.target.value)} /></FormRow>
      <ExpressionError error={model.save.error} />
    </Stack>
  </Dialog>
}

export function ExpressionDetail({ id, close }: { id: number; close: () => void }) {
  const details = useExpressionDetail(id)
  if (details.isSuccess) return <ExpressionEditor key={id} entry={details.data} close={close} />
  return <Dialog open title="读取表达详情" onOpenChange={close} actions={<Button onClick={close}>关闭</Button>}>
    {details.isPending && <NoticeSurface>正在读取表达详情…</NoticeSurface>}
    <ExpressionError error={details.error} />
  </Dialog>
}

export function LegacyImportDialog({ close }: { close: () => void }) {
  const model = useLegacyImport()
  const pending = model.preview.isPending || model.write.isPending
  const source = model.mode === 'file' ? model.file : model.path.trim()
  const preview = model.preview.data
  const receipt = model.write.data
  return <Dialog open title="从旧版本导入表达方式" dismissible={!pending} onOpenChange={close} actions={<>
    <Button disabled={pending} onClick={close}>关闭</Button>
    <Button disabled={!source || pending} loading={model.preview.isPending}
      onClick={() => { if (source) { model.write.reset(); model.preview.mutate(source) } }}>预览</Button>
    <Button variant="primary" disabled={!model.mappings.length || pending || model.targets.isError || model.targets.isPending}
      loading={model.write.isPending} onClick={() => model.write.mutate()}>确认导入</Button>
  </>}>
    <Stack>
      <FormRow label="预览方式"><Select value={model.mode} disabled={pending} onChange={event => {
        model.setMode(event.target.value === 'path' ? 'path' : 'file'); model.setFile(undefined); model.reset()
      }}><option value="file">上传旧版数据库</option><option value="path">输入旧版数据库路径</option></Select></FormRow>
      {model.mode === 'file' ? <FormRow label="数据库文件"><FilePicker accept=".db,.sqlite,.sqlite3" disabled={pending}
        onChange={event => { model.setFile(event.target.files?.[0]); model.reset() }} /></FormRow>
        : <FormRow label="旧版数据库路径" description="当前服务仅允许上传数据库文件。" ><Input disabled={pending} value={model.path}
          onChange={event => { model.setPath(event.target.value); model.reset() }} /></FormRow>}
      <ExpressionError error={model.preview.error} />
      <ExpressionError error={model.write.error} />
      <ExpressionError error={model.targets.error} />
      {receipt && <NoticeSurface tone="ok">已导入 {receipt.imported_count} 条，跳过 {receipt.skipped_count} 条，失败 {receipt.failed_count} 条，忽略 {receipt.ignored_group_count} 个来源。</NoticeSurface>}
      {preview && <>
        <p>共 {preview.total_count} 条，已匹配 {preview.matched_count} 条，未匹配 {preview.unmatched_count} 条。</p>
        {preview.groups.map(group => {
          const targets = new Map(group.matched_sessions.map(match => [match.session_id, match.chat_name]))
          model.targets.data?.forEach(chat => targets.set(chat.chat_id, chatLabel(chat)))
          return <FormRow key={group.old_chat_id} label={group.matched_chat_name || group.old_chat_id}
            description={`${group.expression_count} 条${group.target_id ? ` · ${group.target_id}` : ''}`}>
            <Select value={model.mapping[group.old_chat_id] ?? ''} disabled={pending} onChange={event => {
              model.setMapping({ ...model.mapping, [group.old_chat_id]: event.target.value })
            }}>
              <option value="">跳过此来源</option>
              {group.matched_sessions.length > 1 && <option value={legacyMatchedOption}>全部匹配聊天</option>}
              {[...targets].map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </Select>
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
  return <Dialog open title="表达包导入导出" dismissible={!busy} onOpenChange={close} actions={<>
    <Button disabled={busy} onClick={close}>关闭</Button>
    <Button disabled={busy || !model.file} loading={model.preview.isPending} onClick={() => {
      if (model.file) { model.write.reset(); model.preview.mutate(model.file) }
    }}>预览表达包</Button>
    <Button variant="primary" disabled={busy || !preview} loading={model.write.isPending}
      onClick={() => { if (preview) model.write.mutate(preview) }}>确认导入</Button>
  </>}>
    <Stack>
      <Button disabled={busy} loading={model.download.isPending} onClick={() => model.download.mutate()}>导出表达包</Button>
      <FormRow label="表达包文件"><FilePicker accept=".json,application/json" disabled={busy}
        onChange={event => model.choose(event.target.files?.[0])} /></FormRow>
      {preview && <NoticeSurface>可导入 {preview.report.can_save} 条，可参与召回 {preview.report.can_recall} 条。</NoticeSurface>}
      {receipt && <NoticeSurface tone="ok">已导入 {receipt.added} 条，跳过 {receipt.skipped} 条。
        {receipt.can_recall === null ? '复用资格暂时无法统计。' : `可参与召回 ${receipt.can_recall} 条。`}</NoticeSurface>}
      <ExpressionError error={model.preview.error || model.write.error || model.download.error} />
    </Stack>
  </Dialog>
}

export function SelectedImportDialog({ chatId, close }: { chatId?: string; close: () => void }) {
  const model = useSelectedImport(chatId)
  const receipt = model.write.data
  return <Dialog open title="导入表达列表 JSON" onOpenChange={close} dismissible={!model.write.isPending} actions={<>
    <Button disabled={model.write.isPending} onClick={close}>关闭</Button>
    <Button variant="primary" loading={model.write.isPending} disabled={!model.file || model.write.isSuccess}
      onClick={() => { if (model.file) model.write.mutate(model.file) }}>导入所选文件</Button>
  </>}>
    <Stack>
      <FormRow label="表达列表文件" description={chatId ? '导入到当前所选聊天。' : '导入到全局共享范围。'}>
        <FilePicker accept=".json,application/json" disabled={model.write.isPending} onChange={event => {
          model.write.reset(); model.setFile(event.target.files?.[0])
        }} />
      </FormRow>
      <ExpressionError error={model.write.error} />
      {receipt && <NoticeSurface tone="ok">已导入 {receipt.imported_count} 条，跳过 {receipt.skipped_count} 条，失败 {receipt.failed_count} 条。</NoticeSurface>}
    </Stack>
  </Dialog>
}

export function ClusterGrantDialog({ entry, close }: { entry: Expression; close: () => void }) {
  const model = useClusterGrant(entry)
  const grant = model.grant.data
  return <Dialog open title="表达簇展示授权" dismissible={!model.save.isPending} onOpenChange={close} actions={<>
    <Button disabled={model.save.isPending} onClick={close}>关闭</Button>
    {grant?.granted && <Button loading={model.save.isPending} disabled={!model.password || model.grant.isFetching}
      onClick={() => model.save.mutate(null)}>撤回展示授权</Button>}
    {grant?.version && !grant.granted && <Button variant="primary" loading={model.save.isPending} disabled={!model.password || model.grant.isFetching}
      onClick={() => { if (grant.version) model.save.mutate(grant.version) }}>确认展示授权</Button>}
  </>}>
    <Stack>
      <p>{entry.situation} · {entry.style}</p>
      {model.grant.isPending && <NoticeSurface>正在读取展示授权…</NoticeSurface>}
      {grant?.enabled === false && <NoticeSurface>当前未接入表达簇展示授权。</NoticeSurface>}
      {grant?.enabled && <NoticeSurface>{grant.granted ? '已允许在表达簇中展示。'
        : grant.version ? '当前未授权展示。' : '当前表达无法授权展示。'}</NoticeSurface>}
      {(grant?.version || grant?.granted) && <FormRow label="控制台密码"><Input type="password" autoComplete="current-password"
        disabled={model.save.isPending} value={model.password} onChange={event => model.setPassword(event.target.value)} /></FormRow>}
      <ExpressionError error={model.grant.error || model.save.error} />
    </Stack>
  </Dialog>
}
