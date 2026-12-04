import type { PluginContext, PluginModule } from './plugin-types'

function ReadonlyExampleCard({ context }: { readonly context: PluginContext }) {
  return <section aria-label="可信插件示例" data-plugin-id={context.pluginId}>
    <h2>可信插件示例</h2>
    <p>这是内置演示的合成数据卡片，不读取账户、聊天或本机文件。</p>
    <p>当前语言：{context.i18n.locale}；主题：{context.theme.mode}</p>
  </section>
}

export const readonlyExamplePlugin: PluginModule = {
  activate(context) {
    context.registerNavItem({
      pluginId: context.pluginId,
      id: 'example',
      label: '示例扩展',
      href: '/extensions/readonly-example',
    })
    context.registerPanel({
      pluginId: context.pluginId,
      id: 'synthetic-card',
      slot: 'overview.cards',
      component: ReadonlyExampleCard,
    })
  },
  component: ReadonlyExampleCard,
}
