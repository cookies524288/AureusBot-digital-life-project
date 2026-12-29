import { CollectionFeedback } from '../../../ui/Collection'
import { accessRevoked } from '../api'
import { MediaImage } from '../../../ui/Media'
import { EditForm } from '../../../ui/Editing'
import { AssetPreview } from '../../../ui/AssetGrid'
import { LoadingDots, Badge, CardHeading, ConfirmDialog, Dialog, EmptyState, FilePicker, FormRow, DecisionButton, IconButton,
  Inline, Input, ListRow, Metrics, NoticeSurface, Pager, ReceiptAction, RecordList, Select, Stack, Switch, Text,
  Textarea } from '../../../ui'
import { type Emoji } from './emoji-api'
import { imageAccept, useImageObjectUrl } from './emoji-data'
import { useCacheMaintenance, useEmojiUpload, useExportEmojiPackage, useImportEmojiPackage, useIntegrityPreview, useReplacement } from './emoji-tools-data'

type CloseProps = { close: () => void }

function UploadPreview({ file }: { file: File }) {
  const url = useImageObjectUrl(file)
  return url && <AssetPreview small><MediaImage src={url} alt={file.name} loading="lazy" /></AssetPreview>
}

export function EmojiUpload({ close }: CloseProps) {
  const model = useEmojiUpload()
  return <Dialog open title="上传表情包" onOpenChange={close} dismissible={!model.upload.isPending} actions={<>
    <IconButton icon="close" label="关闭" disabled={model.upload.isPending} onClick={close} />
    <IconButton icon="upload" label="上传" type="submit" form="learning-emoji-upload" variant="primary" disabled={!model.ready || !!model.upload.data} loading={model.upload.isPending} />
  </>}>
    <EditForm id="learning-emoji-upload" onSubmit={event => { event.preventDefault(); model.upload.mutate() }}>
      <Stack>
        <FormRow label="表情图片" description="每次最多 20 张，每张不超过 6 MiB。" error={model.problem}>
          <FilePicker accept={imageAccept} multiple disabled={model.upload.isPending}
            onChange={event => model.choose(Array.from(event.currentTarget.files ?? []))} />
        </FormRow>
        {model.rows.length > 1 && <FormRow label="标签方式">
          <Select value={model.mode} disabled={model.upload.isPending || !!model.upload.data}
            onChange={event => model.setMode(event.currentTarget.value as typeof model.mode)}
        options={[{ value: 'individual', label: '逐张填写标签' }, { value: 'shared', label: '使用相同标签批量上传' }]} />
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
        {model.upload.data && <Stack gap="sm"><Text role="status">上传完成 {model.upload.data.uploaded} / {model.upload.data.count} 项</Text>
          <RecordList label="上传明细">{model.upload.data.details.map((result, index) => <ListRow key={`${index}:${result.name}`}><Text>{result.name}</Text><Text>{result.message}</Text></ListRow>)}</RecordList>
        </Stack>}
      </Stack>
    </EditForm>
  </Dialog>
}

export function EmojiReplacement({ emoji, close }: CloseProps & { emoji: Emoji }) {
  const model = useReplacement(emoji)
  const options = accessRevoked(model.options.error) ? undefined : model.options.data
  const pageSize = options?.page_size ?? 1
  return <Dialog open title="替换表情登记" onOpenChange={close} dismissible={!model.confirm.isPending} actions={<>
    <IconButton icon="close" label="关闭" onClick={close} disabled={model.confirm.isPending} />
    {!model.receipt && model.choice && <DecisionButton choice="confirm" label="确认替换" variant="primary" loading={model.confirm.isPending}
      onClick={() => model.choice && model.confirm.mutate(model.choice)} />}
  </>}>
    <Stack>
      <Text>新登记：{emoji.description}</Text>
      {model.receipt ? <NoticeSurface tone="ok">已替换登记。</NoticeSurface> : <>
        {model.options.isPending && <LoadingDots label="正在读取可替换登记…" />}
        {[model.options.error, model.suggest.error, model.confirm.error].filter(Boolean).map((error, index) =>
          <NoticeSurface key={index} tone="danger">{error?.message}</NoticeSurface>)}
        <Inline gap="sm">
          <IconButton icon="refresh" label="重新预览" onClick={model.refresh} disabled={model.confirm.isPending} />
          {options?.suggestion_enabled && <IconButton icon="sparkle" label="获取替换建议" onClick={() => model.suggest.mutate()} loading={model.suggest.isPending}
            disabled={model.confirm.isPending} />}
        </Inline>
        {model.suggest.data?.item === null && <Text role="status">本次没有合适的替换建议。</Text>}
        {options && <>
          {!options.items.length && <EmptyState title="没有可替换的旧登记" />}
          {options.items.map(item => <Inline key={item.outgoing} gap="sm">
            <IconButton icon="check" label="选择" disabled={model.confirm.isPending || model.options.isPlaceholderData} aria-pressed={model.choice?.outgoing === item.outgoing} onClick={() => model.select(item)} />
            <Text>{item.outgoing_description}</Text>
          </Inline>)}
          <Pager page={Math.floor(model.offset / pageSize) + 1} hasPrev={model.offset > 0} hasNext={options.has_next}
            disabled={model.confirm.isPending || model.options.isPlaceholderData} onPageChange={page => model.setOffset((page - 1) * pageSize)} />
        </>}
        {model.choice && <NoticeSurface>将撤销旧登记「{model.choice.outgoing_description}」。</NoticeSurface>}
      </>}
    </Stack>
  </Dialog>
}

export function EmojiCache({ close }: CloseProps) {
  const model = useCacheMaintenance()
  const stats = accessRevoked(model.stats.error) ? undefined : model.stats.data
  const receipt = model.action.data
  const pending = model.action.isPending ? model.action.variables : undefined
  return <>
    <Dialog open title="缩略图缓存维护" onOpenChange={close} dismissible={!model.action.isPending} actions={<>
      <CollectionFeedback read={{
        operation: '缓存统计', phase: model.stats.error ? 'error' : 'idle', message: model.stats.error?.message,
      }} change={{
        operation: '缓存维护', phase: model.action.error ? 'error' : receipt ? 'success' : pending ? 'pending' : 'idle',
        message: model.action.error?.message ?? receipt?.message,
      }} />
      <IconButton icon="close" label="关闭" onClick={close} disabled={model.action.isPending} />
    </>}>
      <Stack>
        <FormRow label="最多预热数量" description={model.validLimit
          ? <Text>允许 1 到 1000 之间的整数。</Text>
          : <Text role="alert">请输入 1 到 1000 之间的整数。</Text>}>
          <Input type="number" min="1" max="1000" aria-invalid={!model.validLimit} value={model.limit}
            onChange={event => model.setLimit(event.currentTarget.value)} />
        </FormRow>
        <Inline gap="xs" justify="end">
          <ReceiptAction compact icon="refresh" operation="刷新统计" label="刷新统计" onClick={() => void model.stats.refetch()}
            phase={model.stats.isFetching ? 'pending' : 'idle'} />
          <ReceiptAction icon="zap" operation="预热缓存" label="预热缓存" phase={pending === 'preheat' ? 'pending' : 'idle'}
            disabled={!model.validLimit || pending === 'cleanup' || pending === 'clear'} onClick={() => model.action.mutate('preheat')} />
          <ReceiptAction icon="broom" operation="清理孤立缓存" label="清理孤立缓存" phase={pending === 'cleanup' ? 'pending' : 'idle'}
            disabled={pending === 'preheat' || pending === 'clear'} onClick={() => model.action.mutate('cleanup')} />
          <IconButton icon="trash" label="清空缓存" variant="danger" onClick={() => model.setConfirmClear(true)} disabled={model.action.isPending} />
        </Inline>
        <Metrics items={[
          { label: '已缓存', value: model.stats.isPending ? <LoadingDots inline label="正在读取缓存统计…" />
            : stats ? `${stats.total_count} / ${stats.emoji_count} 张` : '—' },
          { label: '大小', value: stats ? `${stats.total_size_mb.toFixed(2)} MiB` : '—' },
          { label: '覆盖', value: stats ? `${stats.coverage_percent}%` : '—' },
        ]} />
        <Metrics items={receipt && 'cleaned_count' in receipt ? [
          { label: '清理', value: `${receipt.cleaned_count} 张` },
          { label: '保留', value: `${receipt.kept_count} 张` },
        ] : [
          { label: '生成', value: receipt ? `${receipt.generated_count} 张` : '—' },
          { label: '跳过', value: receipt ? `${receipt.skipped_count} 张` : '—' },
          { label: '失败', value: receipt ? `${receipt.failed_count} 张` : '—' },
        ]} />
      </Stack>
    </Dialog>
    {model.confirmClear && <ConfirmDialog open danger title="清空缩略图缓存" message="确定清空所有缩略图缓存？表情包原件会保留。"
      pending={model.action.isPending} onCancel={() => model.setConfirmClear(false)} onConfirm={() => model.action.mutate('clear')} />}
  </>
}

export function EmojiIntegrity({ close }: CloseProps) {
  const scan = useIntegrityPreview()
  return <Dialog open title="表情资料完整性预览" onOpenChange={close} actions={<>
    <IconButton icon="close" label="关闭" onClick={close} /><IconButton icon="search" label="检查完整性" onClick={() => scan.mutate()} variant="primary" loading={scan.isPending} />
  </>}>
    <Stack>
      <Text>检查登记记录引用的图片，列出无法读取的条目。</Text>
      {scan.error && <NoticeSurface tone="danger">{scan.error.message}</NoticeSurface>}
      {scan.data && <><NoticeSurface>已检查 {scan.data.checked} 项，{scan.data.unavailable} 项图片不可用。</NoticeSurface>
        {!!scan.data.examples.length && <RecordList label="不可用图片">{scan.data.examples.map(entry => <ListRow key={entry}>{entry}</ListRow>)}</RecordList>}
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
    <IconButton icon="close" label="关闭" onClick={close} disabled={model.pending} />
    {!install && <IconButton icon="eye" label="预检" disabled={!model.file || model.install.isPending} loading={model.preview.isPending}
      onClick={() => model.file && model.preview.mutate(model.file)} />}
    {preview && !install && <DecisionButton choice="confirm" label="确认导入" variant="primary" disabled={model.preview.isPending} loading={model.install.isPending}
      onClick={() => model.file && model.install.mutate({ target: model.file, digest: preview.digest })} />}
  </>}>
    <Stack>
      <FormRow label="表情素材集"><FilePicker accept="application/json,.json" disabled={model.pending}
        onChange={event => model.setFile(event.currentTarget.files?.[0])} /></FormRow>
      <FormRow label="导入后尝试登记"><Switch checked={model.register} disabled={model.pending}
        onChange={event => model.setRegister(event.currentTarget.checked)} /></FormRow>
      {error && <NoticeSurface tone="danger">{error.message}</NoticeSurface>}
      {report && <>
        <CardHeading title={install ? '导入完成' : '预检完成'} />
        <Metrics items={[
          { label: '新增', value: report.added },
          { label: '已存在', value: report.skipped },
          { label: '登记', value: report.registered },
          { label: '容量不足', value: report.capacity_blocked },
          { label: '缺少描述', value: report.missing_description },
        ]} />
        <RecordList label="素材清单" layout="entries">
          {report.members.map(member => <ListRow key={member.digest} layout="entry">
            <Text>{member.description || member.digest}</Text>
            <Inline><Badge>{member.source_license}</Badge><Text>{member.bytes} 字节</Text></Inline>
          </ListRow>)}
        </RecordList>
      </>}
    </Stack>
  </Dialog>
}

export function EmojiPackageExport({ close, keys }: CloseProps & { keys: string[] }) {
  const model = useExportEmojiPackage(keys)
  return <Dialog open title="导出表情素材集" onOpenChange={close} dismissible={!model.download.isPending} actions={<>
    <IconButton icon="close" label="关闭" onClick={close} disabled={model.download.isPending} />
    <IconButton icon="download" label="下载素材集" type="submit" form="learning-emoji-export" variant="primary" loading={model.download.isPending} disabled={!model.ready} />
  </>}>
    <EditForm id="learning-emoji-export" onSubmit={event => { event.preventDefault(); model.download.mutate() }}>
      <Stack>
        <Text>已选择 {keys.length} 份素材。</Text>
        <FormRow label="来源与许可"><Textarea required maxLength={model.licenseLimit} rows={2} value={model.license}
          onChange={event => model.setLicense(event.currentTarget.value)} /></FormRow>
        {(model.error || model.download.error) && <NoticeSurface tone="danger">{model.error ?? model.download.error?.message}</NoticeSurface>}
      </Stack>
    </EditForm>
  </Dialog>
}
