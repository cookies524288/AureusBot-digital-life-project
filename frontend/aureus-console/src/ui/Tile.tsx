import type { CSSProperties, ReactNode } from 'react'

export { useTileTracking } from './motion/tilt'

export function TileFace({ children, kind = 'surface' }: { children: ReactNode; kind?: 'link' | 'node' | 'surface' }) {
  if (kind === 'surface') return <div className="ui-tile" data-kind={kind}>{children}</div>
  return <span className="ui-tile" data-kind={kind}>{children}</span>
}

export function FlowEdge({ path, position, marker, kind, dimmed, label }: {
  path: string; position: number; marker?: string; kind: string; dimmed: boolean; label: string
}) {
  return <g className="ui-flow-edge" data-flow={kind} data-tooltip={label} opacity={dimmed ? .21 : 1}>
    <path d={path} markerEnd={marker ? `url(#${marker})` : undefined} />
    <path className="ui-anim-flow-dash" d={path} pathLength={100}
      style={{ '--ui-flow-position': position } as CSSProperties} />
  </g>
}
