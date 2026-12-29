import { accessRevoked } from '../api'
import { MediaImage } from '../../../ui/Media'
import { EditForm } from '../../../ui/Editing'
import { CollectionFields, CollectionNotice } from '../../../ui/Collection'
import { AssetCard, AssetPreview, AssetGrid } from '../../../ui/AssetGrid'
import { useState, type ReactNode } from 'react'
import { LoadingDots, Badge, Dialog, Disclosure, EmptyState, Facts, Field, FormRow, DecisionButton, IconButton, Inline, Metrics,
  NoticeSurface, Select, Stack, Text, Textarea, type StatusTone } from '../../../ui'
import { reviews, sorts, type Emoji, type Counts, type Review } from './emoji-api'
import { actionLabels, gridSizes, pageSizes, selectionLimit, useEmojiDetail, useEmojiEditor, useEmojiImage, useEmojiReview,
  type CatalogAction, type EmojiCatalog, type EmojiView, type GridSize } from './emoji-data'

const reviewTones = { unreviewed: 'neutral', approved: 'ok', rejected: 'danger' } as const satisfies Record<Review, StatusTone>

/** Detail review can change a verdict without registering the sticker. */
export function approvalDisabled(emoji: Emoji, pending: boolean) {
  const ready = !!emoji.emoji_hash
  return {
    reject: !ready || pending || emoji.review === 'rejected',
    approve: !ready || pending || emoji.review === 'approved',
  }
}

function registrationBlocker(emoji: Emoji, stats?: Counts, mediaError?: Error | null) {
  if (emoji.is_banned) return '已封禁'
  if (emoji.review === 'rejected') return emoji.is_registered ? '已拒绝，仍占名额' : '已拒绝'
  if (!emoji.emoji_hash) return '缺少原件'
  if (mediaError) return '原件未能确认'
  if (emoji.is_registered) return null
  if (!emoji.description.trim() || emoji.registration_block_reason === 'missing_description') return '缺少描述，待登记'
  if (stats && stats.adopted >= stats.registration_limit) return '登记已满'
  return null
}

export function availability(emoji: Emoji, stats?: Counts, mediaError?: Error | null) {
  const blocker = registrationBlocker(emoji, stats, mediaError)
  if (blocker || emoji.is_registered) return blocker
  if (emoji.waiting_registration && stats?.review_auto_register === false) return '自动登记已关'
  return '待登记'
}

const cardLabels: Record<string, string> = {
  '缺少描述，待登记': '待识别',
  '已拒绝，仍占名额': '已拒绝',
  '自动登记已关': '待登记',
  '原件未能确认': '待核实',
}

function EmojiStatus({ emoji, stats, mediaError, compact }: {
  emoji: Emoji; stats?: Counts; mediaError?: Error | null; compact?: boolean
}) {
  const reason = availability(emoji, stats, mediaError)
  const status = reason ? `不可用（${reason}）` : '可用'
  if (compact) return <Badge tone={reason ? 'warn' : 'ok'} title={`${reviews[emoji.review]}，当前${status}`}>
    {reason ? cardLabels[reason] ?? reason : status}
  </Badge>
  return <>
    <Badge tone={reason ? 'warn' : 'ok'}>{status}</Badge>
    <Badge tone={reviewTones[emoji.review]}>{reviews[emoji.review]}</Badge>
  </>
}

export function EmojiFilters({ catalog }: { catalog: EmojiCatalog }) {
  const { filters, setFilter } = catalog
  const stats = catalog.stats.data?.data
  const formats = Object.entries(stats?.formats ?? {})
  return <CollectionFields>
    <Field label="审批"><Select value={filters.review} onChange={event => setFilter('review', event.currentTarget.value as typeof filters.review)}
        options={[{ value: 'all', label: '全部' }, ...Object.entries(reviews).map(([value, label]) => ({ value, label }))]} /></Field>
    <Field label="格式"><Select value={filters.format} onChange={event => setFilter('format', event.currentTarget.value)}
        options={[{ value: 'all', label: '全部' },
          ...(filters.format !== 'all' && !formats.some(([format]) => format === filters.format)
            ? [{ value: filters.format, label: filters.format.toUpperCase() }] : []),
          ...formats.map(([value, count]) => ({ value, label: `${value.toUpperCase()} (${count})` }))]} /></Field>
    <Field label="排序"><Select value={filters.sort} onChange={event => setFilter('sort', event.currentTarget.value as typeof filters.sort)}
        options={Object.entries(sorts).map(([value, label]) => ({ value, label }))} /></Field>
    <Field label="顺序"><Select value={filters.order} onChange={event => setFilter('order', event.currentTarget.value as typeof filters.order)}
        options={[{ value: 'desc', label: '倒序' }, { value: 'asc', label: '正序' }]} /></Field>
    <Field label="每页显示"><Select value={catalog.pageLimit} onChange={event => setFilter('size', Number(event.currentTarget.value))}
        options={[{ value: '0', label: '自动（适应窗口）' }, ...pageSizes.map(size => ({ value: String(size), label: `最多 ${size} 项` }))]} /></Field>
    <Field label="表情包浏览方式"><Select value={catalog.view} onChange={event => catalog.setView(event.currentTarget.value as EmojiView)}
        options={[{ value: 'auto', label: '自动布局' }, { value: 'list', label: '列表视图' }, { value: 'grid', label: '网格视图' }]} /></Field>
    {catalog.view !== 'list' && <Field label="表情包网格大小"><Select value={catalog.gridSize}
      onChange={event => catalog.setGridSize(event.currentTarget.value as GridSize)}
        options={Object.entries(gridSizes).map(([value, label]) => ({ value, label: label + '卡片' }))} /></Field>}
  </CollectionFields>
}

export function EmojiCoverage({ catalog }: { catalog: EmojiCatalog }) {
  const labels = { emoji_emotion: '情绪向量', emoji_content: '内容向量', emoji_image: '图片向量' }
  const coverage = catalog.coverage.isFetching || catalog.coverage.error ? undefined : catalog.coverage.data?.data
  const vectors = coverage?.vector_coverage
  return <Disclosure summary="向量覆盖与候选统计">
    <Stack gap="sm">
      <Inline gap="sm">
        {catalog.coverageRequested ? <IconButton icon="refresh" label="刷新向量覆盖" onClick={catalog.loadCoverage} loading={catalog.coverage.isFetching} />
          : <IconButton icon="graph" label="查看向量覆盖" onClick={catalog.loadCoverage} />}
        {!vectors && catalog.stats.data && <Text>可发送表情 {catalog.stats.data.data.candidate_count}</Text>}
      </Inline>
      {catalog.coverage.isFetching && <LoadingDots label="正在读取向量覆盖…" />}
      {catalog.coverage.error && <NoticeSurface tone="danger">{catalog.coverage.error.message}</NoticeSurface>}
      {coverage && (vectors ? <Stack gap="sm">
        <Metrics items={[
          { label: '可发送表情', value: vectors.sendable_count },
          { label: '候选样本上限', value: vectors.sample_count ?? '未启用表情选择' },
        ]} />
        <Facts items={vectors.routes.map(row => ({
          label: labels[row.kind],
          value: row.route === null ? '没有适用的已接管模型' : <Inline gap="xs">
            <Badge>路线 {row.route}</Badge><Text>{row.established} / {row.eligible}</Text>
          </Inline>,
        }))} />
      </Stack> : <Text>暂无向量覆盖数据。</Text>)}
    </Stack>
  </Disclosure>
}

type EmojiImageState = ReturnType<typeof useEmojiImage>

/** 只负责把已取到的图片渲染出来，加载失败或不可读时给出文字说明。 */
function EmojiPreview({ emoji, image, original = false }: { emoji: Emoji; image: EmojiImageState; original?: boolean }) {
  const [unreadable, setUnreadable] = useState(false)
  if (image.error || !emoji.emoji_hash || unreadable) return <Badge>{image.error?.message ?? '图片无法预览'}</Badge>
  if (!image.objectUrl) return <LoadingDots label="图片加载中" />
  return <MediaImage alt={emoji.description || `表情包 #${emoji.id}`} loading={original ? 'eager' : 'lazy'} src={image.objectUrl}
    onError={() => setUnreadable(true)} />
}

/** 详情弹窗里的原图预览。 */
function EmojiOriginal({ emoji, image }: { emoji: Emoji; image: EmojiImageState }) {
  return <AssetPreview ref={image.container}>
    <EmojiPreview emoji={emoji} image={image} original />
    {image.error && <IconButton icon="refresh" label="重试图片" size="sm" onClick={() => void image.refetch()} />}
  </AssetPreview>
}

function EmojiReview({ emoji, refreshStats, stats }: { emoji: Emoji; refreshStats: () => void; stats?: Counts }) {
  const image = useEmojiImage(emoji, true)
  const review = useEmojiReview(emoji, refreshStats)
  const disabled = approvalDisabled(emoji, review.isPending)
  return <Stack gap="sm">
    <EmojiOriginal emoji={emoji} image={image} />
    <Inline gap="xs" justify="between">
      <EmojiStatus emoji={emoji} stats={stats} mediaError={image.error} />
      <Inline gap="xs" wrap={false}>
        <IconButton icon="check" label="通过" size="sm" disabled={disabled.approve} onClick={() => review.mutate('approved')} />
        <IconButton icon="close" label="拒绝" size="sm" disabled={disabled.reject} onClick={() => review.mutate('rejected')} />
      </Inline>
    </Inline>
    <CollectionNotice operation="表情审批" phase={review.isError ? 'error' : review.isSuccess ? 'success' : 'idle'}
      message={review.error?.message ?? review.data?.message} />
  </Stack>
}

function EmojiCard({ emoji, catalog, open, edit, refreshStats }: {
  emoji: Emoji; catalog: EmojiCatalog; open: (id: number) => void; edit: (emoji: Emoji) => void; refreshStats: () => void
}) {
  const image = useEmojiImage(emoji, false)
  const selected = catalog.selected.has(emoji.id)
  const pending = catalog.list.isPlaceholderData
  const selectable = !pending && (selected || catalog.selected.size < selectionLimit)
  const review = useEmojiReview(emoji, refreshStats, catalog.setReview)
  const blocker = registrationBlocker(emoji, catalog.stats.data?.data, image.error)
  const label = `表情包 #${emoji.id}`
  return <AssetCard label={label} title={emoji.description || label}
    preview={<EmojiPreview emoji={emoji} image={image} />} previewRef={image.container}
    retry={image.error ? () => void image.refetch() : undefined}
    selected={selected} disabled={!selectable} onSelect={checked => catalog.select([emoji], checked)}
    onOpen={() => open(emoji.id)} tags={emoji.emotion ?? undefined}
    counts={[`收集 ${emoji.query_count} 次`, `使用 ${emoji.usage_count} 次`]}
    status={<EmojiStatus compact emoji={emoji} stats={catalog.stats.data?.data} mediaError={image.error} />}
    actionLabel={'审批' + label} busy={review.isPending} actions={<>
      <IconButton icon="edit" label={`编辑表情包 #${emoji.id}`} title="编辑" disabled={pending || !emoji.emoji_hash} onClick={() => edit(emoji)} />
      <IconButton icon="ban" variant="danger" label={`封禁表情包 #${emoji.id}`} title="封禁"
        disabled={pending || !emoji.emoji_hash || emoji.is_banned || review.isPending} onClick={() => review.mutate('ban')} />
      <IconButton icon="check" variant="primary" label={`通过表情包 #${emoji.id}`} title={blocker ?? (emoji.is_registered ? '已登记' : '通过并登记')}
        disabled={pending || !!blocker || emoji.is_registered || review.isPending} onClick={() => review.mutate('register')} />
    </>} />
}

export function EmojiRows({ catalog, open, edit, refreshStats }: {
  catalog: EmojiCatalog; open: (id: number) => void; edit: (emoji: Emoji) => void; refreshStats: () => void
}) {
  return <AssetGrid label="表情包列表" ref={catalog.grid} view={catalog.view} size={catalog.gridSize} rows={catalog.layout?.rows} pending={catalog.list.isPlaceholderData}>
    {catalog.list.isPending ? <LoadingDots label="正在加载表情包…" />
      : catalog.list.error && !catalog.rows.length ? null
      : !catalog.rows.length ? <EmptyState title="没有符合条件的表情包" />
      : catalog.rows.map(emoji => <EmojiCard key={emoji.id} emoji={emoji} catalog={catalog} open={open} edit={edit} refreshStats={refreshStats} />)}
  </AssetGrid>
}

function formatDate(timestamp: number | null) {
  return timestamp ? new Date(timestamp * 1000).toLocaleString('zh-CN') : '暂无'
}

export function EmojiDetails({ id, stats, close, edit, replace, maintain, refreshStats, actionResult }: {
  id: number; stats?: Counts; close: () => void; edit: (emoji: Emoji) => void; replace: (emoji: Emoji) => void;
  maintain: (action: CatalogAction) => void; refreshStats: () => void; actionResult: ReactNode
}) {
  const result = useEmojiDetail(id)
  const emoji = accessRevoked(result.error) ? undefined : result.data?.data
  return <Dialog open title="表情包详情" onOpenChange={close} actions={<IconButton icon="close" label="关闭" onClick={close} />}>
    {result.isPending && <LoadingDots label="正在加载详情…" />}
    {result.error && <NoticeSurface tone="danger">{result.error.message}</NoticeSurface>}
    {actionResult}
    {emoji && <Stack>
      <EmojiReview emoji={emoji} refreshStats={refreshStats} stats={stats} />
      <Facts items={[
        { label: '编号', value: emoji.id },
        { label: '描述', value: emoji.description || '暂无' },
        { label: '情绪标签', value: emoji.emotion || '暂无' },
        { label: '识别', value: emoji.description ? '已识别' : '待识别' },
        { label: '登记', value: emoji.is_registered ? '已登记' : '未登记' },
        { label: '封禁', value: emoji.is_banned ? '已封禁' : '未封禁' },
        { label: '格式', value: emoji.format.toUpperCase() || '暂无' },
        { label: '哈希', value: emoji.emoji_hash || '暂无' },
        { label: '收集时间', value: formatDate(emoji.record_time) },
        { label: '登记时间', value: formatDate(emoji.register_time) },
        { label: '最后使用', value: formatDate(emoji.last_used_time) },
        { label: '收集次数', value: emoji.query_count },
        { label: '使用次数', value: emoji.usage_count },
      ]} />
      <Text>拒绝后保留登记名额。封禁会释放名额，保留审批和标签。通过不会解封。手动登记会为待审核项补记通过。</Text>
      <Inline gap="xs" justify="end">
        <IconButton icon="edit" label="编辑表情包" onClick={() => edit(emoji)} disabled={!emoji.emoji_hash} />
        {emoji.is_banned ? <IconButton icon="unlock" label={actionLabels.unban} onClick={() => maintain({ kind: 'unban', ids: [id] })} />
          : <IconButton icon="ban" label={actionLabels.ban} onClick={() => maintain({ kind: 'ban', ids: [id] })} disabled={!emoji.emoji_hash} />}
        {emoji.is_registered && <IconButton icon="unlink" label="取消登记" onClick={() => maintain({ kind: 'unregister', ids: [id] })} />}
        {!emoji.is_banned && !emoji.is_registered && emoji.review !== 'rejected' && <>
          <IconButton icon="link" label={actionLabels.register} onClick={() => maintain({ kind: 'register', ids: [id] })} disabled={!!registrationBlocker(emoji, stats)} />
          <IconButton icon="swap" label="查看替换登记" onClick={() => replace(emoji)} disabled={!emoji.emoji_hash || !emoji.description} />
        </>}
        <IconButton icon="trash" label={actionLabels.delete} variant="danger" onClick={() => maintain({ kind: 'delete', id })} />
      </Inline>
    </Stack>}
  </Dialog>
}

export function EmojiEditor({ emoji, close }: { emoji: Emoji; close: () => void }) {
  const editor = useEmojiEditor(emoji, close)
  return <Dialog open title="编辑表情包" dismissible={!editor.save.isPending} onOpenChange={close}
    actions={<><DecisionButton choice="cancel" onClick={close} disabled={editor.save.isPending} />
      <IconButton icon="save" label="保存" type="submit" form="learning-emoji-edit" variant="primary" loading={editor.save.isPending} /></>}>
    <EditForm id="learning-emoji-edit" onSubmit={event => { event.preventDefault(); editor.save.mutate() }}>
      <Stack>
        <FormRow label="描述"><Textarea rows={2} maxLength={500} value={editor.description} onChange={event => editor.setDescription(event.currentTarget.value)} /></FormRow>
        <FormRow label="情绪标签" description="多个标签用逗号分隔。"><Textarea rows={2} maxLength={1000} value={editor.tags}
          onChange={event => editor.setTags(event.currentTarget.value)} /></FormRow>
        <Text>{editor.description.trim() ? '已识别' : '待识别'}</Text>
        {editor.save.error && <NoticeSurface tone="danger">{editor.save.error.message}</NoticeSurface>}
      </Stack>
    </EditForm>
  </Dialog>
}
