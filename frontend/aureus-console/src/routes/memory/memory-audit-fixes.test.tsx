import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, test, vi } from 'vitest'

import { Network } from '../../ui/Network'
import { edgePath, margin, networkLayout, radius, type NetworkItem } from '../../ui/network-layout'
import { ProfileEditor, ProfileFields } from './profile-editor'

describe('记忆图谱与子页修复验证', () => {
  test('SVG 使用页面字体，12 条平行边各有独立弧线和标签位置', () => {
    const from = { id: 'a', name: '小明' }, to = { id: 'b', name: '小红' }
    const items = Array.from({ length: 12 }, (_, index) => ({
      id: 'r' + index, name: '关系' + index, from, to, label: '合成关系 ' + index,
    }))
    const markup = renderToStaticMarkup(<Network label="关系图" items={items} onOpen={vi.fn()} />)
    expect(markup.match(/<text\b/g)).toHaveLength(14)
    expect(markup).not.toContain('font-family')
    const layout = networkLayout(items)
    const paths = layout.edges.map(edge => edgePath(edge, layout.positions))
    expect(new Set(paths.map(path => path.d)).size).toBe(12)
    expect(new Set(paths.map(path => path.x + ',' + path.y)).size).toBe(12)
    for (const path of paths) {
      expect(Number.isFinite(path.x + path.y)).toBe(true)
      expect(path.y).toBeGreaterThan(0)
      expect(path.y).toBeLessThan(layout.height)
    }
  })

  test('同名实体独立编号，自环与上一行节点文字和画布边缘保持间隔', () => {
    const nodes = Array.from({ length: 6 }, (_, index) => ({ id: 'e:' + index, name: '同名节点' }))
    const items: NetworkItem[] = [...nodes,
      { id: 'loop', from: nodes[4], to: nodes[4], name: '联系', label: '自环' }]
    const { positions, width, edges, vertices } = networkLayout(items)
    expect(width).toBeGreaterThan(700)
    expect(new Set(vertices.map(node => node.caption)).size).toBe(6)
    const loop = edgePath(edges[0], positions)
    expect(loop.d).toContain(' C ')
    expect(loop.x).toEqual(positions.get('e:1')?.x)
    expect(loop.y - positions.get('e:1')!.y - radius - 16).toBeGreaterThan(22)
    positions.set('e:4', { x: margin, y: margin })
    expect(edgePath(edges[0], positions).y).toBeGreaterThan(16)
  })

  test('ProfileFields 渲染中文字段名而不泄露内部表名', () => {
    const html = renderToStaticMarkup(<ProfileFields fields={[['来源', 'Aureus · 人物画像']]} />)
    expect(html).toContain('Aureus · 人物画像')
    expect(html).not.toContain('person_profile_snapshots')
  })

  test.each([true, false])('画像详情只在授权时提供检修入口，编辑权限为 %s', canEdit => {
    const html = renderToStaticMarkup(<ProfileEditor item={{
      entry_type: 'profile', id: 1, person_id: 1, name: '合成人物', pending_reason: null, can_edit_aliases: canEdit,
      record: { instance: 'synthetic', kind: 'person_profile_snapshots', source_key: 'snapshot' },
    }} close={vi.fn()} changed={vi.fn()} />)
    expect(html.includes('aria-label="检修画像"')).toBe(canEdit)
    expect(html.match(/<button\b/g)).toHaveLength(canEdit ? 2 : 1)
    expect(html).toContain('aria-label="关闭编辑"')
    expect(html).not.toContain('ui-dialog-actions')
  })
})
