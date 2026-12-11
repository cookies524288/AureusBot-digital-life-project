export function activate(context) {
  const pluginId = context.pluginId
  const path = `/extensions/${pluginId}/dictionary`
  context.registerRoute({ pluginId, id: 'dictionary', path, component })
  context.registerNavItem({ pluginId, id: 'dictionary', label: '梗百科', href: path })
}

export function component({ context }) {
  const h = context.runtime.react.createElement
  return h('section', { 'aria-label': '梗百科使用说明' },
    h('h2', null, '梗百科'),
    h('p', null, '在插件详情启用并下载上游词库后，小豆可以在聊天时查询梗的用法和出处。'),
    h(context.runtime.router.Link, { to: '/plugins' }, '前往插件管理'))
}
