import { useRouterState } from '@tanstack/react-router'

import { PluginContributionView } from '../../plugins/PluginViews'
import { usePluginContributions } from '../../plugins/PluginRuntime'
import { Card, DashboardPage, Destination, ResourcePage, SettingsPage, TaskPage } from '../../ui'

export default function PluginExtensionPage() {
  const pathname = useRouterState({ select: state => state.location.pathname })
  const { routes } = usePluginContributions()
  const route = routes.find(item => item.path === pathname)
  if (!route) return <TaskPage announcement="status" title="扩展未打开">
    <Destination to="/plugins">前往插件页</Destination>
  </TaskPage>

  const back = <Destination to="/plugins">返回插件页</Destination>
  const content = <Card><PluginContributionView key={`${route.pluginId}:${route.id}`} contribution={route} /></Card>
  if (route.template === 'settings') return <SettingsPage title={route.title} actions={back}>{content}</SettingsPage>
  if (route.template === 'status') return <DashboardPage title={route.title} actions={back} panel={content} />
  return <ResourcePage title={route.title} actions={back} list={content} />
}
