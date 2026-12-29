export interface NetworkNode { id: string; name: string }
export interface NetworkEdge {
  id: string
  name: string
  label: string
  from: NetworkNode
  to: NetworkNode
}
export type NetworkItem = NetworkNode | NetworkEdge
export interface Point { x: number; y: number }
export const radius = 17
export const margin = 96
const cellWidth = 200
const cellHeight = 148

function truncate(value: string, limit: number) {
  const letters = Array.from(value)
  return letters.length > limit ? letters.slice(0, limit).join('') + '…' : value
}

/** Order connected components deterministically so page rereads keep the same layout. */
export function networkLayout(items: readonly NetworkItem[]) {
  const nodes = new Map<string, NetworkNode>()
  const groups = new Map<string, NetworkEdge[]>()
  for (const item of items) {
    if (!('from' in item)) nodes.set(item.id, item)
    else {
      for (const node of [item.from, item.to]) if (!nodes.has(node.id)) nodes.set(node.id, node)
      const pair = JSON.stringify([item.from.id, item.to.id].sort())
      if (!groups.has(pair)) groups.set(pair, [])
      groups.get(pair)!.push(item)
    }
  }
  const neighbors = new Map([...nodes.keys()].map(id => [id, new Set<string>()]))
  const edges = [...groups.values()].flatMap(group => {
    const { from, to } = group[0]
    neighbors.get(from.id)!.add(to.id)
    neighbors.get(to.id)!.add(from.id)
    return group.sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
      .map((edge, index) => ({ ...edge, caption: truncate(edge.name, 10), index, count: group.length }))
  })
  const remaining = new Set([...nodes.keys()].sort())
  const ordered = []
  for (const root of remaining) {
    const component = [root]
    remaining.delete(root)
    for (const id of component) {
      for (const next of [...neighbors.get(id)!].sort()) if (remaining.delete(next)) component.push(next)
    }
    ordered.push(...component)
  }
  const columns = Math.min(5, Math.ceil(Math.sqrt(nodes.size))) || 1
  const width = cellWidth * columns + margin * 2
  const height = cellHeight * Math.ceil(nodes.size / columns) + margin * 2
  const counts = new Map<string, number>()
  for (const { name } of nodes.values()) counts.set(name, (counts.get(name) ?? 0) + 1)
  const positions = new Map<string, Point>()
  const vertices = ordered.map((id, index) => {
    const row = Math.floor(index / columns)
    const column = row % 2 ? columns - index % columns - 1 : index % columns
    positions.set(id, { x: margin + (column + 0.5) * cellWidth, y: margin + (row + 0.5) * cellHeight })
    const name = nodes.get(id)!.name
    const suffix = counts.get(name)! > 1 ? '（' + (index + 1) + '）' : ''
    return { id, name: name + suffix, caption: truncate(name, suffix ? 8 : 10) + suffix }
  })
  return { width, height, vertices, neighbors, positions, edges }
}

type PlacedEdge = ReturnType<typeof networkLayout>['edges'][number]

/** Preserve the full drag margin for loops, and stagger labels on dense parallel arcs. */
export function edgePath({ from, to, index, count }: PlacedEdge, positions: Map<string, Point>) {
  const { x, y } = positions.get(from.id)!
  const target = positions.get(to.id)!
  if (from.id === to.id) {
    const reach = radius + 14 + 22 * index / count
    return {
      d: `M ${x - 11} ${y - 15} C ${x - reach} ${y - reach * 1.5}, ${x + reach} ${y - reach * 1.5}, ${x + 11} ${y - 17}`,
      x, y: y - reach * 1.1 - 5,
    }
  }
  const dx = target.x - x, dy = target.y - y
  const distance = Math.hypot(dx, dy) || 1
  const ux = dx / distance, uy = dy / distance
  const sign = from.id < to.id ? 1 : -1
  const spread = count > 1 ? Math.min(32, Math.max(18, 260 / count)) : 0
  const shift = sign * (index - (count - 1) / 2) * spread
  const cx = (x + target.x) / 2 - uy * shift, cy = (y + target.y) / 2 + ux * shift
  const first = Math.hypot(cx - x, cy - y) || 1
  const last = Math.hypot(cx - target.x, cy - target.y) || 1
  const startX = x + (cx - x) * radius / first, startY = y + (cy - y) * radius / first
  const endX = target.x + (cx - target.x) * (radius + 2) / last
  const endY = target.y + (cy - target.y) * (radius + 2) / last
  const d = `M ${startX} ${startY} Q ${cx} ${cy} ${endX} ${endY}`
  const t = count > 2 ? 0.5 + ((index % 3) - 1) * 0.14 : 0.5
  const inv = 1 - t
  let labelX = inv * inv * startX + 2 * inv * t * cx + t * t * endX
  let labelY = inv * inv * startY + 2 * inv * t * cy + t * t * endY
  for (const pos of positions.values()) {
    const sx = labelX - pos.x, sy = labelY - pos.y
    const separation = Math.hypot(sx, sy)
    const clearance = radius + 16
    if (separation >= clearance) continue
    if (separation > 0.1) {
      labelX = pos.x + (sx / separation) * clearance
      labelY = pos.y + (sy / separation) * clearance
    } else {
      labelX -= uy * clearance
      labelY += ux * clearance
    }
  }
  return { d, x: labelX, y: labelY - 5 }
}
