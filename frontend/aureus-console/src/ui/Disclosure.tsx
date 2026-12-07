import { useRef, type ComponentPropsWithRef, type MouseEvent, type ReactNode } from 'react'

import { uiClassName } from './class-name'

export interface DisclosureProps extends ComponentPropsWithRef<'details'> {
  summary: ReactNode
}

const openDurationMs = 220
const closeDurationMs = 160
const enterEase = 'cubic-bezier(0.2, 0, 0, 1)'
const exitEase = 'cubic-bezier(0.3, 0, 0.8, 0.15)'

/** 局部展开内容，采用原生 details 键盘交互和展开语义。 */
export function Disclosure({ summary, children, className, open, ...props }: DisclosureProps) {
  const detailsRef = useRef<HTMLDetailsElement>(null)
  const contentRef = useRef<HTMLDivElement>(null)
  const activeAnimation = useRef<Animation | null>(null)

  function handleSummaryClick(event: MouseEvent<HTMLElement>) {
    if (open !== undefined) return
    const details = detailsRef.current
    const content = contentRef.current
    if (!details || !content || typeof content.animate !== 'function') return
    if (typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches) return
    if (typeof getComputedStyle === 'function' && getComputedStyle(details).getPropertyValue('--motion-control-time').trim() === '0s') return

    event.preventDefault()
    activeAnimation.current?.cancel()
    const isOpening = !details.open
    if (isOpening) {
      details.open = true
      const endHeight = `${content.scrollHeight}px`
      const animation = content.animate(
        [
          { height: '0px', opacity: 0, overflow: 'hidden' },
          { height: endHeight, opacity: 1, overflow: 'hidden' },
        ],
        { duration: openDurationMs, easing: enterEase },
      )
      activeAnimation.current = animation
      animation.onfinish = () => { activeAnimation.current = null }
      animation.oncancel = () => { activeAnimation.current = null }
    } else {
      const startHeight = `${content.scrollHeight}px`
      const animation = content.animate(
        [
          { height: startHeight, opacity: 1, overflow: 'hidden' },
          { height: '0px', opacity: 0, overflow: 'hidden' },
        ],
        { duration: closeDurationMs, easing: exitEase },
      )
      activeAnimation.current = animation
      animation.onfinish = () => {
        activeAnimation.current = null
        details.open = false
      }
      animation.oncancel = () => { activeAnimation.current = null }
    }
  }

  return (
    <details {...props} ref={detailsRef} open={open} className={uiClassName('ui-disclosure', className)}>
      <summary className="ui-disclosure-summary" onClick={handleSummaryClick}>{summary}</summary>
      <div ref={contentRef} className="ui-disclosure-content">{children}</div>
    </details>
  )
}
