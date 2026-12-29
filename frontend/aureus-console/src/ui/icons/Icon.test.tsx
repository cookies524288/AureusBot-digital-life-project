import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { IconButton } from '../Button'
import { Icon } from './Icon'
import { getIconOverride, ICON_NAMES, ICON_PATHS, setIconOverrides, subscribeIcons } from './registry'

afterEach(() => setIconOverrides({}))

test('每个注册名称都有像素材质，默认是装饰图标', () => {
  expect(ICON_NAMES).toHaveLength(90)
  expect(new Set(Object.values(ICON_PATHS)).size).toBe(ICON_NAMES.length)
  for (const name of ICON_NAMES) {
    expect(ICON_PATHS[name], name).toMatch(/^M[0-9]/)
    const markup = renderToStaticMarkup(<Icon name={name} />)
    expect(markup).toContain('aria-hidden="true"')
    expect(markup).toContain('fill="currentColor"')
    expect(markup).toMatch(/<path d="M[^"]+"/)
  }
  expect(renderToStaticMarkup(<Icon name="settings" />)).toContain('shape-rendering="crispEdges"')
  expect(renderToStaticMarkup(<Icon name="search" label="搜索" />)).toContain('role="img" aria-label="搜索"')
})

test('覆写切换遮罩和原色图像，更新后通知订阅者并可清空', () => {
  const target = '/themes/local/search.svg'
  const observed = vi.fn(() => getIconOverride('search'))
  const unsubscribe = subscribeIcons(observed)

  setIconOverrides({ search: { src: target } })
  const mask = renderToStaticMarkup(<Icon name="search" className="test-icon" label="搜索" />)
  expect(mask).toContain('class="ui-icon test-icon" role="img" aria-label="搜索"')
  expect(mask).toContain(`background-color:currentColor;mask-image:url(&quot;${target}&quot;)`)
  expect(mask).toContain(`<img src="${target}" alt="" hidden=""`)

  setIconOverrides({ search: { src: target, mode: 'image' } })
  const image = renderToStaticMarkup(<Icon name="search" label="搜索" />)
  expect(image).toContain(`<img class="ui-icon" src="${target}" alt="搜索" style="object-fit:contain"`)
  expect(image).not.toContain('mask-image')

  unsubscribe()
  setIconOverrides({})
  expect(observed).toHaveBeenCalledTimes(2)
  expect(observed.mock.results[1].value).toEqual({ src: target, mode: 'image' })
  expect(renderToStaticMarkup(<Icon name="search" />)).toContain('<svg')
})

test('shared action buttons use theme overrides and keep the row name separate from the tooltip', () => {
  setIconOverrides({ rename: { src: '/themes/demo/rename.svg', mode: 'image' } })
  const markup = renderToStaticMarkup(<IconButton icon="rename" title="改名" label="改名：示例" loading />)
  expect(markup).toContain('src="/themes/demo/rename.svg"')
  expect(markup).toContain('data-tooltip="改名"')
  expect(markup).toContain('aria-description="改名"')
  expect(markup).not.toContain(' title=')
  expect(markup).toContain('aria-label="改名：示例"')
  expect(markup).toContain('aria-busy="true"')
  expect(markup).toContain('disabled=""')
})
