import { useState, type ReactNode } from 'react'
import { Badge, Button, Card, Dialog, Disclosure, EmptyState, Field, FormRow, IconButton, Inline, Input, NoticeSurface, Select, Stack, Textarea,
  type StatusTone } from '../../../ui'
import { reviews, sorts, type Emoji, type Counts, type Review } from './emoji-api'
import { actionLabels, gridSizes, pageSizes, selectionLimit, useEmojiDetail, useEmojiEditor, useEmojiImage, useEmojiLongPress, useEmojiReview,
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
  const status = reason ? `不可用 · ${reason}` : '可用'
  if (compact) return <Badge tone={reason ? 'warn' : 'ok'} title={`${status} · ${reviews[emoji.review]}`}>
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
  return <div className="learning-filters learning-emoji-filters">
    <Field label="审批"><Select value={filters.review} onChange={event => setFilter('review', event.currentTarget.value as typeof filters.review)}>
      <option value="all">全部</option>
      {Object.entries(reviews).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </Select></Field>
    <Field label="格式"><Select value={filters.format} onChange={event => setFilter('format', event.currentTarget.value)}>
      <option value="all">全部</option>
      {filters.format !== 'all' && !formats.some(([format]) => format === filters.format) && <option value={filters.format}>{filters.format.toUpperCase()}</option>}
      {formats.map(([format, count]) => <option key={format} value={format}>{format.toUpperCase()} ({count})</option>)}
    </Select></Field>
    <Field label="排序"><Select value={filters.sort} onChange={event => setFilter('sort', event.currentTarget.value as typeof filters.sort)}>
      {Object.entries(sorts).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </Select></Field>
    <Field label="顺序"><Select value={filters.order} onChange={event => setFilter('order', event.currentTarget.value as typeof filters.order)}>
      <option value="desc">倒序</option><option value="asc">正序</option>
    </Select></Field>
    <Field label="每页显示"><Select value={catalog.automatic ? 0 : filters.size} onChange={event => setFilter('size', Number(event.currentTarget.value))}>
      <option value={0}>自动（适应窗口）</option>
      {pageSizes.map(size => <option key={size} value={size}>{size}</option>)}
    </Select></Field>
    <Field label="表情包浏览方式"><Select value={catalog.view} onChange={event => catalog.setView(event.currentTarget.value as EmojiView)}>
      <option value="auto">自动布局</option><option value="list">列表视图</option><option value="grid">网格视图</option>
    </Select></Field>
    {catalog.view !== 'list' && <Field label="表情包网格大小"><Select value={catalog.gridSize}
      onChange={event => catalog.setGridSize(event.currentTarget.value as GridSize)}>
      {Object.entries(gridSizes).map(([key, text]) => <option value={key} key={key}>{text}卡片</option>)}
    </Select></Field>}
  </div>
}

export function EmojiCoverage({ catalog }: { catalog: EmojiCatalog }) {
  const labels = { emoji_emotion: '情绪向量', emoji_content: '内容向量', emoji_image: '图片向量' }
  const coverage = catalog.coverage.isFetching || catalog.coverage.error ? undefined : catalog.coverage.data?.data
  const vectors = coverage?.vector_coverage
  return <Disclosure summary="向量覆盖与候选统计">
    <Stack gap="sm">
      <Inline gap="sm">
        {catalog.coverageRequested ? <IconButton icon="refresh" label="刷新向量覆盖" onClick={catalog.loadCoverage} loading={catalog.coverage.isFetching} />
          : <Button onClick={catalog.loadCoverage}>查看向量覆盖</Button>}
        {!vectors && catalog.stats.data && <span>可发送表情 {catalog.stats.data.data.candidate_count}</span>}
      </Inline>
      {catalog.coverage.error && <NoticeSurface tone="danger">{catalog.coverage.error.message}</NoticeSurface>}
      {coverage && (vectors ? <Inline>
        <span>可发送表情 {vectors.sendable_count} · {vectors.sample_count === null ? '未启用表情选择' : `候选样本最多 ${vectors.sample_count}`}</span>
        {vectors.routes.map(row => <Badge key={`${row.kind}:${row.route}`}>{labels[row.kind]} · {row.route === null
          ? '没有适用的已接管模型' : `路线 ${row.route} · ${row.established} / ${row.eligible}`}</Badge>)}
      </Inline> : <p>暂无向量覆盖数据。</p>)}
    </Stack>
  </Disclosure>
}

type EmojiImageState = ReturnType<typeof useEmojiImage>

/** 只负责把已取到的图片渲染出来，加载失败或不可读时给出文字说明。 */
function EmojiPreview({ emoji, image, original = false }: { emoji: Emoji; image: EmojiImageState; original?: boolean }) {
  const [unreadable, setUnreadable] = useState(false)
  if (image.error || !emoji.emoji_hash || unreadable) return <span>{image.error?.message ?? '图片无法预览'}</span>
  if (!image.objectUrl) return <span role="status">图片加载中</span>
  return <img alt={emoji.description || `表情包 #${emoji.id}`} loading={original ? 'eager' : 'lazy'} src={image.objectUrl}
    onError={() => setUnreadable(true)} />
}

/** 详情弹窗里的原图预览。 */
function EmojiOriginal({ emoji, image }: { emoji: Emoji; image: EmojiImageState }) {
  return <figure className="learning-emoji-original" ref={image.container}>
    <EmojiPreview emoji={emoji} image={image} original />
    {image.error && <Button size="sm" onClick={() => void image.refetch()}>重试图片</Button>}
  </figure>
}

function EmojiTile({ emoji, trigger, image }: {
  emoji: Emoji; trigger: ReturnType<typeof useEmojiLongPress>; image: EmojiImageState
}) {
  return <figure className="learning-emoji-frame" ref={image.container}>
    <Button className="learning-emoji-image-button" variant="ghost" aria-label={`查看表情包 #${emoji.id}`} {...trigger}>
      <EmojiPreview emoji={emoji} image={image} />
    </Button>
    {image.error && <Button size="sm" onClick={() => void image.refetch()}>重试图片</Button>}
  </figure>
}

function EmojiReview({ emoji, refreshStats, stats }: { emoji: Emoji; refreshStats: () => void; stats?: Counts }) {
  const image = useEmojiImage(emoji, true)
  const review = useEmojiReview(emoji, refreshStats)
  const disabled = approvalDisabled(emoji, review.isPending)
  return <Stack gap="sm">
    <EmojiOriginal emoji={emoji} image={image} />
    <Inline gap="xs">
      <EmojiStatus emoji={emoji} stats={stats} mediaError={image.error} />
      <Button size="sm" disabled={disabled.approve} onClick={() => review.mutate('approved')}>通过</Button>
      <Button size="sm" disabled={disabled.reject} onClick={() => review.mutate('rejected')}>拒绝</Button>
    </Inline>
    {review.isError && <NoticeSurface tone="danger">{review.error.message}</NoticeSurface>}
    {review.data?.message && <span role="status">{review.data.message}</span>}
  </Stack>
}

function EmojiCard({ emoji, catalog, open, edit, refreshStats }: {
  emoji: Emoji; catalog: EmojiCatalog; open: (id: number) => void; edit: (emoji: Emoji) => void; refreshStats: () => void
}) {
  const image = useEmojiImage(emoji, false)
  const selected = catalog.selected.has(emoji.id)
  const selectable = selected || catalog.selected.size < selectionLimit
  const review = useEmojiReview(emoji, refreshStats, true)
  const trigger = useEmojiLongPress(() => { if (selectable) catalog.select([emoji], true) }, () => open(emoji.id))
  const blocker = registrationBlocker(emoji, catalog.stats.data?.data, image.error)
  return <Card className="learning-emoji-card" aria-label={`表情包 #${emoji.id}`} data-selected={selected ? 'true' : undefined}>
    <EmojiTile emoji={emoji} trigger={trigger} image={image} />
    <Button className="learning-emoji-body" variant="ghost" onClick={() => open(emoji.id)} aria-label={`表情包 #${emoji.id} 完整信息`}>
      <span className="learning-emoji-title">{emoji.description || `表情包 #${emoji.id}`}</span>
      <span className="learning-emoji-meta">
        <EmojiStatus compact emoji={emoji} stats={catalog.stats.data?.data} mediaError={image.error} />
        <span className="learning-emoji-counts">收集 {emoji.query_count} 次 · 使用 {emoji.usage_count} 次</span>
        {emoji.emotion && <span className="learning-emoji-tags">{emoji.emotion}</span>}
      </span>
    </Button>
    <label className="learning-emoji-pick">
      <Input type="checkbox" className="learning-emoji-pick-input" aria-label={`选择表情包 #${emoji.id}`} checked={selected}
        disabled={!selectable} onChange={event => catalog.select([emoji], event.currentTarget.checked)} />
    </label>
    <div className="learning-emoji-actions" role="group" aria-label={`审批表情包 #${emoji.id}`} aria-busy={review.isPending || undefined}>
      <IconButton icon="edit" label={`编辑表情包 #${emoji.id}`} title="编辑" disabled={!emoji.emoji_hash} onClick={() => edit(emoji)} />
      <IconButton icon="close" variant="danger" label={`封禁表情包 #${emoji.id}`} title="封禁"
        disabled={!emoji.emoji_hash || emoji.is_banned || review.isPending} onClick={() => review.mutate('ban')} />
      <IconButton icon="check" variant="primary" label={`通过表情包 #${emoji.id}`} title={blocker ?? (emoji.is_registered ? '已登记' : '通过并登记')}
        disabled={!!blocker || emoji.is_registered || review.isPending} onClick={() => review.mutate('register')} />
    </div>
  </Card>
}

export function EmojiRows({ catalog, open, edit, refreshStats }: {
  catalog: EmojiCatalog; open: (id: number) => void; edit: (emoji: Emoji) => void; refreshStats: () => void
}) {
  return <div className="learning-emoji-results" ref={catalog.grid} data-view={catalog.view} data-size={catalog.gridSize}
    style={catalog.layout && { gridTemplateRows: `repeat(${catalog.layout.rows}, minmax(0, 1fr))` }} aria-label="表情包列表">
    {catalog.list.isPending ? <p role="status">正在加载表情包…</p>
      : catalog.list.error ? <NoticeSurface tone="danger"><Inline>{catalog.list.error.message}
        <Button onClick={catalog.refresh}>重试</Button></Inline></NoticeSurface>
      : !catalog.rows.length ? <EmptyState title="没有符合条件的表情包" description="调整筛选条件，或尝试更短的关键词。" />
      : catalog.rows.map(emoji => <EmojiCard key={emoji.id} emoji={emoji} catalog={catalog} open={open} edit={edit} refreshStats={refreshStats} />)}
  </div>
}

function formatDate(timestamp: number | null) {
  return timestamp ? new Date(timestamp * 1000).toLocaleString('zh-CN') : '暂无'
}

export function EmojiDetails({ id, stats, close, edit, replace, maintain, refreshStats, actionResult }: {
  id: number; stats?: Counts; close: () => void; edit: (emoji: Emoji) => void; replace: (emoji: Emoji) => void;
  maintain: (action: CatalogAction) => void; refreshStats: () => void; actionResult: ReactNode
}) {
  const result = useEmojiDetail(id)
  const emoji = result.data?.data
  return <Dialog open title="表情包详情" onOpenChange={close} actions={<Button onClick={close}>关闭</Button>}>
    {result.isPending && <p role="status">正在加载详情…</p>}
    {result.error && <NoticeSurface tone="danger">{result.error.message}</NoticeSurface>}
    {actionResult}
    {emoji && <Stack>
      <EmojiReview emoji={emoji} refreshStats={refreshStats} stats={stats} />
      <dl className="learning-emoji-details">
        <dt>编号</dt><dd>{emoji.id}</dd>
        <dt>描述</dt><dd>{emoji.description || '暂无'}</dd>
        <dt>情绪标签</dt><dd>{emoji.emotion || '暂无'}</dd>
        <dt>识别</dt><dd>{emoji.description ? '已识别' : '待识别'}</dd>
        <dt>登记</dt><dd>{emoji.is_registered ? '已登记' : '未登记'} · {emoji.is_banned ? '已封禁' : '未封禁'}</dd>
        <dt>格式</dt><dd>{emoji.format.toUpperCase() || '暂无'}</dd>
        <dt>哈希</dt><dd>{emoji.emoji_hash || '暂无'}</dd>
        <dt>收集时间</dt><dd>{formatDate(emoji.record_time)}</dd>
        <dt>登记时间</dt><dd>{formatDate(emoji.register_time)}</dd>
        <dt>最后使用</dt><dd>{formatDate(emoji.last_used_time)}</dd>
        <dt>收集次数</dt><dd>{emoji.query_count}</dd>
        <dt>使用次数</dt><dd>{emoji.usage_count}</dd>
      </dl>
      <p>拒绝后保留登记名额。封禁会释放名额，保留审批和标签。通过不会解封。手动登记会为待审核项补记通过。</p>
      <Inline gap="sm">
        <IconButton icon="edit" label="编辑表情包" onClick={() => edit(emoji)} disabled={!emoji.emoji_hash} />
        {emoji.is_banned ? <Button onClick={() => maintain({ kind: 'unban', ids: [id] })}>{actionLabels.unban}</Button>
          : <Button onClick={() => maintain({ kind: 'ban', ids: [id] })} disabled={!emoji.emoji_hash}>{actionLabels.ban}</Button>}
        {emoji.is_registered && <Button onClick={() => maintain({ kind: 'unregister', ids: [id] })}>取消登记</Button>}
        {!emoji.is_banned && !emoji.is_registered && emoji.review !== 'rejected' && <>
          <Button onClick={() => maintain({ kind: 'register', ids: [id] })} disabled={!!registrationBlocker(emoji, stats)}>{actionLabels.register}</Button>
          <Button onClick={() => replace(emoji)} disabled={!emoji.emoji_hash || !emoji.description}>查看替换登记</Button>
        </>}
        <Button variant="danger" onClick={() => maintain({ kind: 'delete', id })}>{actionLabels.delete}</Button>
      </Inline>
    </Stack>}
  </Dialog>
}

export function EmojiEditor({ emoji, close }: { emoji: Emoji; close: () => void }) {
  const editor = useEmojiEditor(emoji, close)
  return <Dialog open title="编辑表情包" dismissible={!editor.save.isPending} onOpenChange={close}
    actions={<><Button onClick={close} disabled={editor.save.isPending}>取消</Button>
      <Button type="submit" form="learning-emoji-edit" variant="primary" loading={editor.save.isPending}>保存</Button></>}>
    <form id="learning-emoji-edit" onSubmit={event => { event.preventDefault(); editor.save.mutate() }}>
      <Stack>
        <FormRow label="描述"><Textarea rows={2} maxLength={500} value={editor.description} onChange={event => editor.setDescription(event.currentTarget.value)} /></FormRow>
        <FormRow label="情绪标签" description="多个标签用逗号分隔。"><Textarea rows={2} maxLength={1000} value={editor.tags}
          onChange={event => editor.setTags(event.currentTarget.value)} /></FormRow>
        <p>识别状态由描述决定（{editor.description.trim() ? '已识别' : '待识别'}）。保存会替换已修改的内容，清空标签会移除全部标签。</p>
        {editor.save.error && <NoticeSurface tone="danger">{editor.save.error.message}</NoticeSurface>}
      </Stack>
    </form>
  </Dialog>
}
