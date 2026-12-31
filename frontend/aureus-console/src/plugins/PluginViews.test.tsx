import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { parseDescription } from './description'
import { PluginContributionView } from './PluginViews'

test('the same host sections escape literal markup in all three surfaces', () => {
  const sections = [
    { type: 'text', text: '<svg onload="test" />' },
    { type: 'facts', title: '进度', items: [{ label: '状态', value: '<b>test</b>' }] },
  ]
  const views = parseDescription({ schemaVersion: 1,
    routes: [{ id: 'example', path: '/extensions/demo', title: '示例', template: 'resource', sections }],
    panels: [{ id: 'panel', slot: 'plugins', title: '示例', sections }],
    settings: [{ id: 'settings', label: '示例', sections }],
  }, 'demo', [])
  for (const item of [views.routes[0], views.panels[0], views.settings[0]]) {
    const html = renderToStaticMarkup(<PluginContributionView contribution={item} onBack={() => {}} />)
    expect(html).toContain('ui-facts')
    expect(html).toContain('&lt;svg')
    expect(html).toContain('&lt;b&gt;test&lt;/b&gt;')
    expect(html).not.toContain('<svg')
  }
})
