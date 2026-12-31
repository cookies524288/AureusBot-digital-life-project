import { Link } from '@tanstack/react-router'
import { Fragment, useEffect, useLayoutEffect, useRef, type ReactNode } from 'react'

import { Button } from './Button'
import { Icon, ShellIcon } from './icons/Icon'
import { BrandMark } from './icons/marks'
import type { IconName, ShellIconName } from './icons/registry'
import { Destination, NavItem } from './NavItem'
import { PageFrame, type PageFrameProps } from './PageFrame'
import { ScrollEdge } from './ScrollEdge'
import { revealReadyRoute, watchNavigation } from './motion/controller'
import { watchLayout } from './motion/layout'
import { trackScrollbarEdge } from './motion/scrollbar'
import { useSmoothScrolling } from './motion/smooth-scroll'
import { openStartupShell } from './motion/startup'

export function ThemeSwitch({ dark, onToggle }: { dark: boolean; onToggle: () => void }) {
  return <Button title={dark ? '切到浅色主题' : '切到深色主题'} aria-label="深色主题" aria-pressed={dark}
    onClick={onToggle}><ShellIcon name="theme" /></Button>
}

export interface NavigationCommand {
  label: string
  icon: IconName
  onSelect: () => void
  title?: string
  dialog?: boolean
  disabled?: boolean
}

type DestinationItem = readonly [to: string, label: string, icon: ShellIconName]
export interface NavigationProps {
  home: { to: string; label: string; name: string }
  sections: readonly (readonly [label: string, destinations: readonly DestinationItem[]])[]
  commands: readonly NavigationCommand[]
  current?: string
  onSelect?: (destination: string) => void
}

/** Follow the active destination on narrow screens without moving the document. */
export function Navigation({ home, sections, commands, current, onSelect }: NavigationProps) {
  const navigation = useRef<HTMLElement>(null)
  const lane = useRef<HTMLDivElement>(null)
  const pendingDestination = useRef<string | undefined>(undefined)
  const collapseFrame = useRef<number | undefined>(undefined)
  useLayoutEffect(() => watchNavigation(navigation.current!), [])

  // Only the boundary items can change which ends of the strip need a fade.
  useLayoutEffect(() => {
    const strip = lane.current!
    const items = strip.querySelectorAll('.shell-item')
    if (items.length < 2) return
    const edges = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const side = entry.target === items[0] ? 'data-fade-left' : 'data-fade-right'
        strip.toggleAttribute(side, entry.intersectionRatio < 1)
      }
    }, { root: strip, threshold: 1 })
    edges.observe(items[0])
    edges.observe(items[items.length - 1])
    return () => {
      edges.disconnect()
      strip.removeAttribute('data-fade-left')
      strip.removeAttribute('data-fade-right')
    }
  }, [sections])

  function cancelCollapse() {
    if (collapseFrame.current !== undefined) cancelAnimationFrame(collapseFrame.current)
    collapseFrame.current = undefined
    pendingDestination.current = undefined
  }

  function collapse() {
    cancelCollapse()
    const nav = navigation.current!
    if (nav.matches(':hover')) nav.dataset.collapsed = 'true'
    const active = document.activeElement
    if (active instanceof HTMLElement && nav.contains(active)) active.blur()
  }

  function selectDestination(to: string) {
    cancelCollapse()
    if (to === current) collapse()
    else pendingDestination.current = to
    onSelect?.(to)
  }

  useLayoutEffect(() => {
    // 先绘制已提交的目标页，再启动宽度过渡，避免首屏布局占用收起动画的前几帧。
    if (current !== undefined && pendingDestination.current === current) {
      collapseFrame.current = requestAnimationFrame(() => {
        collapseFrame.current = requestAnimationFrame(collapse)
      })
    }
    const strip = lane.current!
    function revealDestination() {
      const target = strip.querySelector('[aria-current="page"]')
      if (!target || strip.scrollWidth <= strip.clientWidth) return
      const bounds = strip.getBoundingClientRect()
      const item = target.getBoundingClientRect()
      if (item.left < bounds.left || item.right > bounds.right) {
        strip.scrollLeft += item.left - bounds.left - (bounds.width - item.width) / 2
      }
    }
    // Available commands can change the width of the lane independently of the window.
    const observer = new ResizeObserver(revealDestination)
    observer.observe(strip)
    revealDestination()
    return () => {
      observer.disconnect()
      if (collapseFrame.current !== undefined) cancelCollapse()
    }
  }, [current])

  const brand = <><BrandMark /><span className="shell-label">{home.name}</span></>
  return <>
    <nav ref={navigation} className="console-nav" aria-label="主导航"
      onPointerLeave={event => {
        cancelCollapse()
        delete event.currentTarget.dataset.collapsed
      }}>
      <div className="shell-brand">
        {onSelect
          ? <Button variant="ghost" data-motion-press="none" className="shell-brand-link" aria-label={home.label}
            onClick={() => selectDestination(home.to)}>{brand}</Button>
          : <Link to={home.to} className="shell-brand-link" aria-label={home.label} onClick={() => selectDestination(home.to)}>{brand}</Link>}
      </div>
      <div className="shell-scroll" ref={lane}>
        {sections.map(([group, items]) => <Fragment key={group}>
          {group && <div className="shell-group"><span className="shell-label">{group}</span></div>}
          {items.map(([to, label, icon]) => {
            const content = <><ShellIcon name={icon} /><span className="shell-label">{label}</span></>
            return onSelect
              ? <Button key={to} variant="ghost" data-motion-press="none" className="ui-nav-item shell-item" title={label} aria-label={label}
                aria-current={to === current ? 'page' : undefined}
                onClick={() => selectDestination(to)}>{content}</Button>
              : <Destination key={to} to={to} className="shell-item" title={label} aria-label={label}
                onClick={() => selectDestination(to)}>{content}</Destination>
          })}
        </Fragment>)}
      </div>
      <div className="shell-foot">
        {commands.map(({ label, icon, title, dialog, disabled, onSelect }) =>
          <Button key={label} variant="ghost" data-motion-press="none" className="ui-nav-item shell-item" disabled={disabled}
            title={title ?? label} aria-label={title ?? label} aria-haspopup={dialog ? 'dialog' : undefined}
            onClick={onSelect}><Icon className="shell-icon" name={icon} /><span className="shell-label">{label}</span></Button>)}
      </div>
    </nav>
    <div className="shell-backdrop" aria-hidden="true" onClick={collapse} />
  </>
}

interface RouteState {
  destination: string
  resolved?: string
  name: string
  layout?: Pick<PageFrameProps, 'width' | 'bleed'> & { compactLines?: boolean }
}

function RouteViewport({ route, children, embedded }: { route: RouteState; children: ReactNode; embedded: boolean }) {
  const content = useRef<HTMLDivElement>(null)
  const previousDestination = useRef<string | undefined>(undefined)
  const { name, layout, destination, resolved } = route
  useLayoutEffect(() => watchLayout(content.current!), [])
  useLayoutEffect(() => {
    const page = content.current!
    const switching = previousDestination.current !== undefined && previousDestination.current !== destination
    page.dataset.routeWaiting = switching ? 'switching' : ''
    page.inert = true
    if (destination !== resolved) return
    page.scrollTo({ top: 0, behavior: 'instant' })
    previousDestination.current = destination
    return revealReadyRoute(page, embedded ? undefined : openStartupShell, { switching })
  }, [destination, resolved, embedded])

  return <ScrollEdge className="console-route-viewport">
    <PageFrame width={layout?.width ?? 'wide'} bleed={layout?.bleed} className="console-route" ref={content}
      data-page={name} data-compact-lines={layout?.compactLines || undefined}>{children}</PageFrame>
  </ScrollEdge>
}

export interface AppShellProps {
  navigation: NavigationProps
  route: RouteState
  children: ReactNode
  dialogs?: ReactNode
}

/** The embedded workspace has local navigation, with no second main landmark or global wheel listener. */
export function AppShell({ navigation, route, children, dialogs }: AppShellProps) {
  const embedded = Boolean(navigation.onSelect)
  useSmoothScrolling(!embedded)
  useEffect(() => embedded ? undefined : trackScrollbarEdge(), [embedded, navigation.current])
  const viewport = <RouteViewport route={route} embedded={embedded}>{children}</RouteViewport>
  const screen = embedded ? <div className="console-main">{viewport}</div>
    : <main className="console-main" id="main-content" tabIndex={-1}>{viewport}</main>
  return <div className="console-layout" data-embedded={embedded || undefined}>
    {!embedded && <NavItem href="#main-content" className="console-skip">跳到主要内容</NavItem>}
    <Navigation {...navigation} />
    {screen}
    {dialogs}
  </div>
}

/** 路由入场允许交互后聚焦，调用方在目标变更或卸载时取消等待。 */
export function focusAfterRouteEntrance(
  target: HTMLElement,
  focus: (target: HTMLElement) => void = element => element.focus(),
): (() => void) | undefined {
  const route = target.closest<HTMLElement>('.console-route')
  if (!route?.inert) {
    focus(target)
    return
  }

  const observer = new MutationObserver(() => {
    if (route.inert) return
    observer.disconnect()
    if (target.isConnected && route.contains(target)) focus(target)
  })
  observer.observe(route, { attributes: true, attributeFilter: ['inert'] })
  return () => observer.disconnect()
}
