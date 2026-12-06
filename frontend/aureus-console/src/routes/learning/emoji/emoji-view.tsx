import { useState, type ReactNode } from 'react'
import { Badge, Button, Card, Dialog, EmptyState, FormRow, Grid, Inline, NoticeSurface, SearchField, Select, Stack, Switch, Textarea } from '../../../ui'
import { reviews, sorts, statuses, type Emoji, type Status } from './emoji-api'
import { actionLabels, pageSizes, selectionLimit, useEmojiDetail, useEmojiEditor, useEmojiImage, useEmojiLongPress, useEmojiReview,
  type CatalogAction, type EmojiCatalog } from './emoji-data'

export function EmojiFilters({ catalog }: { catalog: EmojiCatalog }) {
  const { filters, setFilter, search, setSearch } = catalog
  const stats = catalog.stats.data?.data
  const formats = Object.entries(stats?.formats ?? {})
  return <Stack gap="sm">
    <Inline gap="sm">
      <SearchField aria-label="搜索表情包" placeholder="搜索标签、描述或哈希" value={search} onChange={event => setSearch(event.currentTarget.value)} />
      <Button onClick={catalog.refresh}>刷新</Button>
    </Inline>
    <Grid minItemWidth="9rem" gap="sm">
      <FormRow label="状态"><Select value={filters.status} onChange={event => setFilter('status', event.currentTarget.value as typeof filters.status)}>
        <option value="all">全部{stats && ` (${stats.total})`}</option>
        {Object.entries(statuses).map(([key, label]) => <option key={key} value={key}>{label}{stats && ` (${stats[key as Status]})`}</option>)}
      </Select></FormRow>
      <FormRow label="审批"><Select value={filters.review} onChange={event => setFilter('review', event.currentTarget.value as typeof filters.review)}>
        <option value="all">全部</option>
        {Object.entries(reviews).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </Select></FormRow>
      <FormRow label="格式"><Select value={filters.format} onChange={event => setFilter('format', event.currentTarget.value)}>
        <option value="all">全部</option>
        {filters.format !== 'all' && !formats.some(([format]) => format === filters.format) && <option value={filters.format}>{filters.format.toUpperCase()}</option>}
        {formats.map(([format, count]) => <option key={format} value={format}>{format.toUpperCase()} ({count})</option>)}
      </Select></FormRow>
      <FormRow label="排序"><Select value={filters.sort} onChange={event => setFilter('sort', event.currentTarget.value as typeof filters.sort)}>
        {Object.entries(sorts).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </Select></FormRow>
      <FormRow label="顺序"><Select value={filters.order} onChange={event => setFilter('order', event.currentTarget.value as typeof filters.order)}>
        <option value="desc">倒序</option><option value="asc">正序</option>
      </Select></FormRow>
      <FormRow label="每页显示"><Select value={filters.size} onChange={event => setFilter('size', Number(event.currentTarget.value))}>
        {pageSizes.map(size => <option key={size} value={size}>{size}</option>)}
      </Select></FormRow>
    </Grid>
    {catalog.stats.error && <NoticeSurface tone="danger">{catalog.stats.error.message}</NoticeSurface>}
  </Stack>
}

export function EmojiCoverage({ catalog }: { catalog: EmojiCatalog }) {
  const coverage = catalog.coverage.data?.data
  const vectors = coverage?.vector_coverage
  return <Stack gap="sm">
    <Inline gap="sm">
      <Button onClick={catalog.loadCoverage} loading={catalog.coverage.isFetching}>{catalog.coverageRequested ? '刷新向量覆盖' : '查看向量覆盖'}</Button>
      {catalog.stats.data && <span>候选表情 {catalog.stats.data.data.candidate_count}</span>}
    </Inline>
    {catalog.coverage.error && <NoticeSurface tone="danger">{catalog.coverage.error.message}</NoticeSurface>}
    {coverage && (vectors ? <Inline>
      <Badge>情绪向量 {vectors.text_vectors.emotion.established} / {vectors.text_vectors.emotion.eligible}</Badge>
      <Badge>描述向量 {vectors.text_vectors.content.established} / {vectors.text_vectors.content.eligible}</Badge>
      <Badge>图片向量 {vectors.image_vectors.established} / {vectors.image_vectors.eligible}</Badge>
    </Inline> : <p>暂无向量覆盖数据。</p>)}
  </Stack>
}

function EmojiImage({ emoji, original = false, trigger }: {
  emoji: Emoji; original?: boolean; trigger?: (preview: ReactNode) => ReactNode
}) {
  const image = useEmojiImage(emoji, original)
  const [unreadable, setUnreadable] = useState(false)
  const alt = emoji.description || `表情包 #${emoji.id}`
  const preview = image.error || !emoji.emoji_hash || unreadable
    ? <span>{image.error?.message ?? '图片无法预览'}</span>
    : image.objectUrl ? <img alt={alt} loading={original ? 'eager' : 'lazy'} src={image.objectUrl} onError={() => setUnreadable(true)} />
      : <span role="status">图片加载中</span>
  return <figure className={original ? 'learning-emoji-original' : 'learning-emoji-thumbnail'} ref={image.container}>
    {trigger ? trigger(preview) : preview}
    {image.error && <Button size="sm" onClick={() => void image.refetch()}>重试图片</Button>}
  </figure>
}

function EmojiReview({ emoji, refreshStats }: { emoji: Emoji; refreshStats: () => void }) {
  const review = useEmojiReview(emoji, refreshStats)
  return <Stack gap="sm">
    <Inline gap="xs">
      <Badge tone={emoji.review === 'rejected' ? 'danger' : emoji.review === 'approved' ? 'ok' : 'neutral'}>{reviews[emoji.review]}</Badge>
      <Button size="sm" disabled={review.isPending || !emoji.emoji_hash || emoji.review === 'approved'} onClick={() => review.mutate('approved')}>通过</Button>
      <Button size="sm" disabled={review.isPending || !emoji.emoji_hash || emoji.review === 'rejected'} onClick={() => review.mutate('rejected')}>拒绝</Button>
    </Inline>
    {emoji.waiting_registration && <Badge tone="warn">{emoji.registration_block_reason === 'missing_description' ? '缺少描述，待登记' : '待登记'}</Badge>}
    {review.isError && <NoticeSurface tone="danger">{review.error.message}</NoticeSurface>}
    {review.data?.message && <span role="status">{review.data.message}</span>}
  </Stack>
}

function EmojiCard({ emoji, catalog, open, refreshStats }: {
  emoji: Emoji; catalog: EmojiCatalog; open: (id: number) => void; refreshStats: () => void
}) {
  const selected = catalog.selected.has(emoji.id)
  const selectable = selected || catalog.selected.size < selectionLimit
  const trigger = useEmojiLongPress(() => { if (selectable) catalog.select([emoji], true) }, () => open(emoji.id))
  return <Card className="learning-emoji-row" aria-label={`表情包 #${emoji.id}`}>
    <EmojiImage emoji={emoji} trigger={preview => <Button className="learning-emoji-image-button" variant="ghost"
      aria-label={`查看表情包 #${emoji.id}`} {...trigger}>{preview}</Button>} />
    <Stack gap="sm">
      <Inline gap="xs">
        <Button size="sm" onClick={() => open(emoji.id)}>{emoji.description || `表情包 #${emoji.id}`}</Button>
        <Badge>{statuses[emoji.status]}</Badge>
        {emoji.format && <Badge>{emoji.format.toUpperCase()}</Badge>}
      </Inline>
      {emoji.emotion && <p>{emoji.emotion}</p>}
      <span>收集 {emoji.query_count} 次 · 使用 {emoji.usage_count} 次</span>
      <EmojiReview emoji={emoji} refreshStats={refreshStats} />
    </Stack>
    <FormRow label="选择"><Switch aria-label={`选择表情包 #${emoji.id}`} checked={selected} disabled={!selectable}
      onChange={event => catalog.select([emoji], event.currentTarget.checked)} /></FormRow>
  </Card>
}

const gridWidths = { small: '8rem', medium: '9rem', large: '13rem' }

export function EmojiRows({ catalog, open, refreshStats }: {
  catalog: EmojiCatalog; open: (id: number) => void; refreshStats: () => void
}) {
  if (catalog.list.isPending) return <p role="status">正在加载表情包…</p>
  if (catalog.list.error) return <NoticeSurface tone="danger"><Inline>{catalog.list.error.message}
    <Button onClick={catalog.refresh}>重试</Button></Inline></NoticeSurface>
  if (!catalog.rows.length) return <EmptyState title="没有符合条件的表情包" />
  return <Grid gap="sm" minItemWidth={gridWidths[catalog.gridSize]} className="learning-emoji-results" data-view={catalog.view} aria-label="表情包列表">
    {catalog.rows.map(emoji => <EmojiCard key={emoji.id} emoji={emoji} catalog={catalog} open={open} refreshStats={refreshStats} />)}
  </Grid>
}

function formatDate(timestamp: number | null) {
  return timestamp ? new Date(timestamp * 1000).toLocaleString('zh-CN') : '暂无'
}

export function EmojiDetails({ id, close, edit, replace, maintain, refreshStats, actionResult }: {
  id: number; close: () => void; edit: (emoji: Emoji) => void; replace: (emoji: Emoji) => void;
  maintain: (action: CatalogAction) => void; refreshStats: () => void; actionResult: ReactNode
}) {
  const result = useEmojiDetail(id)
  const emoji = result.data?.data
  return <Dialog open title="表情包详情" onOpenChange={close} actions={<Button onClick={close}>关闭</Button>}>
    {result.isPending && <p role="status">正在加载详情…</p>}
    {result.error && <NoticeSurface tone="danger">{result.error.message}</NoticeSurface>}
    {actionResult}
    {emoji && <Stack>
      <EmojiImage emoji={emoji} original />
      <dl className="learning-emoji-details">
        <dt>编号</dt><dd>{emoji.id}</dd>
        <dt>描述</dt><dd>{emoji.description || '暂无'}</dd>
        <dt>情绪标签</dt><dd>{emoji.emotion || '暂无'}</dd>
        <dt>格式</dt><dd>{emoji.format.toUpperCase() || '暂无'}</dd>
        <dt>哈希</dt><dd>{emoji.emoji_hash || '暂无'}</dd>
        <dt>收集时间</dt><dd>{formatDate(emoji.record_time)}</dd>
        <dt>登记时间</dt><dd>{formatDate(emoji.register_time)}</dd>
        <dt>最后使用</dt><dd>{formatDate(emoji.last_used_time)}</dd>
        <dt>收集次数</dt><dd>{emoji.query_count}</dd>
        <dt>使用次数</dt><dd>{emoji.usage_count}</dd>
      </dl>
      <EmojiReview emoji={emoji} refreshStats={refreshStats} />
      <Inline gap="sm">
        <Button onClick={() => edit(emoji)} disabled={!emoji.emoji_hash}>编辑</Button>
        {emoji.is_banned ? <Button onClick={() => maintain({ kind: 'restore', ids: [id] })}>{actionLabels.restore}</Button>
          : <Button onClick={() => maintain({ kind: 'ban', ids: [id] })} disabled={!emoji.emoji_hash}>{actionLabels.ban}</Button>}
        {!emoji.is_banned && !emoji.is_registered && <>
          <Button onClick={() => maintain({ kind: 'register', ids: [id] })} disabled={!emoji.emoji_hash}>{actionLabels.register}</Button>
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
        <FormRow label="状态"><Select value={editor.status} onChange={event => editor.setStatus(event.currentTarget.value as Status)}>
          {Object.entries(statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select></FormRow>
        {editor.save.error && <NoticeSurface tone="danger">{editor.save.error.message}</NoticeSurface>}
      </Stack>
    </form>
  </Dialog>
}
