import { LoadingDots, Badge, CardHeading, Destination, Dialog, EmptyState, Facts, IconButton, Inline, ListRow,
  Progress, RecordList, RegionFeedback, Section, Stack, Text } from '../../ui'
import { useQuery } from '@tanstack/react-query'

import { coverageKeys } from '../../lib/query'
import { organLabel } from '../../lib/organ-labels'
import { runActiveRequest } from '../../lib/wait'
import { configFields, configOptions } from '../config/config-data'
import { readIndex, readTools, type IndexItem, type PlannerTool } from './organ-data'

const indexLabels = {
  expression: ['本地表达', '持久索引'], images: ['收件图片', '持久索引'],
  emoji_content: ['表情内容', '持久索引'], emoji_emotion: ['表情情绪', '持久索引'], emoji_image: ['表情图片', '持久索引'],
  emoji_sample: ['表情选择', '候选样本'], knowledge: ['长期记忆', '知识索引'], memory_semantic: ['长期记忆', '向量召回'],
  memory_rerank: ['长期记忆', '即时重排'],
}
const indexStates = { disabled: '功能未启用', no_model: '没有适用的已接管模型', unavailable: '暂时无法统计',
  on_demand: '按需调用', empty: '没有适用候选', missing: '尚未建立', partial: '部分已建立', complete: '已建立' }
const expression = 'language.recall_enabled'
export const organError = (error: unknown) => error instanceof Error ? error.message : '器官请求失败。'

export { HeartbeatFlow } from './heartbeat-workflow'

export function IndexProgressRow({ item }: { item: IndexItem }) {
  const [label, category] = indexLabels[item.kind]
  const route = item.route === null ? '' : '路线 ' + item.route
  const sample = item.kind === 'emoji_sample'
  const state = indexStates[item.state]
  const countLabel = '已建立 / 可建立'
  const focus = item.kind === 'expression' ? expression : sample ? 'heartbeat.qq_emoji_selection_enabled' : undefined
  const { data: settings } = useQuery({ ...configOptions, enabled: item.state === 'disabled' && Boolean(focus) })
  const fields = settings ? configFields(settings, true) : []
  const title = fields.find(field => field.key === focus)?.title
  const instruction = title ? `需「${title}」开启。` : ''
  return <ListRow><Stack gap="sm">
    <CardHeading title={label} level={4} status={<Badge>{category}</Badge>} />
    {route && <Text>{route}</Text>}
    {sample ? <>
      <Facts items={[{ label: '可发送', value: item.eligible }, { label: '候选上限', value: item.established ?? '未启用表情选择' }]} />
      <Text>候选上限不影响持久索引。视觉兜底可与向量排序同时使用。</Text>
    </> : <>
      {item.eligible !== null && item.established !== null && <>
        {item.eligible > 0 && <Progress segmented aria-label={[label, category, route].join(' ').trim()}
          aria-valuetext={`${countLabel}：${item.established} / ${item.eligible}`}
          value={item.established} max={item.eligible} />}
        <Facts items={[{ label: countLabel, value: `${item.established} / ${item.eligible}` }]} />
      </>}
      <Text>{state}{item.kind === 'memory_rerank' && item.state === 'on_demand' && '。语义查询返回多个候选时可调用重排模型。'}</Text>
    </>}
    {item.state === 'disabled' && focus && <Inline gap="xs">
      <Text>{!sample && '配置嵌入模型后自动建立。'}{instruction}</Text>
      <Destination to="/config" search={{ focus }}>去设置页查看</Destination>
    </Inline>}
  </Stack></ListRow>
}

export function IndexProgress({ organ, revision }: { organ: string; revision: number }) {
  const query = useQuery({ queryKey: [...coverageKeys.organs, organ, revision], staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => readIndex(organ, signal) })
  if (query.error) return <RegionFeedback operation="嵌入统计" phase="error" announcement="alert"
    message={organError(query.error)} action={{ label: '重读嵌入统计', pending: query.isFetching,
      onClick: () => void runActiveRequest(() => query.refetch()) }} />
  if (!query.data) return <LoadingDots label="正在读取嵌入统计…" />
  return query.data.items.length
    ? <RecordList label="索引项目">{query.data.items.map(item =>
      <IndexProgressRow key={`${item.kind}:${item.route}`} item={item} />)}</RecordList>
    : <EmptyState compact title="没有嵌入统计。" />
}

const plannerGroupLabels = {
  lobby: '大厅态工具', in_conversation: '通用会话工具', qq_group: 'QQ 群聊专属工具',
  qq_private: 'QQ 私聊工具', subagent: 'Subagent 工具池',
}

function PlannerToolDetails({ tool }: { tool: PlannerTool }) {
  return <ListRow><Stack gap="xs">
    <CardHeading title={tool.name} level={4} />
    <Text>{tool.description}</Text>
    {tool.name === 'query_meme' && <Text>仅在获准的 QQ 会话中查通用梗。可以直接查询，无需委派。</Text>}
    {tool.name === 'chat_lookup' && <Text>仅可查询已授权的 QQ 会话，操作受原消息、发言者身份和写入权限限制。</Text>}
    {tool.name === 'manage_session_notes' && <Text>本轮有来信且已开启会话注意事项时可用。</Text>}
    {tool.name === 'read_merged_forward' && <Text>仅可打开已授权原件中的合并转发。</Text>}
    <Facts items={Object.entries(tool.parameters.properties ?? {}).map(([name, param]) => ({
      label: tool.parameters.required?.includes(name) ? name + '（必填）' : name, value: param.description || '—',
    }))} />
  </Stack></ListRow>
}

export function PlannerToolDirectory({ data }: { data: Awaited<ReturnType<typeof readTools>> }) {
  const groups = data.planner_tool_groups?.filter(group => group.tools.length) ?? []
  if (!groups.length && !data.tools.length) return <EmptyState compact title="当前规划器没有已启用的模型。" />
  return <Stack>
    {groups.length ? groups.map(group => <Section key={group.mode} aria-label={plannerGroupLabels[group.mode]}>
      <CardHeading title={plannerGroupLabels[group.mode]} />
      {group.mode === 'subagent' && <Text>规划器可委派子代理工具池中的操作。</Text>}
      <RecordList label={plannerGroupLabels[group.mode]}>
        {group.tools.map(tool => <PlannerToolDetails key={tool.name} tool={tool} />)}
      </RecordList>
    </Section>) : <RecordList label="工具">{data.tools.map(tool => <PlannerToolDetails key={tool.name} tool={tool} />)}</RecordList>}
  </Stack>
}

export function PlannerTools({ organ, close }: { organ: string; close: () => void }) {
  const query = useQuery({ queryKey: ['organs', 'tools', organ], staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => readTools(organ, signal) })
  return <Dialog open nested size="wide" title={organLabel(organ) + ' 工具列表'} onOpenChange={close}
    headerAction={<IconButton icon="close" autoFocus label="关闭详情" onClick={close} />}>
    {query.isPending && <LoadingDots label="正在加载…" />}
    {query.error && <RegionFeedback operation="工具列表" phase="error" announcement="alert"
      message={organError(query.error)} action={{ label: '重试', pending: query.isFetching, onClick: () => void query.refetch() }} />}
    {!query.error && query.data && <PlannerToolDirectory data={query.data} />}
  </Dialog>
}
