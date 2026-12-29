import { LoadingDots, DashboardPage, Field, IconButton, Inline, PanelOutlet, RegionFeedback, RoutePanel, Select, Stack } from '../../ui'
import { TabStrip } from '../../ui/Tabs'
import { useIsFetching, useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'
import { Outlet, useLocation, useRouter } from '@tanstack/react-router'
import { useEffect } from 'react'

import { runActiveRequest, useReadAction } from '../../lib/wait'
import { errorMessage, initialIssueFilter, issueLevels, issueNotices, issueSources, MONITOR_SAMPLE_MS,
  monitorKeys, permissionDenied, readIssues, readMonitorFeed, readMonitorOverview, readPseudoCli,
  statusFeeds, type IssueFilter, type StatusFeed } from './monitor-data'
import { FeedCard, IssueCard, OverviewCards } from './monitor-view'
import { PseudoCliPanel } from './pseudo-cli-panel'
import { MONITOR_LOGS_PATH, MONITOR_STATUS_PATH } from './paths'

function useMonitorQuery<Data>(queryKey: QueryKey, read: (signal: AbortSignal) => Promise<Data>, label: string,
  summary?: (data: Data) => string) {
  const query = useQuery({ queryKey, queryFn: ({ signal }) => read(signal),
    staleTime: MONITOR_SAMPLE_MS,
    refetchInterval: query => permissionDenied(query.state.error) ? false : MONITOR_SAMPLE_MS })
  const data = permissionDenied(query.error) ? undefined : query.data
  const retry = useReadAction(label, true, query.refetch)
  const loading = query.isPending && <LoadingDots label={'正在读取' + label + '…'} />
  const notice = <RegionFeedback compact operation={label} phase={query.error ? data ? 'stale' : 'error' : 'idle'}
    announcement={query.error ? 'alert' : 'status'}
    message={query.error ? label + '刷新失败。' + errorMessage(query.error)
      : data && summary ? summary(data) : undefined}
    action={query.error || retry.pending ? retry : undefined} />
  return { data, notice, loading, error: query.error }
}

function FeedPanel({ feed }: { feed: StatusFeed }) {
  const { data, notice, loading } = useMonitorQuery(monitorKeys.feed(feed.id), signal => readMonitorFeed(feed, signal), feed.title)
  return <FeedCard feed={feed} data={data} notice={notice} loading={loading} />
}

export function StatusPanel() {
  const overview = useMonitorQuery(monitorKeys.status, readMonitorOverview, '运行状态')
  const pseudo = useMonitorQuery(monitorKeys.pseudoCli, readPseudoCli, '伪 CLI 视野')
  return <RoutePanel id="monitor-status-panel" labelledBy="monitor-status-tab">
    <Stack>
      <PseudoCliPanel snapshot={pseudo.data} feedback={pseudo.error ? pseudo.notice : null} loading={pseudo.loading} />
      <OverviewCards overview={overview.data} feedback={overview.notice} loading={overview.loading}>
        {statusFeeds.map(feed => <FeedPanel key={feed.id} feed={feed} />)}
      </OverviewCards>
    </Stack>
  </RoutePanel>
}

export function LogsPanel() {
  const client = useQueryClient()
  const { data: filter } = useQuery({ queryKey: monitorKeys.filter, queryFn: () => initialIssueFilter,
    enabled: false, initialData: initialIssueFilter, gcTime: Infinity })
  const { data, notice, error, loading } = useMonitorQuery(monitorKeys.logs(filter),
    signal => readIssues(filter, signal), '日志', issueNotices)
  useEffect(() => {
    if (permissionDenied(error)) client.removeQueries({ queryKey: monitorKeys.issues, type: 'inactive' })
  }, [client, error])
  const update = (patch: Partial<IssueFilter>) => client.setQueryData(monitorKeys.filter, { ...filter, ...patch })
  return <RoutePanel id="monitor-logs-panel" labelledBy="monitor-logs-tab">
    <Stack>
      <Inline align="end" gap="sm">
        <Field label="时间范围"><Select size="sm" value={filter.hours}
          options={[{ value: '1', label: '1 小时' }, { value: '24', label: '24 小时' }, { value: '168', label: '7 天' }]}
          onChange={event => update({ hours: Number(event.target.value) as IssueFilter['hours'] })} /></Field>
        <Field label="级别"><Select size="sm" value={filter.level}
          options={[{ value: '', label: '全部' }, ...Object.entries(issueLevels).map(([value, label]) => ({ value, label }))]}
          onChange={event => update({ level: event.target.value as IssueFilter['level'] })} /></Field>
        <Field label="来源"><Select size="sm" value={filter.source}
          options={[{ value: '', label: '全部' }, ...Object.entries(issueSources).map(([value, label]) => ({ value, label }))]}
          onChange={event => update({ source: event.target.value as IssueFilter['source'] })} /></Field>
      </Inline>
      {loading || notice}
      {data && data.items.map(issue => <IssueCard key={issue.key} issue={issue} />)}
    </Stack>
  </RoutePanel>
}

const monitorTabs = [['status', '状态', MONITOR_STATUS_PATH], ['logs', '日志', MONITOR_LOGS_PATH]] as const

export default function MonitorPage() {
  const client = useQueryClient()
  const pathname = useLocation({ select: location => location.pathname })
  const router = useRouter()
  const logs = pathname === MONITOR_LOGS_PATH
  const view = logs ? 'logs' : 'status'
  const statusFetching = useIsFetching({ queryKey: monitorKeys.status }) > 0
  const pseudoCliFetching = useIsFetching({ queryKey: monitorKeys.pseudoCli }) > 0
  const issuesFetching = useIsFetching({ queryKey: monitorKeys.issues }) > 0
  function refresh() {
    return runActiveRequest(async () => {
      if (logs) return client.refetchQueries({ queryKey: monitorKeys.issues, type: 'active' })
      await Promise.all([
        client.refetchQueries({ queryKey: monitorKeys.status }),
        client.refetchQueries({ queryKey: monitorKeys.pseudoCli }),
      ])
    })
  }
  return <DashboardPage title="观察" headingId="monitor-heading"
    actions={<IconButton icon="refresh" label={logs ? '刷新日志' : '刷新状态'}
      disabled={logs ? issuesFetching : statusFetching || pseudoCliFetching} onClick={() => void refresh()} />}
    tools={<TabStrip label="观察视图" current={view}
      items={monitorTabs.map(([id, label]) => ({ id, label }))}
      tabId={id => `monitor-${id}-tab`} panelId={id => `monitor-${id}-panel`}
      select={id => {
        const target = monitorTabs.find(([key]) => key === id)
        if (target && id !== view) void router.navigate({ href: target[2] })
      }} />}
    panel={<PanelOutlet><Outlet /></PanelOutlet>} />
}
