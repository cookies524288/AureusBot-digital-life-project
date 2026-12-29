import { useCallback, useId, useLayoutEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react'

import { Button, IconButton } from './Button'
import { CardHeading } from './Composites'
import { Disclosure } from './Disclosure'
import { Inline } from './Inline'
import { Panel } from './Panel'
import { FlowEdge, TileFace, useTileTracking } from './Tile'
import './flow-board.css'

type Point = readonly [number, number]
type NodeId = string | null
type Connection = 'call' | 'return' | 'relay'
interface NodeInfo { label: string; detail: string; tone?: 'ok' | 'warn' | 'danger' }
export interface FlowBoardProps {
  title: string
  label: string
  nodes: readonly (NodeInfo & { id: string })[]
  edges: readonly { source: NodeId; target: NodeId; kind: Connection; label: string }[]
  core: NodeInfo
  legend: Record<Connection, string>
  layoutKey?: string
  onOpen: (id: string) => void
  actions?: ReactNode
  help?: string
}

const clamp = (value: number, minimum = 0, maximum = 1) => Math.max(minimum, Math.min(maximum, value))
const keyboard: Record<string, Point> = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }

// On narrow boards split the default rows above and below the core. Persisted
// coordinates still use the full board, including the space beside the core.
function defaultRow(row: number, rows: number, gap: number) {
  const inset = .08
  if (!gap) return rows === 1 ? .5 : inset + row / (rows - 1) * (1 - 2 * inset)
  const upper = Math.ceil(rows / 2)
  if (row < upper) return upper === 1 ? inset : inset + row / (upper - 1) * (.5 - gap - inset)
  const lower = rows - upper
  return lower === 1 ? 1 - inset : .5 + gap + (row - upper) / (lower - 1) * (.5 - gap - inset)
}

function readLayout(key: string) {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(key) ?? '[]')
    return new Map<NodeId, Point>(Array.isArray(stored) ? stored.filter(entry => Array.isArray(entry) &&
      (entry[0] === null || typeof entry[0] === 'string') && Array.isArray(entry[1]) && entry[1].length === 2 && entry[1].every(Number.isFinite)) : [])
  } catch { return new Map<NodeId, Point>() }
}

export function flowCable(start: Point, end: Point, source: Point, target: Point, relay: boolean,
  core: { center: Point; radius: Point }, self: boolean, stageMidpoint: number) {
  const values = [...start, ...end, ...source, ...target, ...core.center, ...core.radius, stageMidpoint]
  if (!values.every(Number.isFinite) || stageMidpoint <= 0) return ''
  const [startX, startY] = start
  if (self) {
    const side = startX > stageMidpoint ? -1 : 1
    const x = startX + side * source[0]
    return `M ${x} ${startY - 5} C ${x + side * 42} ${startY - 32} ${x + side * 45} ${startY + 34} ${x} ${startY + 5}`
  }
  const dx = end[0] - startX, dy = end[1] - startY
  const length = Math.hypot(dx, dy)
  const ux = length ? dx / length : 1, uy = length ? dy / length : 0
  const socket = (center: Point, radius: Point, direction: number, offset: number): Point => {
    const corner = 7
    if (Math.abs(ux) * radius[1] >= Math.abs(uy) * radius[0]) {
      const side = direction * Math.sign(ux)
      const limit = Math.max(0, radius[1] - corner - offset)
      const along = Math.abs(ux) > Number.EPSILON ? clamp(side * radius[0] * uy / ux, -limit, limit) : 0
      return [center[0] + side * radius[0], center[1] + along + Math.sign(ux) * offset]
    }
    const side = direction * Math.sign(uy)
    const limit = Math.max(0, radius[0] - corner - offset)
    const along = Math.abs(uy) > Number.EPSILON ? clamp(side * radius[1] * ux / uy, -limit, limit) : 0
    return [center[0] + along - Math.sign(uy) * offset, center[1] + side * radius[1]]
  }
  const offset = relay ? 3.5 : 5
  const [x1, y1] = socket(start, source, 1, offset)
  const [x2, y2] = socket(end, target, -1, offset)
  const sag = Math.min(39, Math.hypot(x2 - x1, y2 - y1) * .11)
  let bow = relay ? 14 : 5
  const along = (core.center[0] - startX) * ux + (core.center[1] - startY) * uy
  const across = (core.center[1] - startY) * ux - (core.center[0] - startX) * uy
  const clearance = Math.abs(uy) * core.radius[0] + Math.abs(ux) * core.radius[1]
  if (relay && along > 0 && along < length && Math.abs(across) < clearance + 12) {
    bow = (across < 0 ? 1 : -1) * (clearance + 45)
  }
  const cx = (x2 - x1) / 3, cy = (y2 - y1) / 3
  return `M ${x1} ${y1} C ${x1 + cx - uy * bow} ${y1 + cy + sag + ux * bow} ${x2 - cx - uy * bow} ${y2 - cy + sag + ux * bow} ${x2} ${y2}`
}

const columnInset = .13
const stagePadY = 24

/** Reserve enough space for two labels and change only the initial arrangement, never saved positions. */
export function flowGrid(width: number, count: number) {
  const mobileNodes = width <= 640
  const tileWidth = Math.min(width, mobileNodes ? 112 : 148, Math.max(86, width * .32))
  const coreWidth = Math.min(width, mobileNodes ? 76 : 92)
  const nodeHeight = mobileNodes ? 68 : 76
  const stagePadX = Math.min(28, (width - tileWidth) / 2)
  const nearEdge = stagePadX + columnInset * (width - stagePadX * 2 - tileWidth) + tileWidth
  const clearance = 8
  const columns = 2 * nearEdge + clearance > width ? 1 : 2
  const rows = Math.ceil(count / columns)
  const height = Math.max(410, rows * 152 + 88)
  const gap = nearEdge + clearance > (width - coreWidth) / 2
    ? ((coreWidth + nodeHeight) / 2 + clearance) / (height - stagePadY * 2 - nodeHeight) : 0
  return { tileWidth, coreWidth, nodeHeight, stagePadX, columns, rows, height, gap }
}

export function FlowBoard({ nodes, edges, core, legend, layoutKey, onOpen, title, label, actions, help }: FlowBoardProps) {
  const [positions, setPositions] = useState(() => layoutKey ? readLayout(layoutKey) : new Map<NodeId, Point>())
  const [width, setWidth] = useState(0)
  const [active, setActive] = useState<NodeId>()
  const [dragging, setDragging] = useState<NodeId>()
  const board = useRef<HTMLDivElement>(null)
  useTileTracking(board)
  const stage = useRef<HTMLDivElement>(null)
  const routes = useRef<HTMLDetailsElement>(null)
  const markerId = useId()
  const drag = useRef<{ id: NodeId; pointer: number; start: Point; origin: Point; next: Point; moved: boolean }>(undefined)
  const suppressClick = useRef(false)
  const { tileWidth, coreWidth, nodeHeight, stagePadX, columns, rows, height, gap } = flowGrid(width, nodes.length)
  const coreHeight = coreWidth
  const dimensions = useCallback((id: NodeId): Point => id === null ? [coreWidth, coreHeight] : [tileWidth, nodeHeight], [coreHeight, coreWidth, nodeHeight, tileWidth])
  const known = useMemo(() => new Map<NodeId, NodeInfo>([[null, core], ...nodes.map(node => [node.id, node] as const)]), [core, nodes])
  const links = useMemo(() => edges.filter(edge => known.has(edge.source) && known.has(edge.target)), [edges, known])
  const home = useMemo(() => new Map<NodeId, Point>([[null, [.5, .5]], ...nodes.map((node, index): [NodeId, Point] => {
    const row = Math.floor(index / columns)
    const left = index % 2 === row % 2
    const x = columns === 1 ? .5 : left ? columnInset : 1 - columnInset
    return [node.id, [x, defaultRow(row, rows, gap)]]
  })]), [nodes, columns, rows, gap])
  const position = useCallback((id: NodeId): Point => positions.get(id) ?? home.get(id)!, [home, positions])
  const bounds = useCallback((id: NodeId): Point => {
    const [nodeWidth, nodeHeight] = dimensions(id)
    return [Math.max(1, width - 2 * (nodeWidth / 2 + stagePadX)), Math.max(1, height - 2 * (nodeHeight / 2 + stagePadY))]
  }, [dimensions, height, stagePadX, width])
  const center = useCallback((id: NodeId): Point => {
    if (!Number.isFinite(width) || width <= 0) return [0, 0]
    const [left, top] = position(id)
    const [nodeWidth, nodeHeight] = dimensions(id)
    const halfWidth = nodeWidth / 2
    const halfHeight = nodeHeight / 2
    const [availableWidth, availableHeight] = bounds(id)
    return [Math.round(stagePadX + clamp(left) * availableWidth) + halfWidth,
      Math.round(stagePadY + clamp(top) * availableHeight) + halfHeight]
  }, [bounds, dimensions, position, stagePadX, width])

  useLayoutEffect(() => {
    const element = stage.current!
    const measure = () => setWidth(element.clientWidth)
    measure()
    const resize = new ResizeObserver(measure)
    resize.observe(element)
    return () => resize.disconnect()
  }, [])

  function persist(next: Map<NodeId, Point>) {
    if (!layoutKey) return
    try { localStorage.setItem(layoutKey, JSON.stringify([...next])) } catch {}
  }

  function reposition(id: NodeId, next: Point, save = false) {
    const updated = new Map(positions).set(id, next)
    setPositions(updated)
    if (save) persist(updated)
  }

  function pointerMove(event: PointerEvent<HTMLButtonElement>) {
    const gesture = drag.current
    if (gesture?.pointer !== event.pointerId) return
    const dx = event.clientX - gesture.start[0], dy = event.clientY - gesture.start[1]
    if (!gesture.moved && Math.hypot(dx, dy) < 5) return
    gesture.moved = true
    setDragging(gesture.id)
    const dimensions = bounds(gesture.id)
    gesture.next = [clamp(gesture.origin[0] + dx / dimensions[0]), clamp(gesture.origin[1] + dy / dimensions[1])]
    reposition(gesture.id, gesture.next)
  }

  function finish(event: PointerEvent<HTMLButtonElement>) {
    const gesture = drag.current
    if (gesture?.pointer !== event.pointerId) return
    drag.current = undefined
    setDragging(undefined)
    suppressClick.current = gesture.moved
    if (gesture.moved) reposition(gesture.id, gesture.next, true)
  }

  const wirePaths = useMemo(() => links.map(edge => {
    const [source, sourceHeight] = dimensions(edge.source)
    const [target, targetHeight] = dimensions(edge.target)
    return {
      edge,
      path: flowCable(center(edge.source), center(edge.target), [source / 2, sourceHeight / 2],
        [target / 2, targetHeight / 2], edge.kind === 'relay',
        { center: center(null), radius: [coreWidth / 2, coreHeight / 2] }, edge.source === edge.target, width / 2),
    }
  }), [center, coreHeight, coreWidth, dimensions, links, width])

  return <Panel ref={board} className="ui-flow-board">
    <div className="ui-flow-header"><CardHeading level={2} title={title} actions={actions} />
    <Inline justify="between"><Inline gap="sm" aria-label="逻辑流向图例">
      {Object.entries(legend).map(([kind, text]) => <span className="ui-flow-key" key={kind} data-flow={kind}>{text}</span>)}
    </Inline>
      <IconButton icon="reset" label="复位布局" onClick={() => {
        const reset = new Map<NodeId, Point>()
        setPositions(reset)
        persist(reset)
      }} /></Inline></div>
    <div ref={stage} className="ui-flow-stage" role="group" aria-label={label} style={{ height }}>
      <svg className="ui-flow-wires" aria-hidden="true">
        <defs>{[...new Set(links.map(edge => edge.kind))].map(kind => <marker key={kind} id={`${markerId}-${kind}`}
          viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto">
          <path data-flow={kind} d="M0 0 L8 4 L0 8 L2 4 Z" />
        </marker>)}</defs>
        {wirePaths.map(({ edge, path }, index) => {
          if (!path) return null
          return <FlowEdge key={index} kind={edge.kind} path={path} marker={`${markerId}-${edge.kind}`} position={index}
            label={`${known.get(edge.source)?.label} → ${known.get(edge.target)?.label} ${edge.label}`}
            dimmed={active !== undefined && edge.source !== active && edge.target !== active} />
        })}
      </svg>
      {[{ ...core, id: null }, ...nodes].map(node => {
        const [left, top] = center(node.id)
        const nodeWidth = node.id === null ? coreWidth : tileWidth
        const nodeSize = node.id === null ? coreHeight : nodeHeight
        return <Button variant="ghost" data-motion-press="none" key={node.id === null ? 'core' : `node:${node.id}`}
          type="button" data-node={node.id ?? undefined} data-core={node.id === null || undefined}
          data-dragging={dragging === node.id || undefined} aria-label={node.label} aria-description={node.detail}
          title={`${node.label}（${node.detail}）`} className="ui-flow-node"
          style={{ left: left - nodeWidth / 2, top: top - nodeSize / 2, width: nodeWidth, height: nodeSize }}
          onFocus={() => setActive(node.id)} onBlur={() => setActive(undefined)}
          onPointerEnter={() => setActive(node.id)} onPointerLeave={() => setActive(undefined)}
          onPointerDown={event => {
            if (!event.isPrimary || event.button !== 0) return
            suppressClick.current = false
            const origin = position(node.id)
            drag.current = { id: node.id, pointer: event.pointerId, start: [event.clientX, event.clientY], origin, next: origin, moved: false }
            event.currentTarget.setPointerCapture(event.pointerId)
          }} onPointerMove={pointerMove} onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish}
          onKeyDown={event => {
            const delta = keyboard[event.key]
            if (!delta) return
            event.preventDefault()
            const [x, y] = position(node.id)
            const dimensions = bounds(node.id)
            const step = event.shiftKey ? 24 : 8
            reposition(node.id, [clamp(x + delta[0] * step / dimensions[0]),
              clamp(y + delta[1] * step / dimensions[1])], true)
          }} onClick={event => {
            if (event.detail && suppressClick.current) return
            if (node.id !== null) onOpen(node.id)
            else if (routes.current) {
              routes.current.open = !routes.current.open
              if (routes.current.open) routes.current.querySelector('summary')?.focus()
            }
          }}><TileFace kind="node"><strong>{node.label}</strong><span>{node.detail}</span>
            {node.tone && <span className="ui-flow-status" data-tone={node.tone} aria-hidden="true" />}</TileFace></Button>
      })}
    </div>
    <p className="ui-flow-help">{help ?? '拖动节点调整布局，也可聚焦后用方向键移动。'}</p>
    <Disclosure ref={routes} summary="查看逻辑连线">
      <ul className="ui-flow-routes">{links.map((edge, index) => <li key={index} data-flow={edge.kind}>
        <strong>{known.get(edge.source)?.label} → {known.get(edge.target)?.label}</strong><span>{edge.label}</span></li>)}</ul>
    </Disclosure>
  </Panel>
}
