import { Collection, CollectionFields, CollectionList, CollectionOption } from '../../../ui/Collection'
import { accessRevoked } from '../api'
import { ApiError } from '../../../lib/api'
import { LoadingDots, Badge, Card, CardHeading, Checkbox, Dialog, EmptyState, Facts, Field, DecisionButton, IconButton, Inline,
  Input, ListRow, Metrics, NoticeSurface, Pager, Progress, RecordList, SearchField, Select, Stack,
  Text } from '../../../ui'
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
  const result = accessRevoked(model.list.error) ? undefined : model.list.data
  const preview = model.preview.data
  const pending = model.list.isPlaceholderData || model.preview.isPending || model.write.isPending
  return <Stack>
    <Card><Stack>
      <Inline justify="between"><CardHeading level={2} title="表达质检记录" /><IconButton icon="refresh" label="刷新质检记录" loading={model.list.isFetching} onClick={() => void model.list.refetch()} /></Inline>
      <CollectionFields>
        <Field label="质检来源"><Select value={model.filters.source} onChange={event => model.move({ source: event.target.value })}
        options={[{ value: '', label: '全部获准来源' }, ...(result?.sources ?? []).map(source => ({ value: source.key, label: source.label }))]} /></Field>
        <Field label="质检状态"><Select value={model.filters.status} onChange={event => model.move({ status: event.target.value })}
        options={[{ value: '', label: '全部状态' }, ...Object.entries(statuses).map(([value, label]) => ({ value, label }))]} /></Field>
        <Field label="开始日期（UTC）"><Input type="date" value={model.filters.start} onChange={event => model.move({ start: event.target.value })} /></Field>
        <Field label="结束日期（UTC）"><Input type="date" value={model.filters.end} onChange={event => model.move({ end: event.target.value })} /></Field>
      </CollectionFields>
    </Stack></Card>
    {model.list.isPending && <LoadingDots label="正在读取质检记录…" />}
    <ExpressionError error={model.list.error || model.preview.error} />
    {result && !result.items.length && <EmptyState title={result.enabled ? '没有匹配的质检记录' : '当前没有可用的质检记录'} />}
    {result?.items.map(item => {
      const action = item.status === 'rejected' && !item.actions.length ? 'rescued'
        : item.status === 'rejected' && item.actions.length === 1 && item.actions[0][0] === 'rescued' ? 'withdrawn' : undefined
      return <Card key={item.id}><Stack gap="sm">
        <Inline justify="between"><Badge>{statuses[item.status] ?? item.status}</Badge>
          {action && <IconButton icon="eye" label={`${actions[action]}预览`} size="sm" disabled={pending} onClick={() => model.preview.mutate({ id: item.id, action })} />}
        </Inline>
        <Text>{item.text}</Text><Text>{item.detail}</Text>
        <Inline><Text>{reasons[item.reason] ?? item.reason}</Text><Badge>{item.source_label}</Badge><Text>{new Date(item.recorded_at).toLocaleString('zh-CN')}</Text></Inline>
        <Facts items={item.actions.map(([action, date]) => ({
          label: action === 'rescued' ? '已挽回' : '已撤回挽回',
          value: new Date(date).toLocaleString('zh-CN'),
        }))} />
      </Stack></Card>
    })}
    {result && result.total > 0 && <Inline justify="between"><Text>共 {result.total} 条</Text>
      <Pager page={model.shownPage} disabled={model.list.isPlaceholderData} totalPages={pages(result.total, qualityPageSize)} jumpLabel="质检记录跳页"
        onPageChange={page => model.move({ page })} />
    </Inline>}
    {preview && <Dialog open title={`确认${actions[preview.action]}质检条目`} dismissible={!pending} onOpenChange={() => { model.preview.reset(); model.write.reset() }}
      actions={<><DecisionButton choice="cancel" disabled={pending} onClick={() => { model.preview.reset(); model.write.reset() }} />
        <DecisionButton choice="confirm" variant="primary" loading={model.write.isPending} onClick={() => model.write.mutate(preview)} /></>}>
      <Stack><Text>原质检记录会保留。</Text>
        <Text>来源：{result?.sources.find(source => source.key === preview.data.scope)?.label ?? '当前获准来源'}</Text>
        <Text>{preview.data.text}</Text><Text>{preview.data.detail}</Text><ExpressionError error={model.write.error} />
      </Stack>
    </Dialog>}
  </Stack>
}

const spaceStates = { active: '使用中', syncing: '同步中', saved: '未使用' }
const syncStates = { syncing: '正在同步表达向量', failed: '同步失败', ready: '当前补建任务已结束', empty: '尚未建立向量索引' }
const buildStates = { disabled: '构建已停用', unconfigured: '未配置向量模型', waiting_profile: '等待本机向量配置',
  pending: '等待补建', running: '正在补建', completed: '补建已完成' }
const bytesPerMiB = 1024 * 1024

export function ExpressionClusters({ openExpression }: { openExpression: (id: number) => void }) {
  const model = useExpressionClusters()
  const { active, listing, member, move } = model
  const members = member.isSuccess ? member.data : undefined
  const stale = member.error instanceof ApiError && member.error.status === 404
  return <Stack>
    <Card><Stack gap="sm">
      <Inline justify="between">
        <CardHeading level={2} title="表达方式簇" />
        <Inline gap="sm">
          <ExpressionVectors />
          <IconButton icon="refresh" label="刷新表达方式簇" disabled={model.typing} loading={model.clusters.isFetching || member.isFetching}
            onClick={() => { void model.clusters.refetch(); if (active) void member.refetch() }} />
        </Inline>
      </Inline>
      <Inline gap="sm">
        <SearchField aria-label="搜索表达方式簇" placeholder="搜索情景或说法" value={model.search} maxLength={200}
          onChange={event => move('expressionClusterSearch', event.target.value)} />
        <Checkbox label="仅看多条" checked={model.multiOnly} onCheckedChange={checked => move('expressionClusterMulti', checked ? 'true' : '')} />
      </Inline>
      {(model.typing || model.clusters.isPending) && <LoadingDots label="正在读取表达方式簇…" />}
      {!model.typing && <ExpressionError error={model.clusters.error} />}
      {listing && !listing.total_clusters && (listing.index_exists
        ? <EmptyState title="没有匹配的表达方式簇" description={model.multiOnly ? '可取消“仅看多条”。' : undefined} />
        : <EmptyState title="暂无可用表达" description="在表达列表中新增或启用表达后，这里会按情景自动分组。" />)}
    </Stack></Card>
    {listing && active && <Collection balanced directory={
      <Card><Stack gap="sm" aria-busy={model.clusters.isPlaceholderData}>
        <CardHeading title="使用情景" status={<Inline gap="xs"><Badge>{listing.total_clusters} 个簇</Badge>
          <Text role="status">{listing.sample_count} 条表达</Text></Inline>} />
        <Stack inert={model.clusters.isPlaceholderData}><CollectionList label="表达方式簇列表" key={model.page}
          readingKey={JSON.stringify(['clusters', model.page, model.multiOnly, model.search])}>
          {listing.clusters.map(cluster => <CollectionOption key={clusterKey(cluster)}
            active={model.activeKey === clusterKey(cluster)} label={cluster.situation} count={<>{cluster.size} 条</>}
            onSelect={() => move('expressionClusterSelection', clusterKey(cluster))} />)}
        </CollectionList></Stack>
        {listing.total_clusters > clusterSize && <Pager page={model.page} disabled={model.clusters.isPlaceholderData} totalPages={pages(listing.total_clusters, clusterSize)}
          jumpLabel="表达方式簇跳页" onPageChange={page => move('expressionClusterPage', String(page))} />}
      </Stack></Card>}>
      <Card><Stack gap="sm" aria-busy={model.clusters.isPlaceholderData || member.isPlaceholderData}>
        <CardHeading title={active.situation} status={<Badge>{active.size} 条说法</Badge>} />
        {member.isPending && <LoadingDots label="正在读取簇成员…" />}
        {stale ? <NoticeSurface>所选情景已变更，请刷新表达方式簇。</NoticeSurface> : <ExpressionError error={member.error} />}
        {members && <RecordList layout="entries" label="簇内表达">
          {members.data.map(item => <ListRow key={item.id} layout="entry" inert={model.clusters.isPlaceholderData || member.isPlaceholderData}>
            <Inline justify="between" wrap={false}>
              <Stack gap="xs">
                <CardHeading title={<>{item.style}</>} />
                {item.situation !== active.situation && <Text>{item.situation}</Text>}
                <Text>{item.chat_name || '全局共享'}</Text>
              </Stack>
              <IconButton icon="eye" size="sm" label={`查看表达 ${item.id}`} onClick={() => openExpression(item.id)} />
            </Inline>
          </ListRow>)}
        </RecordList>}
        {members && members.total_members > memberSize && <Pager page={model.memberPage} disabled={model.clusters.isPlaceholderData || member.isPlaceholderData} totalPages={pages(members.total_members, memberSize)}
          jumpLabel="簇成员跳页" onPageChange={page => move('expressionMemberPage', String(page))} />}
      </Stack></Card>
    </Collection>}
  </Stack>
}

function ExpressionVectors() {
  const model = useExpressionVectors()
  const spaces = model.spaces.data
  const progress = model.progress.data
  return <>
    <IconButton icon="archive" label="向量库" onClick={() => model.setOpen(true)} />
    <Dialog open={model.open} title="表达向量库" dismissible={!model.remove.isPending} onOpenChange={model.setOpen}
      actions={<IconButton icon="close" label="关闭" onClick={() => model.setOpen(false)} disabled={model.remove.isPending} />}>
      <Stack>
        <Inline justify="end"><IconButton icon="refresh" label="刷新向量库" loading={model.spaces.isFetching || model.progress.isFetching}
          onClick={() => { void model.spaces.refetch(); void model.progress.refetch() }} /></Inline>
        {spaces && <Text>{syncStates[spaces.state]}</Text>}
        {progress && <Stack gap="xs"><Inline><Badge>{buildStates[progress.status]}</Badge><Text>{progress.completed}/{progress.total}</Text><Text>{progress.percent}%</Text></Inline>
          {progress.total > 0 && <Progress aria-label="表达向量构建进度" value={progress.percent} max={100} />}
        </Stack>}
        <ExpressionError error={model.spaces.error || model.progress.error || model.remove.error} />
        {spaces?.last_error && <NoticeSurface tone="danger">{spaces.last_error}</NoticeSurface>}
        {model.spaces.isPending && <LoadingDots label="正在读取向量库…" />}
        {spaces?.items.length === 0 && <EmptyState title="暂无向量库" />}
        {spaces?.items.map(space => <Card key={space.space_id}><Stack gap="sm">
          <Inline><CardHeading title={<>{space.embedding_fingerprint.model_identifier ?? space.embedding_fingerprint.model ?? space.space_id}</>} />
            <Badge>{spaceStates[space.state]}</Badge></Inline>
          {space.embedding_fingerprint.provider && <Text>{space.embedding_fingerprint.provider}</Text>}
          {space.embedding_fingerprint.base_url && <Text>{space.embedding_fingerprint.base_url}</Text>}
          <Metrics items={[{ label: '维度', value: space.embedding_fingerprint.dimension ?? '未知' },
            { label: '表达', value: space.vector_count }, { label: 'MiB', value: (space.size_bytes / bytesPerMiB).toFixed(2) }]} />
          <Text>最后使用：{expressionDate(space.last_used_at)}</Text>
          <IconButton icon="trash" label="删除未使用的向量库" variant="danger" size="sm" disabled={!space.can_delete || model.remove.isPending}
            title={space.can_delete ? undefined : '当前向量空间不可删除'} onClick={() => model.remove.mutate(space.space_id)} />
        </Stack></Card>)}
      </Stack>
    </Dialog>
  </>
}
