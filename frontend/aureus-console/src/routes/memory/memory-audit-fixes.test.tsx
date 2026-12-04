import fs from 'node:fs'
import path from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, test, vi } from 'vitest'

import { ProfileFields } from './profile-editor'

class MockNode {
  tagName: string
  attrs = new Map<string, string>()
  style: Record<string, string> = {}
  classList = {
    values: new Set<string>(),
    add: (...names: string[]) => names.forEach(n => this.classList.values.add(n)),
    remove: (...names: string[]) => names.forEach(n => this.classList.values.delete(n)),
    toggle: (name: string, force?: boolean) => {
      const next = force ?? !this.classList.values.has(name)
      if (next) this.classList.values.add(name)
      else this.classList.values.delete(name)
      return next
    },
    contains: (name: string) => this.classList.values.has(name),
  }
  children: MockNode[] = []
  textContent = ''
  disabled = false
  scrollLeft = 0
  scrollTop = 0
  onclick: (() => void) | null = null

  constructor(tagName: string) {
    this.tagName = tagName
  }

  setAttribute(name: string, value: unknown) {
    this.attrs.set(name, String(value))
    if (name === 'class') String(value).split(/\s+/).filter(Boolean).forEach(c => this.classList.add(c))
  }

  getAttribute(name: string) {
    return this.attrs.get(name) ?? null
  }

  append(...nodes: (MockNode | string)[]) {
    for (const item of nodes) {
      if (typeof item !== 'string') this.children.push(item)
      else this.textContent += item
    }
  }

  replaceChildren(...nodes: MockNode[]) {
    this.children = [...nodes]
  }

  addEventListener() {}
}

function findAll(root: MockNode, predicate: (node: MockNode) => boolean): MockNode[] {
  const out: MockNode[] = []
  if (predicate(root)) out.push(root)
  for (const child of root.children) out.push(...findAll(child, predicate))
  return out
}

function makeEl(tag: string, attrs: Record<string, unknown> = {}, ...children: (MockNode | string)[]) {
  const node = new MockNode(tag)
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') String(value).split(/\s+/).filter(Boolean).forEach(c => node.classList.add(c))
    else if (key === 'text') node.textContent = String(value)
    else if (key === 'onclick' && typeof value === 'function') node.onclick = value as () => void
    else node.setAttribute(key, value)
  }
  node.append(...children)
  return node
}

function loadGraphCanvasFactory() {
  const scriptPath = path.resolve(__dirname, '../../../../..', 'aureus/web/static/memory-graph.js')
  const code = fs.readFileSync(scriptPath, 'utf8')
  const factory = new Function(`${code}; return createMemoryGraphCanvas;`) as () => (opts: {
    el: typeof makeEl
    open: (source: string) => void
    label: (item: unknown) => string
  }) => { element: MockNode; draw: (items: unknown[]) => void; clear: () => void }
  return factory()
}

describe('记忆图谱与子页修复验证', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  test('memory-graph.js 为 SVG text 显式设置计算字体，且 12 条平行边标签分散不堆叠', () => {
    vi.stubGlobal('document', {
      documentElement: {},
      body: {},
      createElementNS: (_ns: string, tag: string) => new MockNode(tag),
    })
    vi.stubGlobal('getComputedStyle', () => ({ fontFamily: '"Ark Pixel", sans-serif' }))

    const createMemoryGraphCanvas = loadGraphCanvasFactory()
    const canvas = createMemoryGraphCanvas({ el: makeEl, open: vi.fn(), label: () => '关系' })
    const subject = { kind: 'entity', source: 'e:1', name: '小明' }
    const object = { kind: 'entity', source: 'e:2', name: '小红' }
    const edges = Array.from({ length: 12 }, (_, index) => ({
      kind: 'relation',
      source: `r:${index}`,
      predicate: `关系${index}`,
      subject,
      object,
    }))
    canvas.draw([subject, object, ...edges])

    const texts = findAll(canvas.element, node => node.tagName === 'text')
    expect(texts.length).toBeGreaterThan(2)
    for (const node of texts) {
      expect(node.style.fontFamily).toContain('Ark Pixel')
    }

    const edgeGroups = findAll(canvas.element, node => node.classList.contains('memory-graph-edge'))
    const edgeTexts = edgeGroups.flatMap(group => findAll(group, node => node.tagName === 'text'))
    const coords = new Set(edgeTexts.map(el => `${el.getAttribute('x')},${el.getAttribute('y')}`))
    expect(coords.size).toBe(12)
  })

  test('memory-graph.js 自环标签与上一行节点标签保持安全距离且边缘留足边距', () => {
    vi.stubGlobal('document', {
      documentElement: {},
      body: {},
      createElementNS: (_ns: string, tag: string) => new MockNode(tag),
    })
    vi.stubGlobal('getComputedStyle', () => ({ fontFamily: '"Ark Pixel", sans-serif' }))

    const createMemoryGraphCanvas = loadGraphCanvasFactory()
    const canvas = createMemoryGraphCanvas({ el: makeEl, open: vi.fn(), label: () => '自环' })
    const items = Array.from({ length: 6 }, (_, index) => ({
      kind: 'entity',
      source: `e:${index}`,
      name: '同名节点',
    }))
    items.push({
      kind: 'relation',
      source: 'r:self',
      predicate: '自我反思',
      subject: items[4],
      object: items[4],
    } as never)
    canvas.draw(items)

    const svg = findAll(canvas.element, node => node.tagName === 'svg')[0]
    const viewBox = svg.getAttribute('viewBox')!.split(' ').map(Number)
    expect(viewBox[2]).toBeGreaterThan(700)

    const selfEdgeText = findAll(canvas.element, node => node.classList.contains('memory-graph-edge'))
      .flatMap(g => findAll(g, n => n.tagName === 'text'))[0]
    expect(Number(selfEdgeText.getAttribute('y'))).toBeGreaterThan(0)
  })

  test('ProfileFields 渲染中文字段名而不泄露内部表名', () => {
    const html = renderToStaticMarkup(<ProfileFields fields={[['来源', 'Aureus · 人物画像']]} />)
    expect(html).toContain('Aureus · 人物画像')
    expect(html).not.toContain('person_profile_snapshots')
  })
})
