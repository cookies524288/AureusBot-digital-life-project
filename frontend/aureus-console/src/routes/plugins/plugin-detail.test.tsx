import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { createConsoleQueryClient } from '../../lib/query'
import { emptySnapshot } from '../../plugins/PluginManager'
import * as runtime from '../../plugins/PluginRuntime'
import type { LocalPluginPackage } from '../../plugins/plugin-manifest'
import { PackageActions } from './marketplace'
import { PluginDetail } from './plugin-detail'
import { readmeResources } from './readme-resources'
import { useSnowLuma } from './snowluma'

const sample: LocalPluginPackage = {
  manifest: {
    id: 'demo-card', name: '示例插件', version: '1.0.0', apiVersion: '1', compatibility: { aureus: '>=0.0.1 <0.1.0' },
    ui: { entry: 'entry.json', host: 'declarative', permissions: ['console.read'] },
    category: '阅读', summary: '整理书签', author: '示例作者', license: 'MIT', repository: 'https://github.com/example/demo',
  },
  source: 'user', packageSha256: 'b'.repeat(64), compatible: true, trusted: true, enabled: true,
  packageChanged: false, uiCompatible: true, uiError: null, backendPermissions: [],
  readme: '# 第一行\n\n<img src="https://example.org/image" />',
}

function render(plugin: LocalPluginPackage | null, initialTab: 'settings' | 'detail' = 'detail') {
  const client = createConsoleQueryClient()
  function Page() {
    return <PluginDetail plugin={plugin} snow={useSnowLuma(!plugin, 'localhost')} initialTab={initialTab}
      onBack={() => {}}
      actions={plugin && <PackageActions detail plugin={plugin} onAction={() => {}} />} />
  }
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><Page /></QueryClientProvider>)
  client.clear()
  return html
}

test('详情显示真实权限、摘要、排版后的说明和一个仓库入口，市场反馈留空', () => {
  const markup = render(sample)
  for (const text of ['返回已安装', '界面权限', 'console.read', '无后端能力',
    '卸载', sample.packageSha256, '示例作者', '阅读', '整理书签', 'MIT', 'README', '第一行</h4>', '&lt;img', '市场反馈']) {
    expect(markup).toContain(text)
  }
  expect(markup).not.toMatch(/<img|评分|点赞|评论/)
  expect(markup.match(/href=/g)).toHaveLength(1)
  expect(markup).toContain('href="https://github.com/example/demo" target="_blank" rel="noopener noreferrer"')
  expect(markup).not.toMatch(/打开扩展|关闭扩展/)
  expect(render(sample, 'settings')).not.toMatch(/打开扩展|关闭扩展/)
})

test('只有对应插件启用且可信时，设置页才内嵌声明内容', () => {
  const pluginId = sample.manifest.id
  const sections = [{ type: 'text' as const, text: '书签内容' }]
  const contributions = vi.spyOn(runtime, 'usePluginContributions').mockReturnValue({
    ...emptySnapshot, active: [sample],
    routes: [{ pluginId, id: 'books', title: '书签页面', path: '/extensions/demo-card', template: 'resource',
      sections: [{ type: 'text', text: '页面正文' }] }],
    panels: [{ pluginId, id: 'panel', title: '书签面板', slot: 'plugins', sections }],
    commands: [{ pluginId, id: 'home', label: '查看书签', action: { kind: 'open_route', route: 'books' } }],
    settings: [{ pluginId: 'other', id: 'other', label: '其他插件设置', sections }],
  })
  try {
    const html = render(sample, 'settings')
    for (const title of ['书签面板', '书签页面', '插件命令']) expect(html).toContain(`<span>${title}</span>`)
    expect(html).toMatch(/<section [^>]*aria-label="书签面板"[^>]*>.*书签内容/)
    expect(html).not.toMatch(/页面正文|查看书签|其他插件设置|href="\/extensions\//)
    expect(render(sample)).not.toContain('书签内容')
    for (const change of [{ enabled: false }, { trusted: false }, { packageChanged: true }]) {
      expect(render({ ...sample, ...change }, 'settings')).not.toContain('书签内容')
    }
  } finally {
    contributions.mockRestore()
  }
})

test('只有命令时在插件命令分区显示当前插件的操作按钮', () => {
  const pluginId = sample.manifest.id
  const contributions = vi.spyOn(runtime, 'usePluginContributions').mockReturnValue({
    ...emptySnapshot, active: [sample],
    commands: [
      { pluginId, id: 'home', label: '查看书签', action: { kind: 'open_plugins' } },
      { pluginId: 'other', id: 'home', label: '其他插件命令', action: { kind: 'open_plugins' } },
    ],
  })
  try {
    const html = render(sample, 'settings')
    expect(html).toMatch(/<section [^>]*aria-label="插件命令"[^>]*>.*<button[^>]*><span[^>]*>查看书签<\/span><\/button>/)
    expect(html).not.toContain('其他插件命令')
    expect(render(sample)).not.toContain('查看书签')
  } finally {
    contributions.mockRestore()
  }
})

test('README 保留 Markdown 的语义结构，代码中的标签仍是文本', () => {
  const readme = [
    '## 步骤', '使用 **书签** 和 *标签*。', '> 请先阅读', '- 一级\n- 二级', '3. 打开\n4. 关闭',
    '行内 `demo`', '```html\n<b>示例</b>\n```', '| 名称 | 类型 |\n| --- | --- |\n| 书名 | 文本 |',
  ].join('\n\n')
  const markup = render({ ...sample, readme })
  expect(markup).toMatch(/<ul>\s*<li>一级<\/li>/)
  expect(markup).toMatch(/<ol start="3">\s*<li>打开<\/li>/)
  expect(markup).toMatch(/<pre\b[^>]*><code\b[^>]*>&lt;b&gt;示例&lt;\/b&gt;\s*<\/code>/)
  for (const tag of ['步骤</h5>', '<p>使用 <strong>书签</strong> 和 <em>标签</em>。', '<blockquote>',
    '请先阅读', '<code>demo</code>', '<table>', '<th scope="col">名称</th>', '<td>文本</td>']) {
    expect(markup).toContain(tag)
  }
})

test('README 支持网页、自动链接与延迟加载网络图片，原始 HTML 不产生可执行节点', () => {
  const readme = [
    '[另一个仓库](https://github.com/example/second)', '![封面说明](https://readme.invalid/image.png)',
    '<script>示例</script>', '<a href="/plugins">原始链接</a>', 'http://example.org/guide',
  ].join('\n\n')
  const markup = render({ ...sample, readme })
  for (const text of ['另一个仓库', '封面说明', '&lt;script&gt;示例&lt;/script&gt;', '&lt;a href=']) {
    expect(markup).toContain(text)
  }
  expect(markup).not.toMatch(/<script|<link\b|<iframe/)
  expect(markup.match(/<a\b/g)).toHaveLength(3)
  expect(markup).toContain('href="https://github.com/example/demo"')
  expect(markup).toContain('href="https://github.com/example/second" target="_blank" rel="noopener noreferrer"')
  expect(markup).toContain('href="http://example.org/guide" target="_blank" rel="noopener noreferrer"')
  expect(markup).toContain('src="https://readme.invalid/image.png"')
  expect(markup).toContain('loading="lazy"')
  expect(markup).toMatch(/referrerPolicy="no-referrer"/i)
})

test('相对图片仅绑定本包的来源、摘要和文件名，文档按已校验的仓库解析', () => {
  const readme = '[文档](./doc/guide.md#read) ![封面](./images/封面%201.png?v=2#show)'
  const markup = render({ ...sample, readme })
  expect(markup).toContain('href="https://github.com/example/demo/blob/HEAD/doc/guide.md#read"')
  expect(markup).toContain('src="/api/plugins/demo-card/readme-image?source=user&amp;package_sha256='
    + sample.packageSha256 + '&amp;path=images%2F%E5%B0%81%E9%9D%A2+1.png"')
  const builtin = render({ ...sample, readme, manifest: { ...sample.manifest, repository: undefined },
    source: 'builtin', packageSha256: 'a'.repeat(64) })
  expect(builtin).not.toContain('href=')
  expect(builtin).toContain('source=builtin&amp;package_sha256=' + 'a'.repeat(64))
})

test('目录项只查当前文档标题，不向仓库请求无效片段，其他文档和网页仍在外部打开', () => {
  const readme = [
    '[前言](#说明) [返回](README.md#说明) [重名](./README.md#%E8%AF%B4%E6%98%8E-1)',
    '[找不到](README.md#控制台) [错误编码](./README.md#%FF) [双编码](README.md#%25E8%25AF%25B4%25E6%2598%258E)',
    '[站点](https://example.org/a#说明)',
    '[文档](doc/README.md#说明)', '## 说明', '### 说明',
  ].join('\n\n')
  const withoutRepo = render({ ...sample, manifest: { ...sample.manifest, repository: undefined }, readme })
  for (const markup of [withoutRepo, render({ ...sample, readme })]) {
    expect(markup.match(/<a href="#[^"]*"/g)).toHaveLength(3)
    expect(markup).toContain('找不到 错误编码 双编码')
    expect(markup).toContain('href="https://example.org/a#%E8%AF%B4%E6%98%8E" target="_blank"')
    expect(markup).not.toContain('blob/HEAD/README.md')
  }
  expect(withoutRepo).not.toContain('github.com')
  expect(render({ ...sample, readme })).toContain('href="https://github.com/example/demo/blob/HEAD/doc/README.md#%E8%AF%B4%E6%98%8E"')
})

test('危险协议、凭据、绝对路径与目录逃逸不能成为文档链接或图片', () => {
  const resources = readmeResources(sample)
  for (const raw of ['data:text/html,test', 'file:///a', 'javascript:alert(1)', 'https://user@example.org/x',
    '//example.org', '/etc/x', '../a', 'a/%2e%2e/b', '%252e%252e/b', 'C:/x', 'a\\b', 'foo%2fbar',
    'x%00y', 'x%C2%80y', 'malformed%zz', 'a//b', 'a/./b', 'http://']) {
    expect(resources.image(raw), raw).toBeUndefined()
    expect(resources.link(raw), raw).toBeUndefined()
  }
})

test('自动加载的图片排除控制台、内网和回环地址，用户仍能主动打开网页', () => {
  vi.stubGlobal('location', new URL('https://console.example.org/'))
  try {
    const resources = readmeResources(sample)
    for (const host of ['console.example.org', 'console.example.org.:81', 'localhost.', 'test.localhost',
      'router', 'printer.local', '0.0.0.0', '127.1', '2130706433', '0x7f000001', '169.254.1.2', '192.168.1.1',
      '10.0.0.1', '172.17.5.1', '100.64.1.2', '[::1]', '[fd00::1]', '[fe80::1]', '[::ffff:127.0.0.1]']) {
      expect(resources.image('https://' + host + '/image.png'), host).toBeUndefined()
    }
    expect(resources.link('http://127.0.0.1/guide')).toBe('http://127.0.0.1/guide')
    expect(resources.image('https://images.example.org/a')).toBe('https://images.example.org/a')
  } finally {
    vi.unstubAllGlobals()
  }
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
