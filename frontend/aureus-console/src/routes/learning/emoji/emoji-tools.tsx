import { Button, ConfirmDialog, Dialog, EmptyState, FilePicker, FormRow, IconButton, Input, Inline, NoticeSurface, Pager, Select, Stack, Switch, Textarea } from '../../../ui'
import { type Emoji } from './emoji-api'
import { imageAccept, useImageObjectUrl } from './emoji-data'
import { useCacheMaintenance, useEmojiUpload, useExportEmojiPackage, useImportEmojiPackage, useIntegrityPreview, useReplacement } from './emoji-tools-data'

type CloseProps = { close: () => void }

function UploadPreview({ file }: { file: File }) {
  const url = useImageObjectUrl(file)
  return url && <figure className="learning-emoji-upload-preview"><img src={url} alt={file.name} loading="lazy" /></figure>
}

export function EmojiUpload({ close }: CloseProps) {
  const model = useEmojiUpload()
  return <Dialog open title="上传表情包" onOpenChange={close} dismissible={!model.upload.isPending} actions={<>
    <Button disabled={model.upload.isPending} onClick={close}>关闭</Button>
    <Button type="submit" form="learning-emoji-upload" variant="primary" disabled={!model.ready || !!model.upload.data} loading={model.upload.isPending}>上传</Button>
  </>}>
    <form id="learning-emoji-upload" onSubmit={event => { event.preventDefault(); model.upload.mutate() }}>
      <Stack>
        <FormRow label="表情图片" description="每次最多 20 张，每张不超过 6 MiB。" error={model.problem}>
          <FilePicker accept={imageAccept} multiple disabled={model.upload.isPending}
            onChange={event => model.choose(Array.from(event.currentTarget.files ?? []))} />
        </FormRow>
        {model.rows.length > 1 && <FormRow label="标签方式">
          <Select value={model.mode} disabled={model.upload.isPending || !!model.upload.data}
            onChange={event => model.setMode(event.currentTarget.value as typeof model.mode)}>
            <option value="individual">逐张填写标签</option><option value="shared">使用相同标签批量上传</option>
          </Select>
        </FormRow>}
        {!!model.rows.length && !model.problem && (model.mode === 'shared' ? <>
          <FormRow label="共同情绪标签" description="多个标签用逗号分隔。"><Input value={model.sharedTags} disabled={model.upload.isPending || !!model.upload.data}
            onChange={event => model.setSharedTags(event.currentTarget.value)} /></FormRow>
          <FormRow label="上传后尝试登记"><Switch checked={model.register} disabled={model.upload.isPending || !!model.upload.data}
            onChange={event => model.setRegister(event.currentTarget.checked)} /></FormRow>
        </> : model.rows.map((row, index) => <Inline key={`${index}:${row.file.name}`} gap="sm">
          <UploadPreview file={row.file} />
          <FormRow label={row.file.name} description="多个标签用逗号分隔。">
            <Input required value={row.tags} disabled={model.upload.isPending || !!model.upload.data}
              onChange={event => model.setTags(index, event.currentTarget.value)} />
          </FormRow>
        </Inline>))}
        {model.upload.error && <NoticeSurface tone="danger">{model.upload.error.message}</NoticeSurface>}
        {model.upload.data && <Stack gap="sm"><p role="status">上传完成 {model.upload.data.uploaded} / {model.upload.data.count} 项</p>
          <ul>{model.upload.data.details.map((result, index) => <li key={`${index}:${result.name}`}>{result.name} · {result.message}</li>)}</ul>
        </Stack>}
      </Stack>
    </form>
  </Dialog>
}

export function EmojiReplacement({ emoji, close }: CloseProps & { emoji: Emoji }) {
  const model = useReplacement(emoji)
  const options = model.options.data
  const pageSize = options?.page_size ?? 1
  return <Dialog open title="替换表情登记" onOpenChange={close} dismissible={!model.confirm.isPending} actions={<>
    <Button onClick={close} disabled={model.confirm.isPending}>关闭</Button>
    {!model.receipt && model.choice && <Button variant="primary" loading={model.confirm.isPending}
      onClick={() => model.choice && model.confirm.mutate(model.choice)}>确认替换</Button>}
  </>}>
    <Stack>
      <p>新登记：{emoji.description}</p>
      {model.receipt ? <NoticeSurface tone="ok">已替换登记。</NoticeSurface> : <>
        {model.options.isPending && <p role="status">正在读取可替换登记…</p>}
        {[model.options.error, model.suggest.error, model.confirm.error].filter(Boolean).map((error, index) =>
          <NoticeSurface key={index} tone="danger">{error?.message}</NoticeSurface>)}
        <Inline gap="sm">
          <Button onClick={model.refresh} disabled={model.confirm.isPending}>重新预览</Button>
          {options?.suggestion_enabled && <Button onClick={() => model.suggest.mutate()} loading={model.suggest.isPending}
            disabled={model.confirm.isPending}>获取替换建议</Button>}
        </Inline>
        {model.suggest.data?.item === null && <p role="status">本次没有合适的替换建议。</p>}
        {options && <>
          {!options.items.length && <EmptyState title="没有可替换的旧登记" />}
          {options.items.map(item => <Inline key={item.outgoing} gap="sm">
            <Button disabled={model.confirm.isPending} aria-pressed={model.choice?.outgoing === item.outgoing} onClick={() => model.select(item)}>选择</Button>
            <span>{item.outgoing_description}</span>
          </Inline>)}
          <Pager page={Math.floor(model.offset / pageSize) + 1} hasPrev={model.offset > 0} hasNext={options.has_next}
            disabled={model.confirm.isPending} onPageChange={page => model.setOffset((page - 1) * pageSize)} />
        </>}
        {model.choice && <NoticeSurface>将撤销旧登记「{model.choice.outgoing_description}」。</NoticeSurface>}
      </>}
    </Stack>
  </Dialog>
}

export function EmojiCache({ close }: CloseProps) {
  const model = useCacheMaintenance()
  const stats = model.stats.data
  const receipt = model.action.data
  return <>
    <Dialog open title="缩略图缓存维护" onOpenChange={close} dismissible={!model.action.isPending} actions={
      <Button onClick={close} disabled={model.action.isPending}>关闭</Button>
    }>
      <Stack>
        {stats && <p>已缓存 {stats.total_count} / {stats.emoji_count} 张 · {stats.total_size_mb.toFixed(2)} MiB · 覆盖 {stats.coverage_percent}%</p>}
        {model.stats.isPending && <p role="status">正在读取缓存统计…</p>}
        {model.stats.error && <NoticeSurface tone="danger">{model.stats.error.message}</NoticeSurface>}
        <FormRow label="最多预热数量" error={model.validLimit ? undefined : '请输入 1 到 1000 之间的整数。'}>
          <Input type="number" min="1" max="1000" value={model.limit} onChange={event => model.setLimit(event.currentTarget.value)} />
        </FormRow>
        <Inline gap="sm">
          <IconButton icon="refresh" label="刷新统计" onClick={() => void model.stats.refetch()} loading={model.stats.isFetching} />
          <Button onClick={() => model.action.mutate('preheat')} disabled={!model.validLimit || model.action.isPending}>预热缓存</Button>
          <Button onClick={() => model.action.mutate('cleanup')} disabled={model.action.isPending}>清理孤立缓存</Button>
          <Button variant="danger" onClick={() => model.setConfirmClear(true)} disabled={model.action.isPending}>清空缓存</Button>
        </Inline>
        {model.action.error && <NoticeSurface tone="danger">{model.action.error.message}</NoticeSurface>}
        {receipt && <NoticeSurface>{receipt.message} {'cleaned_count' in receipt
          ? `清理 ${receipt.cleaned_count} 张，保留 ${receipt.kept_count} 张。`
          : `生成 ${receipt.generated_count} 张，跳过 ${receipt.skipped_count} 张，失败 ${receipt.failed_count} 张。`}</NoticeSurface>}
      </Stack>
    </Dialog>
    {model.confirmClear && <ConfirmDialog open danger title="清空缩略图缓存" message="确定清空所有缩略图缓存？表情包原件会保留。"
      pending={model.action.isPending} onCancel={() => model.setConfirmClear(false)} onConfirm={() => model.action.mutate('clear')} />}
  </>
}

export function EmojiIntegrity({ close }: CloseProps) {
  const scan = useIntegrityPreview()
  return <Dialog open title="表情资料完整性预览" onOpenChange={close} actions={<>
    <Button onClick={close}>关闭</Button><Button onClick={() => scan.mutate()} variant="primary" loading={scan.isPending}>检查完整性</Button>
  </>}>
    <Stack>
      <p>检查登记记录引用的图片，列出无法读取的条目。</p>
      {scan.error && <NoticeSurface tone="danger">{scan.error.message}</NoticeSurface>}
      {scan.data && <><NoticeSurface>已检查 {scan.data.checked} 项，{scan.data.unavailable} 项图片不可用。</NoticeSurface>
        {!!scan.data.examples.length && <ul>{scan.data.examples.map(entry => <li key={entry}>{entry}</li>)}</ul>}
      </>}
    </Stack>
  </Dialog>
}

export function EmojiPackageImport({ close }: CloseProps) {
  const model = useImportEmojiPackage()
  const preview = model.preview.data
  const install = model.install.data
  const report = install ?? preview
  const error = model.install.error ?? model.preview.error
  return <Dialog open title="导入表情素材集" onOpenChange={close} dismissible={!model.pending} actions={<>
    <Button onClick={close} disabled={model.pending}>关闭</Button>
    {!install && <Button disabled={!model.file || model.install.isPending} loading={model.preview.isPending}
      onClick={() => model.file && model.preview.mutate(model.file)}>预检</Button>}
    {preview && !install && <Button variant="primary" disabled={model.preview.isPending} loading={model.install.isPending}
      onClick={() => model.file && model.install.mutate({ target: model.file, digest: preview.digest })}>确认导入</Button>}
  </>}>
    <Stack>
      <FormRow label="表情素材集"><FilePicker accept="application/json,.json" disabled={model.pending}
        onChange={event => model.setFile(event.currentTarget.files?.[0])} /></FormRow>
      <FormRow label="导入后尝试登记"><Switch checked={model.register} disabled={model.pending}
        onChange={event => model.setRegister(event.currentTarget.checked)} /></FormRow>
      {error && <NoticeSurface tone="danger">{error.message}</NoticeSurface>}
      {report && <><NoticeSurface>{install ? '导入完成' : '预检完成'}。新增 {report.added}、已存在 {report.skipped}、登记 {report.registered}。
        容量不足 {report.capacity_blocked}、缺描述 {report.missing_description}。</NoticeSurface>
        <ul>{report.members.map(member => <li key={member.digest}>{member.description || member.digest} · {member.source_license} · {member.bytes} 字节</li>)}</ul>
      </>}
    </Stack>
  </Dialog>
}

export function EmojiPackageExport({ close, keys }: CloseProps & { keys: string[] }) {
  const model = useExportEmojiPackage(keys)
  return <Dialog open title="导出表情素材集" onOpenChange={close} dismissible={!model.download.isPending} actions={<>
    <Button onClick={close} disabled={model.download.isPending}>关闭</Button>
    <Button type="submit" form="learning-emoji-export" variant="primary" loading={model.download.isPending} disabled={!model.ready}>下载素材集</Button>
  </>}>
    <form id="learning-emoji-export" onSubmit={event => { event.preventDefault(); model.download.mutate() }}>
      <Stack>
        <p>已选择 {keys.length} 份素材。</p>
        <FormRow label="来源与许可"><Textarea required maxLength={model.licenseLimit} rows={2} value={model.license}
          onChange={event => model.setLicense(event.currentTarget.value)} /></FormRow>
        {(model.error || model.download.error) && <NoticeSurface tone="danger">{model.error ?? model.download.error?.message}</NoticeSurface>}
      </Stack>
    </form>
  </Dialog>
}
