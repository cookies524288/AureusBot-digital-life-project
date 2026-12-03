import { Link, useRouterState } from '@tanstack/react-router'

import { PluginContributionView, usePluginContributions } from '../../plugins/PluginRuntime'

export default function PluginExtensionPage() {
  const pathname = useRouterState({ select: state => state.location.pathname })
  const route = usePluginContributions().routes.find(item => item.path === pathname)
  if (route) return <PluginContributionView key={`${route.pluginId}:${route.id}`} pluginId={route.pluginId} component={route.component} />
  return <section className="console-page-card" role="status">
    <h1>扩展未打开</h1>
    <Link to="/plugins">前往插件页</Link>
  </section>
}
