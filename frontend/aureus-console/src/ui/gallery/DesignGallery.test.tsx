import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ICON_NAMES } from '../icons/registry'
import { MOTION_SLOT_NAMES, MOTION_SLOTS } from '../motion/presets'
import { DesignGallery } from './DesignGallery'

test('画廊以可达页签展示部件及禁用、出错、加载状态', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  for (const title of ['容器与面板', '操作按钮', '表单输入', '反馈与弹层', '状态与数据', '导航与页头', '布局积木']) {
    expect(markup).toContain(`<h3>${title}</h3>`)
  }
  expect(markup).toMatch(/role="tab"[^>]+aria-selected="true"[^>]*>部件<\/button>/)
  expect(markup).toMatch(/role="tab"[^>]+aria-selected="false"[^>]*>图标<\/button>/)
  expect(markup).toMatch(/role="tab"[^>]+aria-selected="false"[^>]*>动效<\/button>/)
  expect(markup).toContain('aria-invalid="true"')
  expect(markup).toMatch(/<button[^>]*disabled=""[^>]*>禁用<\/button>/)
  expect(markup).toContain('aria-busy="true"')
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

test('图标和动效样本随注册表覆盖，初始无试播', () => {
  const markup = renderToStaticMarkup(<DesignGallery />)
  for (const name of ICON_NAMES) expect(markup).toContain(`<code>${name}</code>`)
  for (const slot of MOTION_SLOT_NAMES) expect(markup).toContain(`data-motion-${slot}="${MOTION_SLOTS[slot][0]}"`)
  expect(markup.match(/aria-label="试播[^\"]+"/g)).toHaveLength(MOTION_SLOT_NAMES.length)
  expect(markup).not.toContain('ui-anim-status-pulse"')
  expect(markup).not.toContain('ui-anim-activity-blink"')
})

test('预览主题只标记样本区域，选择按钮表明当前亮暗状态', () => {
  for (const theme of ['light', 'dark'] as const) {
    const markup = renderToStaticMarkup(<DesignGallery initialTheme={theme} />)
    expect(markup).toContain(`class="ui-gallery-preview" data-ui-preview-theme="${theme}"`)
    expect(markup).toMatch(new RegExp(`aria-pressed="true"[^>]*>${theme === 'light' ? '浅色' : '深色'}<`))
  }
})
