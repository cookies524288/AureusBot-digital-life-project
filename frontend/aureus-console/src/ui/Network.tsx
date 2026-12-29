import { useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'

import { Badge } from './Badge'
import { IconButton } from './Button'
import { ButtonGroup } from './ButtonGroup'
import { Inline } from './Inline'
import { Panel } from './Panel'
import { Stack } from './Stack'
import { edgePath, margin, networkLayout, radius, type NetworkItem, type Point } from './network-layout'
import './network.css'

interface Drag extends Point { id: string; pointer: number; start: Point; moved: boolean }
interface NetworkProps {
  items: readonly NetworkItem[]
  onOpen: (id: string) => void
  label: string
}

const zoomStep = 0.25
const maximumZoom = 2

function activate(event: KeyboardEvent, open: () => void) {
  if (event.key !== 'Enter' && event.key !== ' ') return
  event.preventDefault()
  open()
}

export function Network({ items, onOpen, label }: NetworkProps) {
  const layout = useMemo(() => networkLayout(items), [items])
  const { width, height, vertices, neighbors, edges } = layout
  const [adjusted, move] = useState<{ layout: typeof layout; positions: Map<string, Point> }>()
  const positions = adjusted?.layout === layout ? adjusted.positions : layout.positions
  const [visible, show] = useState(true)
  const [selected, select] = useState<string>()
  const [hovered, hover] = useState<string>()
  const [scale, setScale] = useState<number>()
  const [fit, setFit] = useState(1)
  const zoom = scale ?? fit
  const minimumZoom = Math.min(0.75, fit)
  const drag = useRef<Drag | null>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const id = useId()
  const active = hovered ?? selected

  function reset() {
    drag.current = null
    move(undefined)
    select(undefined)
    hover(undefined)
    setScale(undefined)
    center()
  }

  function center() {
    const area = viewport.current!
    area.scrollLeft = (area.scrollWidth - area.clientWidth) / 2
    area.scrollTop = (area.scrollHeight - area.clientHeight) / 2
  }

  useLayoutEffect(reset, [layout])
  useLayoutEffect(() => {
    const area = viewport.current!
    const measure = () => {
      if (!area.clientWidth || !area.clientHeight) return
      // The outer half-cells are reserved for dragging. Fit the actual nodes and their labels.
      const xSpan = Math.max(...[...layout.positions.values()].map(p => Math.abs(p.x - width / 2)), 0)
      const ySpan = Math.max(...[...layout.positions.values()].map(p => Math.abs(p.y - height / 2)), 0)
      setFit(Math.min(1, area.clientWidth / (2 * (xSpan + margin)), area.clientHeight / (2 * (ySpan + margin))))
      if (scale == null) center()
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(area)
    return () => observer.disconnect()
  }, [layout, height, width, scale])
  useLayoutEffect(() => { if (visible) center() }, [zoom, visible])

  function dragNode(event: PointerEvent<SVGGElement>) {
    const state = drag.current
    if (state?.pointer !== event.pointerId || !event.currentTarget.hasPointerCapture(event.pointerId)) return
    const dx = event.clientX - state.start.x, dy = event.clientY - state.start.y
    if (!state.moved && Math.hypot(dx, dy) < 5) return
    state.moved = true
    const point = {
      x: Math.max(margin, Math.min(width - margin, state.x + dx / zoom)),
      y: Math.max(margin, Math.min(height - margin, state.y + dy / zoom)),
    }
    move({ layout, positions: new Map(positions).set(state.id, point) })
  }

  return <Panel role="region" aria-label={label}>
    <Stack gap="sm">
      <Inline justify="between">
        <Inline gap="xs"><Badge>节点 {vertices.length}</Badge><Badge>有向关系 {edges.length}</Badge></Inline>
        <IconButton size="sm" icon={visible ? 'chevronUp' : 'chevronDown'} label={visible ? '隐藏关系图' : '显示关系图'}
          aria-expanded={visible} aria-controls={id} onClick={() => show(!visible)} />
      </Inline>
      <div id={id} hidden={!visible}>
        <ButtonGroup aria-label="关系图缩放">
          <IconButton icon="zoomOut" label="缩小" size="sm" disabled={zoom <= minimumZoom}
            onClick={() => setScale(Math.max(minimumZoom, zoom - zoomStep))} />
          <IconButton icon="zoomIn" label="放大" size="sm" disabled={zoom >= maximumZoom}
            onClick={() => setScale(Math.min(maximumZoom, zoom + zoomStep))} />
          <IconButton icon="reset" label="复位" size="sm" onClick={reset} />
        </ButtonGroup>
        <div className="ui-network" ref={viewport} tabIndex={0} role="region" aria-label="关系网络滚动区域">
          <svg role="group" aria-label="当前页关系网络" viewBox={`0 0 ${width} ${height}`}
            width={width * zoom} height={height * zoom}>
            <defs><marker id={id + '-arrow'} markerWidth="7" markerHeight="7" refX="6" refY="3.5"
              orient="auto" viewBox="0 0 7 7"><path d="M 0 0 L 7 3.5 L 0 7 Z" /></marker></defs>
            <g data-dense={edges.length > 8 || undefined}>
              {edges.map(edge => {
                const path = edgePath(edge, positions)
                const adjacent = edge.from.id === active || edge.to.id === active
                const open = () => onOpen(edge.id)
                return <g key={edge.id} className="ui-network-edge" role="button" tabIndex={0} aria-label={edge.label}
                  data-tooltip={edge.label} data-adjacent={adjacent || undefined} data-muted={active && !adjacent || undefined}
                  onClick={open} onKeyDown={event => activate(event, open)}>
                  <path d={path.d} markerEnd={`url(#${id}-arrow)`} />
                  <path d={path.d} />
                  <text x={path.x} y={path.y} textAnchor="middle">{edge.caption}</text>
                </g>
              })}
            </g>
            {vertices.map(node => {
              const point = positions.get(node.id)!
              const open = () => { select(node.id); onOpen(node.id) }
              return <g key={node.id} className="ui-network-node" role="button" tabIndex={0} aria-label={'实体 ' + node.name}
                data-tooltip={node.name} transform={`translate(${point.x} ${point.y})`} data-selected={selected === node.id || undefined}
                data-muted={active && node.id !== active && !neighbors.get(active)?.has(node.id) || undefined}
                onPointerEnter={() => hover(node.id)} onPointerLeave={() => hover(undefined)}
                onFocus={() => hover(node.id)} onBlur={() => hover(undefined)}
                onKeyDown={event => activate(event, open)}
                onPointerDown={event => {
                  if (event.button !== 0 || !event.isPrimary) return
                  drag.current = { ...point, id: node.id, pointer: event.pointerId,
                    start: { x: event.clientX, y: event.clientY }, moved: false }
                  event.currentTarget.setPointerCapture(event.pointerId)
                }}
                onPointerMove={dragNode} onPointerCancel={() => { drag.current = null }}
                onPointerUp={event => {
                  if (drag.current?.pointer === event.pointerId && drag.current.moved) {
                    select(node.id)
                    event.currentTarget.focus({ preventScroll: true })
                  }
                }}
                onClick={event => {
                  if (!event.detail || !drag.current?.moved) open()
                  drag.current = null
                }}>
                <circle r={radius} />
                <text y={radius + 16} textAnchor="middle">{node.caption}</text>
              </g>
            })}
          </svg>
        </div>
      </div>
    </Stack>
  </Panel>
}
