import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { ICON_NAMES } from '../icons/registry'
import { MOTION_SLOT_NAMES, MOTION_SLOTS } from '../motion/presets'
import { examples } from './catalog'
import { DesignGallery } from './DesignGallery'
import { TemplateExamples } from './TemplateExamples'

test('画廊以可达页签展示部件及禁用、出错、加载状态', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  for (const title of ['容器与面板', '操作按钮', '表单输入', '反馈与弹层', '回执与重试', '状态与数据', '导航与页头', '布局积木']) {
    expect(markup).toContain(`<h3>${title}</h3>`)
  }
  expect(markup).toMatch(/role="tab"[^>]+aria-selected="true"[^>]*>部件<\/button>/)
  expect(markup).toMatch(/role="tab"[^>]+aria-selected="false"[^>]*>图标<\/button>/)
  expect(markup).toMatch(/role="tab"[^>]+aria-selected="false"[^>]*>动效<\/button>/)
  expect(markup).toContain('aria-invalid="true"')
  expect(markup).toMatch(/<button[^>]*disabled=""[^>]*><span data-button-face="">禁用<\/span><\/button>/)
  expect(markup).toContain('aria-busy="true"')
})

test('独立预览自带标题，嵌入子页时复用页头标题', () => {
  expect(renderToStaticMarkup(<DesignGallery />)).toContain('>部件与动效预览</h2>')
  const embedded = renderToStaticMarkup(<DesignGallery labelledBy="gallery-title" />)
  expect(embedded).toContain('aria-labelledby="gallery-title"')
  expect(embedded).not.toContain('部件与动效预览')
})

test('面板中的通用 Markdown 示例展示任务清单、强调和表格', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  expect(markup).toMatch(/<h4[^>]*>资料整理<\/h4>/)
  expect(markup).toContain('核对<strong>文件名</strong>')
  expect(markup).toContain('aria-label="已完成"')
  expect(markup).toContain('aria-label="待完成"')
  expect(markup).toMatch(/<th\b[^>]*>用途<\/th>/)
  expect(markup).toContain('<code>notes.md</code>')
  expect(markup).toMatch(/<td\b[^>]*>笔记<\/td>/)
})

test('画廊在继承全局密度的样本中展示五个布局积木，并提供局部预览入口', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  expect(markup).toContain('>预览密度</label>')
  expect(markup).toContain('<option value="" selected="">跟随设置</option>')
  expect(markup).not.toContain('data-density')
  for (const layout of ['page-frame', 'stack', 'inline', 'grid', 'form-row']) {
    expect(markup).toContain(`class="ui-${layout}"`)
  }
})

test('首次进入不挂载隐藏分类，图标和动效分别覆盖注册表', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  expect(markup).not.toContain('ui-gallery-icons')
  expect(markup).not.toContain('ui-gallery-stage')
  expect(markup).not.toContain('aria-label="页面模板"')
  const icons = renderToStaticMarkup(<DesignGallery initialCategory="icons" />)
  expect(icons).not.toContain('ui-gallery-stage')
  expect(icons).toContain(`${ICON_NAMES.length} 个图标`)
  expect(icons).toContain('aria-label="筛选图标"')
  for (const name of ICON_NAMES) expect(icons).toContain(`<code>${name}</code>`)
  const motion = renderToStaticMarkup(<DesignGallery initialCategory="motion" />)
  expect(motion).not.toContain('ui-gallery-icons')
  expect(motion).toContain('<header class="ui-page-header"><div class="ui-page-header-main"><h1>我的书架</h1>')
  for (const slot of MOTION_SLOT_NAMES) expect(motion).toContain(`data-motion-${slot}="${MOTION_SLOTS[slot][0]}"`)
  expect(motion.match(/aria-label="试播[^"]+"/g)).toHaveLength(MOTION_SLOT_NAMES.length)
  expect(motion).not.toContain('ui-anim-status-pulse"')
  expect(motion).not.toContain('ui-anim-activity-blink"')
})

test('页面样本按需加载，通过各自的页签挂载单项任务与外壳', async () => {
  const gallery = <DesignGallery initialCategory="pages" />
  expect(renderToStaticMarkup(gallery)).toContain('正在加载页面示例…')
  await vi.dynamicImportSettled()
  const pages = renderToStaticMarkup(gallery)
  expect(pages).not.toContain('正在加载页面示例…')
  for (const title of ['单项', '外壳']) {
    expect(pages).toMatch(new RegExp(`role="tab"[^>]+aria-selected="false"[^>]*>${title}</button>`))
  }
  expect(pages).toContain('整理书签')
  expect(pages).toContain('预览导航与窗口')
  expect(pages).not.toContain('class="desktop-titlebar"')
})

test('预览主题只标记样本区域，选择按钮表明当前亮暗状态', () => {
  for (const theme of ['light', 'dark'] as const) {
    const markup = renderToStaticMarkup(<DesignGallery initialTheme={theme} />)
    expect(markup).toContain(`class="ui-gallery-preview" data-ui-preview-theme="${theme}"`)
    expect(markup).toMatch(new RegExp(`aria-pressed="true"[^>]*><span data-button-face="">${theme === 'light' ? '浅色' : '深色'}<`))
  }
})

test('每个动效独立提供完整的预设、即时模式及操作，打开时不自动试播', () => {
  const markup = renderToStaticMarkup(<DesignGallery initialCategory="motion" />)
  const samples = markup.split('<div data-card="" class="ui-card ui-gallery-group">').slice(1)
    .filter(group => group.includes('ui-gallery-stage'))
  expect(samples).toHaveLength(MOTION_SLOT_NAMES.length)
  for (const slot of MOTION_SLOT_NAMES) {
    const sample = samples.find(group => group.includes(`data-motion-${slot}=`))
    expect(sample).toBeDefined()
    const options = Array.from(sample!.matchAll(/<option value="([^"]+)"[^>]*>([^<]+)<\/option>/g))
    const values = options.map(match => match[1])
    expect(values).toEqual(MOTION_SLOTS[slot])
    expect(values).toContainEqual(expect.stringMatching(/^(instant|none)$/))
    const labels = options.map(match => match[2])
    expect(new Set(labels).size).toBe(values.length)
    for (const label of labels) expect(label).toMatch(/\p{Script=Han}/u)
    expect(sample).toMatch(/aria-label="试播[^"]+"[^>]*><span data-button-face=""><svg/)
    expect(sample).toMatch(/aria-label="停止"[^>]*disabled=""/)
    expect(sample).not.toMatch(/data-motion-(pressed|expanded|hovered)|ui-anim-(item-enter|tab-switch)/)
  }
})

test('状态样本覆盖即时校验、各阶段回执、仪表和稳定列表', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  expect(markup).toContain('>保存状态</label>')
  for (const value of ['idle', 'pending', 'success', 'error']) expect(markup).toContain(`value="${value}"`)
  expect(markup).toContain('aria-label="示例电量"')
  expect(markup).toContain('aria-label="近期动态"')
  expect(markup).toContain('aria-label="示例列表"')
  expect(markup).not.toContain('ui-anim-item-enter')
})

test('画廊展示可选择行、筛选、表单入口和有无明细的摘要', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  expect(markup).toMatch(/role="tab"[^>]+aria-selected="false"[^>]*>页面<\/button>/)
  expect(markup).toContain('role="search" aria-label="筛选主机"')
  expect(markup).toContain('仅显示已连接')
  expect(markup).toContain('aria-pressed="true" aria-label="本地主机"')
  expect(markup).toContain('aria-pressed="false" aria-label="备用主机"')
  expect(markup).toContain('aria-label="查看本地主机"')
  expect(markup).toMatch(/<button[^>]+aria-label="清除筛选"[^>]*disabled=""[^>]*><span data-button-face=""><svg/)
  expect(markup).toContain('编辑示例')
  expect(markup).toContain('>连接说明</button>')
  expect(markup).toContain('只统计已通过检查的主机。')
  expect(markup).not.toContain('当前已连接')
  expect(markup).toContain('<h3>文件同步</h3>')
  expect(markup).toContain('>已同步 6 个文件</summary>')
  expect(markup).toContain('<dt>失败</dt><dd>0</dd>')
  expect(markup).toContain('<p class="ui-text">没有待处理的任务</p>')
})

test('步骤样本展示计量口径、错误说明和可展开的原始信息', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  expect(markup).toContain('<h3>步骤与用时</h3>')
  expect(markup).toContain('排队和传输分别计时。')
  expect(markup).toContain('<dt>传输</dt><dd>2.8 秒</dd>')
  expect(markup).toMatch(/首次传输.*失败.*主机未响应.*<\/summary>.*检查主机连接。\n文件仍保存在本机。/)
  expect(markup).toMatch(/<div class="ui-stage-row" data-tone="cancelled">.*再次传输.*已取消/)
})

test('只有宿主提供示例时可选插件，未选中时不挂载', () => {
  const gallery = renderToStaticMarkup(<DesignGallery />)
  expect(gallery).toContain('>查找示例</button>')
  expect(gallery).toMatch(/aria-pressed="false"[^>]*><span data-button-face="">窄屏预览<\/span><\/button>/)
  expect(gallery).not.toContain('>插件</button>')
  expect(gallery).not.toContain('用法与来源')
  const initial = renderToStaticMarkup(<DesignGallery pluginPreview="插件示例内容" />)
  expect(initial).toContain('>插件</button>')
  expect(initial).not.toContain('插件示例内容')
  const open = renderToStaticMarkup(<DesignGallery initialCategory="plugins" pluginPreview="插件示例内容" />)
  expect(open).toContain('插件示例内容')
  expect(open).not.toMatch(/ui-gallery-(group|stage)|正在加载页面示例/)
})

test('索引中的部件与页面分组可达，选择后打开对应模板页签', () => {
  const controls = renderToStaticMarkup(<DesignGallery />)
  const groups = new Set(examples.filter(item => item.category === 'components').map(item => item.target))
  expect(controls).toContain(`${groups.size} 组部件`)
  const pages = new Map<string, string>()
  for (const { category, target, description } of examples) {
    if (category === 'components') expect(controls).toContain(`<h3>${target}</h3>`)
    if (category === 'pages') pages.set(target, description)
  }
  const all = renderToStaticMarkup(<TemplateExamples />)
  expect(renderToStaticMarkup(<DesignGallery initialCategory="pages" />)).toContain(`${pages.size} 个页面模板`)
  expect(pages.size).toBe(all.split('role="tab"').length - 1)
  for (const [page, description] of pages) {
    const markup = renderToStaticMarkup(<TemplateExamples page={page} />)
    expect(markup).toMatch(new RegExp(`role="tab"[^>]+aria-selected="true"[^>]*>${description}</button>`))
    expect(markup).toMatch(new RegExp(`id="[^"]*-panel-${page}" role="tabpanel" aria-labelledby="[^"]+" tabIndex="0"`, 'i'))
  }
})
