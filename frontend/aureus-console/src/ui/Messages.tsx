import type { ReactNode, Ref } from 'react'

import { Badge } from './Badge'
import './messages.css'

interface MessageFeedProps {
  children: ReactNode
  ref?: Ref<HTMLDivElement>
  outgoingCapsules?: boolean
}

export function MessageFeed({ children, ref, outgoingCapsules }: MessageFeedProps) {
  return <div className="ui-message-feed" ref={ref} data-outgoing-capsules={outgoingCapsules || undefined}>
    {children}
  </div>
}

export function MessageTime({ children, dateTime }: { children: ReactNode; dateTime?: string }) {
  return <time className="ui-message-time" dateTime={dateTime}>{children}</time>
}

interface MessageProps {
  entry: string
  direction: 'outgoing' | 'incoming' | 'unknown' | 'notice'
  avatar?: ReactNode
  author?: string
  prefix?: ReactNode
  meta?: ReactNode
  mediaOnly?: boolean
  plain?: boolean
  children: ReactNode
}

export function Message({ entry, direction, avatar, author, prefix, meta, mediaOnly, plain, children }: MessageProps) {
  return <article className="ui-message" data-message-key={entry} data-direction={direction}>
    {avatar && <div className="ui-message-avatar">{avatar}</div>}
    <div className="ui-message-body">
      {(author || prefix || meta) && <header>{prefix}{author && <strong>{author}</strong>}{meta}</header>}
      <div className="ui-message-bubble" data-image-only={mediaOnly || undefined} data-plain={plain || undefined}>
        {children}
      </div>
    </div>
  </article>
}

export function Typing({ label }: { label: string }) {
  return <div className="ui-typing" role="status">
    <span>{label}</span>
    <span aria-hidden="true" className="ui-anim-shimmer-text">输入中</span>
    <span aria-hidden="true" className="ui-anim-activity-blink ui-anim-activity-dots">...</span>
  </div>
}

export function ConnectionStatus({ connected }: { connected: boolean }) {
  return <Badge tone={connected ? 'ok' : 'warn'} data-connected={connected}>
    <span className="ui-connection">
      <i aria-hidden="true" className={connected ? 'ui-anim-status-pulse' : undefined} />
      {connected ? '已连接' : '正在重连'}
    </span>
  </Badge>
}
