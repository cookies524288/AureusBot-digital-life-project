import { Button, Inline } from '../../ui'
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react'

type Point = readonly [number, number]
type NodeId = string | null
interface FlowNode { id: NodeId; label: string; content: ReactNode }
export interface FlowEdge { source: NodeId; target: NodeId; kind: string; label: string }
const clamp = (value: number, minimum = 0, maximum = 1) => Math.max(minimum, Math.min(maximum, value))
const keyboard: Record<string, Point> = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }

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

export function FlowBoard({ nodes, edges, core, layoutKey, onOpen, settings }: {
  nodes: FlowNode[]; edges: FlowEdge[]; core: FlowNode; layoutKey: string; onOpen: (id: string) => void
  settings: ReactNode
}) {
  const [positions, setPositions] = useState(() => readLayout(layoutKey))
  const [width, setWidth] = useState(0)
  const [active, setActive] = useState<NodeId>()
  const [dragging, setDragging] = useState<NodeId>()
  const board = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const routes = useRef<HTMLDetailsElement>(null)
  const tileRefs = useRef(new Map<NodeId, HTMLSpanElement>())
  const pointerRef = useRef<Point | undefined>(undefined)
  const rafRef = useRef(0)
  const markerId = useId()
  const drag = useRef<{ id: NodeId; pointer: number; start: Point; origin: Point; next: Point; moved: boolean }>(undefined)
  const suppressClick = useRef(false)
  const rows = Math.ceil(nodes.length / 2)
  const height = Math.max(410, rows * 152 + 88)
  const mobileNodes = matchMedia('(max-width: 640px)').matches
  const tileWidth = Math.min(mobileNodes ? 112 : 148, width * .32)
  const coreWidth = Math.min(mobileNodes ? 76 : 92, width * .24)
  const nodeHeight = mobileNodes ? 68 : 76
  const coreHeight = coreWidth
  // 留出足够的画布边缘内距，防止自环与弧线压盖工具栏或被 overflow: hidden 裁切。
  const stagePadX = 28
  const stagePadY = 24
  const dimensions = useCallback((id: NodeId): Point => id === null ? [coreWidth, coreHeight] : [tileWidth, nodeHeight], [coreHeight, coreWidth, nodeHeight, tileWidth])
  const known = useMemo(() => new Map([core, ...nodes].map(node => [node.id, node])), [core, nodes])
  const links = useMemo(() => edges.filter(edge => known.has(edge.source) && known.has(edge.target)), [edges, known])
  const home = useMemo(() => new Map<NodeId, Point>([[core.id, [.5, .5]], ...nodes.map((node, index): [NodeId, Point] => {
    const row = Math.floor(index / 2)
    const left = index % 2 === row % 2
    return [node.id, [left ? .13 : .87, rows === 1 ? .5 : .08 + row / (rows - 1) * .84]]
  })]), [core.id, nodes, rows])
  const position = useCallback((id: NodeId): Point => positions.get(id) ?? home.get(id)!, [home, positions])
  const bounds = useCallback((id: NodeId): Point => {
    const [nodeWidth, nodeHeight] = dimensions(id)
    return [Math.max(1, width - 2 * (nodeWidth / 2 + stagePadX)), Math.max(1, height - 2 * (nodeHeight / 2 + stagePadY))]
  }, [dimensions, height, width])
  const center = useCallback((id: NodeId): Point => {
    if (!Number.isFinite(width) || width <= 0) return [0, 0]
    const [left, top] = position(id)
    const [nodeWidth, nodeHeight] = dimensions(id)
    const halfWidth = nodeWidth / 2
    const halfHeight = nodeHeight / 2
    const [availableWidth, availableHeight] = bounds(id)
    return [Math.round(stagePadX + clamp(left) * availableWidth) + halfWidth,
      Math.round(stagePadY + clamp(top) * availableHeight) + halfHeight]
  }, [bounds, dimensions, position, width])

  // 指针倾斜直接通过 rAF 写 DOM CSS 变量，避免每次 pointermove 触发整张流向图重渲染。
  const flushTilt = useCallback(() => {
    rafRef.current = 0
    const pointer = pointerRef.current
    const stageEl = stage.current
    const boardEl = board.current
    if (!pointer || !stageEl) {
      boardEl?.classList.remove('organ-flow-tracking')
      for (const el of tileRefs.current.values()) el.style.removeProperty('--organ-tilt')
      return
    }
    boardEl?.classList.add('organ-flow-tracking')
    const pointerStage = stageEl.getBoundingClientRect()
    for (const [id, el] of tileRefs.current.entries()) {
      if (dragging === id) {
        el.style.removeProperty('--organ-tilt')
        continue
      }
      const [x, y] = center(id)
      const [nodeWidth, nodeSize] = dimensions(id)
      const halfWidth = nodeWidth / 2
      const halfHeight = nodeSize / 2
      const dx = pointer[0] - pointerStage.x - x
      const dy = pointer[1] - pointerStage.y - y
      const distance = Math.hypot(Math.max(0, Math.abs(dx) - halfWidth), Math.max(0, Math.abs(dy) - halfHeight))
      if (distance >= 480) {
        el.style.removeProperty('--organ-tilt')
        continue
      }
      const t = 1 - distance / 480
      const horizontal = dx / halfWidth
      const vertical = dy / halfHeight
      const angle = 13 * t * t * (3 - 2 * t) / Math.max(1, Math.hypot(horizontal, vertical))
      el.style.setProperty('--organ-tilt', `rotateX(${(-vertical * angle).toFixed(2)}deg) rotateY(${(horizontal * angle).toFixed(2)}deg)`)
    }
  }, [center, dimensions, dragging])

  useEffect(() => {
    const motion = matchMedia('(prefers-reduced-motion: reduce)')
    const schedule = () => {
      if (!rafRef.current) rafRef.current = requestAnimationFrame(flushTilt)
    }
    const clear = () => {
      pointerRef.current = undefined
      if (rafRef.current) { cancelAnimationFrame(rafRef.current); rafRef.current = 0 }
      flushTilt()
    }
    const track = (event: globalThis.PointerEvent) => {
      if (!event.isPrimary) return
      if (event.pointerType === 'touch' || motion.matches) clear()
      else { pointerRef.current = [event.clientX, event.clientY]; schedule() }
    }
    const page = stage.current?.closest<HTMLElement>('.console-route')
    page?.addEventListener('pointerover', track)
    page?.addEventListener('pointermove', track)
    page?.addEventListener('pointerleave', clear)
    page?.addEventListener('pointercancel', clear)
    motion.addEventListener('change', clear)
    window.addEventListener('blur', clear)
    return () => {
      if (rafRef.current) { cancelAnimationFrame(rafRef.current); rafRef.current = 0 }
      page?.removeEventListener('pointerover', track)
      page?.removeEventListener('pointermove', track)
      page?.removeEventListener('pointerleave', clear)
      page?.removeEventListener('pointercancel', clear)
      motion.removeEventListener('change', clear)
      window.removeEventListener('blur', clear)
    }
  }, [flushTilt])
  useLayoutEffect(() => {
    const element = stage.current!
    const measure = () => setWidth(element.clientWidth)
    measure()
    const resize = new ResizeObserver(measure)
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

  return <div ref={board} className="ui-panel organ-flow">
    <Inline className="organ-board-head" justify="between"><h2>器官配置与调用关系</h2>{settings}</Inline>
    <Inline className="organ-board-tools" justify="between"><div className="organ-flow-legend" aria-label="逻辑流向图例">
      <span data-flow="call">核心调用</span><span data-flow="return">器官返回</span><span data-flow="relay">经核心衔接</span></div>
      <Button type="button" onClick={() => { const reset = new Map<NodeId, Point>(); setPositions(reset); persist(reset) }}>复位布局</Button></Inline>
    <div ref={stage} className="organ-flow-stage" role="group" aria-label="器官逻辑流向" style={{ height }}>
      <svg className="organ-flow-wires" aria-hidden="true">
        <defs>{[...new Set(links.map(edge => edge.kind))].map(kind => <marker key={kind} id={`${markerId}-${kind}`}
          viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto">
          <path data-flow={kind} d="M0 0 L8 4 L0 8 L2 4 Z" />
        </marker>)}</defs>
        {wirePaths.map(({ edge, path }, index) => {
          if (!path) return null
          return <g key={index} data-flow={edge.kind} opacity={active !== undefined && edge.source !== active && edge.target !== active ? .21 : 1}>
            <title>{known.get(edge.source)?.label} → {known.get(edge.target)?.label} · {edge.label}</title>
            <path className="organ-wire" d={path} markerEnd={`url(#${markerId}-${edge.kind})`} />
            <path className="organ-pulse ui-anim-flow-dash" d={path} pathLength={100} style={{ animationDelay: `${-index * .47}s` }} />
          </g>
        })}
      </svg>
      {[core, ...nodes].map(node => {
        const [left, top] = center(node.id)
        const nodeWidth = node.id === null ? coreWidth : tileWidth
        const nodeSize = node.id === null ? coreHeight : nodeHeight
        return <Button variant="ghost" data-motion-press="none" key={node.id === null ? 'core' : `organ:${node.id}`} type="button" data-organ={node.id ?? 'null'}
          data-dragging={dragging === node.id || undefined} aria-label={node.label} className="organ-flow-node"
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
          }}><span ref={el => {
            if (el) tileRefs.current.set(node.id, el)
            else tileRefs.current.delete(node.id)
          }} className="organ-flow-tile">{node.content}</span></Button>
      })}
    </div>
    <p className="organ-board-help">拖动模块调整布局，也可聚焦后用方向键移动。点击器官配置模型。</p>
    <details ref={routes}><summary>查看逻辑连线</summary>
      <ul className="organ-flow-routes">{links.map((edge, index) => <li key={index} data-flow={edge.kind}>
        <strong>{known.get(edge.source)?.label} → {known.get(edge.target)?.label}</strong><span>{edge.label}</span></li>)}</ul>
    </details>
  </div>
}
