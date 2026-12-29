import type { ReactNode } from 'react'

import { Inline } from './Inline'
import { ShellIcon } from './icons/Icon'
import './terminal.css'

export interface TerminalProps {
  title: string
  layers: readonly string[]
  label: string
  text: string
  updated?: ReactNode
  feedback?: ReactNode
  actions?: ReactNode
  children?: ReactNode
  reserve?: boolean
}

/** The displayed text is always a literal string, even when it contains markup. */
export function Terminal({ title, layers, label, text, updated, feedback, actions, children, reserve }: TerminalProps) {
  return <section className="ui-terminal" aria-label={title} data-reserve={reserve || undefined}>
    <h2 className="ui-sr-only">{title}</h2>
    <header className="ui-terminal-bar">
      <ol className="ui-terminal-tabs" aria-label="当前所在层级">
        {layers.map((layer, index) => {
          const active = index === layers.length - 1
          return <li key={index} className="ui-terminal-layer" aria-current={active ? 'location' : undefined} data-tooltip={layer}>
            {active && <ShellIcon name="terminal" />}
            <span className="ui-terminal-name">{layer}</span>
          </li>
        })}
      </ol>
      {actions && <div className="ui-terminal-actions">{actions}</div>}
    </header>
    <div className="ui-terminal-screen" role="region" tabIndex={0} aria-label={label}>
      {(updated || feedback) && <Inline gap="xs" wrap={false}>
        {updated && <span className="ui-terminal-time">{updated}</span>}
        {feedback}
      </Inline>}
      {children}
      <pre>{text}</pre>
    </div>
  </section>
}
