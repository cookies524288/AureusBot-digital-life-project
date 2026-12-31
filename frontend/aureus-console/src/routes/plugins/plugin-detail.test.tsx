import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { createConsoleQueryClient } from '../../lib/query'
import type { LocalPluginPackage } from '../../plugins/plugin-manifest'
import { PackageActions } from './marketplace'
import { PluginDetail } from './plugin-detail'
import { useSnowLuma } from './snowluma'

const sample: LocalPluginPackage = {
  manifest: {
    id: 'demo-card', name: '示例插件', version: '1.0.0', apiVersion: '1', compatibility: { aureus: '>=0.0.1 <0.1.0' },
    ui: { entry: 'entry.json', host: 'declarative', permissions: ['console.read'] },
    category: '阅读', summary: '整理书签', author: '示例作者', license: 'MIT', repository: 'https://github.com/example/demo',
  },
  source: 'user', packageSha256: 'b'.repeat(64), compatible: true, trusted: true, enabled: true,
  packageChanged: false, uiCompatible: true, uiError: null, backendPermissions: [],
  readme: '第一行\n<img src="https://example.org/image" />',
}

function render(plugin: LocalPluginPackage | null, initialTab: 'settings' | 'detail' = 'detail', active = false) {
  const client = createConsoleQueryClient()
  function Page() {
    return <PluginDetail plugin={plugin} snow={useSnowLuma(!plugin, 'localhost')} initialTab={initialTab}
      active={active} onBack={() => {}}
      actions={plugin && <PackageActions detail plugin={plugin} active={active} onAction={() => {}} />} />
  }
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><Page /></QueryClientProvider>)
  client.clear()
  return html
}

test('详情显示真实权限、摘要、纯文本说明和一个仓库入口，市场反馈留空', () => {
  const markup = render(sample)
  for (const text of ['返回已安装', '扩展界面未打开', '后台任务仍可运行', '界面权限', 'console.read', '无后端能力',
    '卸载', sample.packageSha256, '示例作者', '阅读', '整理书签', 'MIT', 'README', '第一行\n&lt;img', '市场反馈']) {
    expect(markup).toContain(text)
  }
  expect(markup).not.toMatch(/<img|评分|点赞|评论/)
  expect(markup.match(/href=/g)).toHaveLength(1)
  expect(markup).toContain('href="https://github.com/example/demo" target="_blank" rel="noopener noreferrer"')
  const active = render(sample, 'detail', true)
  expect(active).toContain('保留信任和启用状态')
  expect(active).toContain('aria-label="关闭扩展"')
})

test('详情不显示无效链接和不可读取的说明，内置插件无操作时不占空行', () => {
  const markup = render({
    ...sample, source: 'builtin', uiCompatible: false, uiError: '界面不兼容', readmeError: '说明文件过长',
    manifest: { ...sample.manifest, repository: 'https://github.com.example.org/example/demo' },
  })
  expect(markup).toContain('界面不兼容')
  expect(markup).toContain('说明文件过长')
  expect(markup).not.toMatch(/href=|第一行|role="group"|卸载/)
  expect(render({ ...sample, readme: null })).toContain('插件未提供 README')
})

test('未信任包在设置与详情都先列出整包摘要和权限，保留确认操作', () => {
  const pending = { ...sample, trusted: false, enabled: false, backendPermissions: ['model', 'other'] }
  for (const tab of ['settings', 'detail'] as const) {
    const html = render(pending, tab)
    expect(html).toContain('尚未信任')
    expect(html).toContain(sample.packageSha256)
    expect(html).toContain('调用模型，可能产生费用（model）')
    expect(html).toContain('未识别权限（other）')
    expect(html).not.toContain('无后端能力')
    expect(html.indexOf('确认并启用')).toBeGreaterThan(html.indexOf('未识别权限'))
    expect(html.includes('第一行')).toBe(tab === 'detail')
  }
})

test('纯界面插件在标准设置行显示开关，启用或停用时均不提示后台任务', () => {
  for (const enabled of [true, false]) {
    const plugin = { ...sample, backendState: 'none' as const, enabled }
    const html = render(plugin, 'settings')
    expect(html).toContain('启用插件')
    expect(html).toContain('role="switch"')
    expect(html).not.toContain('后台任务')
    expect(render(plugin)).not.toContain('后台任务')
  }
})

test('词库只挂载于内置梗百科的设置页，适配器共用子页且无卸载操作', () => {
  const wiki = { ...sample, source: 'builtin' as const, manifest: { ...sample.manifest, id: 'meme-wiki' } }
  expect(render(wiki, 'settings')).toContain('上游梗词库')
  expect(render(wiki)).not.toContain('上游梗词库')
  expect(render({ ...wiki, source: 'user' }, 'settings')).not.toContain('上游梗词库')
  const settings = render(null, 'settings')
  expect(settings).toContain('aria-label="启用 SnowLuma"')
  expect(settings).not.toMatch(/卸载|README/)
  const details = render(null)
  expect(details).toContain('适配器')
  expect(details).toContain('打开 GitHub 仓库')
  expect(details).not.toMatch(/卸载|role="switch"/)
})
