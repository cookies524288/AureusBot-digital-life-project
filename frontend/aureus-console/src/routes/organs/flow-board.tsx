import { useEffect, useId, useRef, useState, type PointerEvent, type ReactNode } from 'react'

type Point = readonly [number, number]
type NodeId = string | null
interface FlowNode { id: NodeId; label: string; content: ReactNode }
export interface FlowEdge { source: NodeId; target: NodeId; kind: string; label: string }
const clamp = (value: number) => Math.max(0, Math.min(1, value))
const keyboard: Record<string, Point> = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }

function readLayout(key: string) {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(key) ?? '[]')
    return new Map<NodeId, Point>(Array.isArray(stored) ? stored.filter(entry => Array.isArray(entry) &&
      (entry[0] === null || typeof entry[0] === 'string') && Array.isArray(entry[1]) && entry[1].length === 2 && entry[1].every(Number.isFinite)) : [])
  } catch { return new Map<NodeId, Point>() }
}

export function flowCable(start: Point, end: Point, radius: Point, relay: boolean, self: boolean) {
  const [startX, startY] = start
  if (self) return `M ${startX + radius[0]} ${startY - 6} c 36 -24 36 36 0 12`
  const dx = end[0] - startX, dy = end[1] - startY
  const length = Math.hypot(dx, dy)
  if (!length) return ''
  const distance = Math.max(Math.abs(dx) / radius[0], Math.abs(dy) / radius[1])
  const inset = Math.min(0.46, 1 / distance)
  const bow = relay ? 24 : 12
  return `M ${startX + dx * inset} ${startY + dy * inset} Q ${startX + dx / 2 - dy * bow / length} ${startY + dy / 2 + dx * bow / length} ${end[0] - dx * inset} ${end[1] - dy * inset}`
}

export function FlowBoard({ nodes, edges, core, layoutKey, onOpen, settings }: {
  nodes: FlowNode[]; edges: FlowEdge[]; core: FlowNode; layoutKey: string; onOpen: (id: string) => void
  settings: ReactNode
}) {
  const [positions, setPositions] = useState(() => readLayout(layoutKey))
  const [size, setSize] = useState<Point>([640, 440])
  const [active, setActive] = useState<NodeId>()
  const stage = useRef<HTMLDivElement>(null)
  const routes = useRef<HTMLDetailsElement>(null)
  const markerId = useId()
  const drag = useRef<{ id: NodeId; pointer: number; start: Point; origin: Point; next: Point; moved: boolean }>(undefined)
  const suppressClick = useRef(false)
  const rows = Math.ceil(nodes.length / 2)
  const height = Math.max(410, rows * 152 + 88)
  const width = size[0]
  const tileWidth = Math.min(148, width * .31)
  const radius: Point = [tileWidth / 2, 30]
  const bounds: Point = [Math.max(1, width - tileWidth - 16), height - 80]
  const known = new Map([core, ...nodes].map(node => [node.id, node]))
  const links = edges.filter(edge => known.has(edge.source) && known.has(edge.target))
  const home = new Map<NodeId, Point>([[core.id, [.5, .5]], ...nodes.map((node, index): [NodeId, Point] => {
    const row = Math.floor(index / 2)
    return [node.id, [index % 2 === row % 2 ? .05 : .95, rows <= 1 ? .5 : row / (rows - 1)]]
  })])
  const position = (id: NodeId): Point => positions.get(id) ?? home.get(id)!
  const center = (id: NodeId): Point => {
    const [left, top] = position(id)
    return [8 + radius[0] + clamp(left) * bounds[0], 40 + clamp(top) * bounds[1]]
  }
  useEffect(() => {
    const element = stage.current!
    const resize = new ResizeObserver(([{ contentRect }]) => setSize([contentRect.width, contentRect.height]))
    resize.observe(element)
    return () => resize.disconnect()
  }, [])

  function persist(next: Map<NodeId, Point>) {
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
    gesture.next = [clamp(gesture.origin[0] + dx / bounds[0]), clamp(gesture.origin[1] + dy / bounds[1])]
    reposition(gesture.id, gesture.next)
  }

  function finish(event: PointerEvent<HTMLButtonElement>) {
    const gesture = drag.current
    if (gesture?.pointer !== event.pointerId) return
    drag.current = undefined
    suppressClick.current = gesture.moved
    if (gesture.moved) reposition(gesture.id, gesture.next, true)
  }

  return <div className="organ-flow">
    <div className="organ-board-head"><h2>器官配置与调用关系</h2>{settings}</div>
    <div className="organ-board-tools"><div className="organ-flow-legend" aria-label="逻辑流向图例">
      <span data-flow="call">核心调用</span><span data-flow="return">器官返回</span><span data-flow="relay">经 CORE 衔接</span></div>
      <button type="button" onClick={() => { const reset = new Map<NodeId, Point>(); setPositions(reset); persist(reset) }}>复位布局</button></div>
    <div ref={stage} className="organ-flow-stage" role="group" aria-label="器官逻辑流向" style={{ height }}>
      <svg className="organ-flow-wires" aria-hidden="true">
        <defs>{[...new Set(links.map(edge => edge.kind))].map(kind => <marker key={kind} id={`${markerId}-${kind}`}
          viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto">
          <path data-flow={kind} d="M0 0 L8 4 L0 8 L2 4 Z" />
        </marker>)}</defs>
        {links.map((edge, index) => {
          const path = flowCable(center(edge.source), center(edge.target), radius, edge.kind === 'relay', edge.source === edge.target)
          return <g key={index} data-flow={edge.kind} opacity={active !== undefined && edge.source !== active && edge.target !== active ? .21 : 1}>
            <title>{known.get(edge.source)?.label} → {known.get(edge.target)?.label} · {edge.label}</title>
            <path className="organ-wire" d={path} markerEnd={`url(#${markerId}-${edge.kind})`} />
            <path className="organ-pulse" d={path} pathLength={100} style={{ animationDelay: `${-index * .47}s` }} />
          </g>
        })}
      </svg>
      {[core, ...nodes].map(node => {
        const [left, top] = center(node.id)
        return <button key={node.id === null ? 'core' : `organ:${node.id}`} type="button" data-organ={node.id ?? undefined} aria-label={node.label} className="organ-flow-node"
          style={{ left, top, width: tileWidth }} onFocus={() => setActive(node.id)} onBlur={() => setActive(undefined)}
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
            const step = event.shiftKey ? 24 : 8
            reposition(node.id, [clamp(x + delta[0] * step / bounds[0]), clamp(y + delta[1] * step / bounds[1])], true)
          }} onClick={event => {
            if (event.detail && suppressClick.current) return
            if (node.id !== null) onOpen(node.id)
            else if (routes.current) {
              routes.current.open = !routes.current.open
              if (routes.current.open) routes.current.querySelector('summary')?.focus()
            }
          }}>{node.content}</button>
      })}
    </div>
    <p className="organ-board-help">拖动模块调整布局，也可聚焦后用方向键移动。点击器官配置模型。</p>
    <details ref={routes}><summary>查看逻辑连线</summary>
      <ul className="organ-flow-routes">{links.map((edge, index) => <li key={index} data-flow={edge.kind}>
        <strong>{known.get(edge.source)?.label} → {known.get(edge.target)?.label}</strong><span>{edge.label}</span></li>)}</ul>
    </details>
  </div>
}
