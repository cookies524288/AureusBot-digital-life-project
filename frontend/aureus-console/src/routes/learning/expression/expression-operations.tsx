import { ApiError } from '../../../lib/api'
import { Badge, Button, Card, Dialog, EmptyState, Field, Grid, IconButton, Inline, Input, NoticeSurface, Pager, Progress, SearchField, Select, Stack } from '../../../ui'
import { clusterSize, memberSize, qualityPageSize, type QualityAction } from './expression-api'
import { expressionDate } from './expression-data'
import { ExpressionError } from './expression-dialogs'
import { clusterKey, useExpressionClusters, useExpressionQuality, useExpressionVectors } from './expression-operations-data'

const statuses: Record<string, string> = { passed: '模型通过', rejected: '模型拒绝', error: '质检错误' }
const reasons: Record<string, string> = {
  matched: '情境与说法匹配', mismatch: '情境不匹配', too_specific: '说法过于特指',
  no_route: '没有可用质检器官', blocked: '预算或安全网关拒绝', failed: '质检调用失败', invalid: '质检结果无效',
}
const actions: Record<QualityAction, string> = { rescued: '挽回', withdrawn: '撤回挽回' }
const pages = (total: number, size: number) => Math.max(1, Math.ceil(total / size))

export function ExpressionQuality() {
  const model = useExpressionQuality()
  const result = model.list.data
  const preview = model.preview.data
  const pending = model.preview.isPending || model.write.isPending
  return <Stack>
    <Card><Stack>
      <Inline justify="between"><h2>表达质检记录</h2><IconButton icon="refresh" label="刷新质检记录" loading={model.list.isFetching} onClick={() => void model.list.refetch()} /></Inline>
      <div className="learning-filters">
        <Field label="质检来源"><Select value={model.filters.source} onChange={event => model.move({ source: event.target.value })}>
          <option value="">全部获准来源</option>
          {result?.sources.map(source => <option key={source.key} value={source.key}>{source.label}</option>)}
        </Select></Field>
        <Field label="质检状态"><Select value={model.filters.status} onChange={event => model.move({ status: event.target.value })}>
          <option value="">全部状态</option>{Object.entries(statuses).map(([value, title]) => <option key={value} value={value}>{title}</option>)}
        </Select></Field>
        <Field label="开始日期（UTC）"><Input type="date" value={model.filters.start} onChange={event => model.move({ start: event.target.value })} /></Field>
        <Field label="结束日期（UTC）"><Input type="date" value={model.filters.end} onChange={event => model.move({ end: event.target.value })} /></Field>
      </div>
    </Stack></Card>
    {model.list.isPending && <NoticeSurface>正在读取质检记录…</NoticeSurface>}
    <ExpressionError error={model.list.error || model.preview.error} />
    {result && !result.items.length && <EmptyState title={result.enabled ? '没有匹配的质检记录' : '当前没有可用的质检记录'} />}
    {result?.items.map(item => {
      const action = item.status === 'rejected' && !item.actions.length ? 'rescued'
        : item.status === 'rejected' && item.actions.length === 1 && item.actions[0][0] === 'rescued' ? 'withdrawn' : undefined
      return <Card key={item.id}><Stack gap="sm">
        <Inline justify="between"><Badge>{statuses[item.status] ?? item.status}</Badge>
          {action && <Button size="sm" disabled={pending} onClick={() => model.preview.mutate({ id: item.id, action })}>{actions[action]}预览</Button>}
        </Inline>
        <p>{item.text}</p><p>{item.detail}</p>
        <p>{reasons[item.reason] ?? item.reason} · {item.source_label} · {new Date(item.recorded_at).toLocaleString('zh-CN')}</p>
        {item.actions.map(([action, date]) => <p key={`${action}-${date}`}>{action === 'rescued' ? '已挽回' : '已撤回挽回'} · {new Date(date).toLocaleString('zh-CN')}</p>)}
      </Stack></Card>
    })}
    {result && <Inline justify="between"><span>共 {result.total} 条</span>
      <Pager page={model.filters.page} totalPages={pages(result.total, qualityPageSize)} jumpLabel="质检记录跳页"
        onPageChange={page => model.move({ page })} />
    </Inline>}
    {preview && <Dialog open title={`确认${actions[preview.action]}质检条目`} dismissible={!pending} onOpenChange={() => { model.preview.reset(); model.write.reset() }}
      actions={<><Button disabled={pending} onClick={() => { model.preview.reset(); model.write.reset() }}>取消</Button>
        <Button variant="primary" loading={model.write.isPending} onClick={() => model.write.mutate(preview)}>确认</Button></>}>
      <Stack><p>维护当前来源下的学习条目。原质检记录会保留。</p>
        <p>来源：{result?.sources.find(source => source.key === preview.data.scope)?.label ?? '当前获准来源'}</p>
        <p>{preview.data.text}</p><p>{preview.data.detail}</p><ExpressionError error={model.write.error} />
      </Stack>
    </Dialog>}
  </Stack>
}

const spaceStates = { active: '使用中', syncing: '同步中', saved: '未使用' }
const syncStates = { syncing: '正在同步表达向量', failed: '同步失败', ready: '当前补建任务已结束', empty: '尚未建立向量索引' }
const buildStates = { disabled: '构建已停用', unconfigured: '未配置向量模型', waiting_profile: '等待本机向量配置',
  pending: '等待补建', running: '正在补建', completed: '补建已完成' }
const bytesPerMiB = 1024 * 1024

function ExpressionVectors() {
  const model = useExpressionVectors()
  const spaces = model.spaces.data
  const progress = model.progress.data
  return <>
    <Button onClick={() => model.setOpen(true)}>向量库</Button>
    <Dialog open={model.open} title="表达向量库" dismissible={!model.remove.isPending} onOpenChange={model.setOpen}
      actions={<Button onClick={() => model.setOpen(false)} disabled={model.remove.isPending}>关闭</Button>}>
      <Stack>
        <Inline justify="end"><IconButton icon="refresh" label="刷新向量库" loading={model.spaces.isFetching || model.progress.isFetching}
          onClick={() => { void model.spaces.refetch(); void model.progress.refetch() }} /></Inline>
        {spaces && <p>{syncStates[spaces.state]}</p>}
        {progress && <Stack gap="xs"><p>{buildStates[progress.status]} · {progress.completed}/{progress.total} · {progress.percent}%</p>
          {progress.total > 0 && <Progress aria-label="表达向量构建进度" value={progress.percent} max={100} />}
        </Stack>}
        <ExpressionError error={model.spaces.error || model.progress.error || model.remove.error} />
        {spaces?.last_error && <NoticeSurface tone="danger">{spaces.last_error}</NoticeSurface>}
        {model.spaces.isPending && <NoticeSurface>正在读取向量库…</NoticeSurface>}
        {spaces?.items.length === 0 && <EmptyState title="暂无向量库" />}
        {spaces?.items.map(space => <Card key={space.space_id}><Stack gap="sm">
          <Inline><strong>{space.embedding_fingerprint.model_identifier ?? space.embedding_fingerprint.model ?? space.space_id}</strong>
            <Badge>{spaceStates[space.state]}</Badge></Inline>
          {space.embedding_fingerprint.provider && <p>{space.embedding_fingerprint.provider}</p>}
          {space.embedding_fingerprint.base_url && <p>{space.embedding_fingerprint.base_url}</p>}
          <p>维度 {space.embedding_fingerprint.dimension ?? '未知'} · 表达 {space.vector_count} 条 · {(space.size_bytes / bytesPerMiB).toFixed(2)} MiB</p>
          <p>最后使用：{expressionDate(space.last_used_at)}</p>
          <Button variant="danger" size="sm" disabled={!space.can_delete || model.remove.isPending}
            title={space.can_delete ? undefined : '当前向量空间不可删除'} onClick={() => model.remove.mutate(space.space_id)}>删除未使用的向量库</Button>
        </Stack></Card>)}
      </Stack>
    </Dialog>
  </>
}

export function ExpressionClusters({ openExpression }: { openExpression: (id: number) => void }) {
  const model = useExpressionClusters()
  const listing = model.clusters.data
  const members = model.member.data
  const active = model.active
  return <Stack>
    <Card><Stack>
      <Inline justify="between"><h2>表达方式簇</h2><Inline>
        <ExpressionVectors />
        <IconButton icon="refresh" label="刷新表达方式簇" loading={model.clusters.isFetching || model.member.isFetching}
          onClick={() => { void model.clusters.refetch(); if (active) void model.member.refetch() }} />
      </Inline></Inline>
      <p>按使用情景分簇。有可用向量时也会识别相近情景；没有向量时按规范化后的情景文字分组。开启按簇召回后，每个命中的簇随机选一条可用表达。这里只展示逐条授权的成员。</p>
      {listing && <p>表达 {listing.sample_count} 条 · 表达方式簇 {listing.total_clusters} 个
        {listing.embedding_model ? ` · ${listing.embedding_model}` : ''}
        {listing.embedding_dimension ? ` · ${listing.embedding_dimension} 维` : ''}</p>}
      <SearchField aria-label="搜索表达方式簇" placeholder="搜索表达方式簇" value={model.search} maxLength={200}
        onChange={event => model.move('expressionClusterSearch', event.target.value)} />
      {model.clusters.isPending && <NoticeSurface>正在读取表达方式簇…</NoticeSurface>}
      <ExpressionError error={model.clusters.error} />
      {listing && !listing.clusters.length && <EmptyState title={listing.index_exists ? '没有匹配的表达方式簇' : '暂无获准展示的表达方式簇'} />}
      {!!listing?.clusters.length && <Grid columns={3}>
        {listing.clusters.map(cluster => <Button key={clusterKey(cluster)} aria-pressed={model.activeKey === clusterKey(cluster)}
          onClick={() => model.move('expressionClusterSelection', clusterKey(cluster))}>
          表达方式簇 {cluster.cluster_id} · {cluster.size} 条 · {cluster.embedding_profile_marker.slice(0, 12)}
        </Button>)}
      </Grid>}
      {listing && <Pager page={model.page} totalPages={pages(listing.total_clusters, clusterSize)} jumpLabel="表达方式簇跳页"
        onPageChange={page => model.move('expressionClusterPage', String(page))} />}
    </Stack></Card>
    {active && <Card><Stack>
      <h3>表达方式簇 {active.cluster_id} 成员</h3>
      {model.member.isPending && <NoticeSurface>正在读取簇成员…</NoticeSurface>}
      {model.member.error instanceof ApiError && model.member.error.status === 404 && <p>已选表达方式簇已失效，请刷新后重新选择。</p>}
      <ExpressionError error={model.member.error} />
      {members?.data.length === 0 && <EmptyState title="暂无成员" />}
      {members?.data.map(member => <Card key={member.id}><Stack gap="xs">
        <Inline justify="between"><strong>#{member.id} · {member.situation}</strong>
          <Button size="sm" aria-label={`查看表达 ${member.id}`} onClick={() => openExpression(member.id)}>查看表达</Button>
        </Inline>
        <p>{member.style}</p><p>{member.chat_name || '全局共享'} · {member.count} 次</p>
      </Stack></Card>)}
      {members && <Pager page={model.memberPage} totalPages={pages(members.total_members, memberSize)} jumpLabel="簇成员跳页"
        onPageChange={page => model.move('expressionMemberPage', String(page))} />}
    </Stack></Card>}
  </Stack>
}
