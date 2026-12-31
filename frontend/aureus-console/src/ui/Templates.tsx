import { createContext, useContext, useId, useLayoutEffect, useRef, useState, type FormEventHandler, type ReactNode, type Ref, type UIEventHandler } from 'react'
import { createPortal } from 'react-dom'

import { IconButton } from './Button'
import { Card } from './Card'
import { Drawer } from './Drawer'
import { LoadingDots } from './Feedback'
import { Grid } from './Grid'
import { Inline } from './Inline'
import { RecordList } from './ListRow'
import { useStartupPage } from './motion/startup'
import { focusPanelContent } from './motion/controller'
import { resetPanelLayout } from './motion/layout'
import { revealPanel } from './motion/updates'
import { PageFrameContext } from './PageFrame'
import { PageHeader } from './PageHeader'
import { reserveReadingSpace, ScrollEdge } from './ScrollEdge'
import { Stack } from './Stack'
import { PanelOutlet } from './Tabs'
import './templates.css'

interface PageSlots {
  title: string
  headingId?: string
  actions?: ReactNode
  tools?: ReactNode
  feedback?: ReactNode
  dialogs?: ReactNode
}

export interface DirectoryDetailProps {
  directory: ReactNode
  detail: ReactNode
  onBack: () => void
  backLabel?: string
  placeholder?: ReactNode
}

/** Keep the directory mounted across selection. On narrow screens the back command
 * replaces the hidden directory in the tab order and restores the invoking control. */
export function DirectoryDetail({ directory, detail, onBack, backLabel = '返回列表', placeholder }: DirectoryDetailProps) {
  const active = detail != null && detail !== false
  const wasActive = useRef(active)
  const origin = useRef<HTMLElement>(null)
  const back = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const detailPanel = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (active === wasActive.current) return
    wasActive.current = active
    if (active && back.current?.getClientRects().length) back.current.focus()
    else if (!active && (document.activeElement === document.body || back.current === document.activeElement)) {
      const target = origin.current
      if (target?.isConnected && !target.matches(':disabled')) target.focus()
      else list.current?.focus()
    }
    if (active && detailPanel.current) return revealPanel(detailPanel.current)
  }, [active])
  return <div className="ui-directory">
    <div className="ui-directory-panes" data-detail={active || undefined}>
      <div className="ui-directory-list" ref={list} tabIndex={-1}
        onFocusCapture={event => { origin.current = event.target }}>{directory}</div>
      <div className="ui-directory-detail" ref={detailPanel}>
        {active ? <>
          <IconButton ref={back} className="ui-directory-back" icon="chevronLeft" label={backLabel} onClick={onBack} />
          {detail}
        </> : placeholder}
      </div>
    </div>
  </div>
}

export interface FixedToolbarProps {
  label: string
  toolbar: ReactNode
  children: ReactNode
  footer?: ReactNode
  bodyRef?: Ref<HTMLDivElement>
  onScroll?: UIEventHandler<HTMLDivElement>
  busy?: boolean
  live?: 'polite' | 'off'
  fill?: boolean
}

export function FixedToolbar({ label, toolbar, children, footer, bodyRef, onScroll, busy, live, fill }: FixedToolbarProps) {
  return <div className="ui-fixed-toolbar" data-fill={fill || undefined}>
    {toolbar}
    <ScrollEdge fill>
      <div ref={bodyRef} className="ui-toolbar-body" role="region" aria-label={label} tabIndex={0}
        onScroll={onScroll} data-managed-scroll={onScroll ? '' : undefined} aria-busy={busy} aria-live={live}>{children}</div>
    </ScrollEdge>
    {footer}
  </div>
}

interface FeedPosition {
  top: number
  bottom: number
}

/** 时间线和消息流的唯一子元素都是纵向排列的内容容器。 */
export function clearFeedSpace(area: HTMLElement): void {
  const feed = area.firstElementChild as HTMLElement | null
  if (!feed?.style.minBlockSize) return
  feed.style.minBlockSize = ''
  feed.style.justifyContent = ''
}

export function restoreShorterFeed(area: HTMLElement, saved: FeedPosition): boolean {
  clearFeedSpace(area)
  const feed = area.firstElementChild as HTMLElement | null
  const range = area.scrollHeight - area.clientHeight
  if (!feed || range >= saved.top + saved.bottom) return false
  if (range < saved.bottom) {
    // 用视口高度加原距底距离作下限，已有的内容高度和留白不会重复计入。
    feed.style.minBlockSize = `calc(100% + ${saved.bottom}px)`
    feed.style.justifyContent = 'flex-end'
  }
  area.scrollTo({ top: Math.max(0, range - saved.bottom), behavior: 'instant' })
  return true
}

export interface BoardProps {
  children: ReactNode
}

/** No wrapper around individual cards. Preserve their source order and measurement boxes. */
export function Board({ children }: BoardProps) {
  return <Grid minItemWidth="20rem" gap="lg">{children}</Grid>
}

export type SettingsPageProps = PageSlots & {
  children: ReactNode
  headingRef?: Ref<HTMLHeadingElement>
} & ({
  workbench: true
  subpage?: ReactNode
  draftStatus?: ReactNode
} | { workbench?: false; subpage?: never; draftStatus?: never })

export function SettingsPage({ title, headingId, headingRef, workbench, actions, draftStatus,
  subpage, tools, feedback, dialogs, children }: SettingsPageProps) {
  const id = useId()
  const heading = headingId ?? id
  const section = useRef<HTMLElement>(null)
  const showingSubpage = Boolean(subpage)
  const previousSubpage = useRef(false)
  useLayoutEffect(() => {
    if (previousSubpage.current === showingSubpage) return
    previousSubpage.current = showingSubpage
    // 子页共用当前路由，切换时只清除外层的阅读留白和滚动位置，保留设置详情的位置。
    const viewport = section.current?.closest<HTMLElement>('.console-route')
    if (!viewport) return
    reserveReadingSpace(viewport, 0)
    viewport.scrollTo({ top: 0, behavior: 'instant' })
  }, [showingSubpage])
  return <>
    {subpage}
    <section ref={section} className={workbench ? 'full-config-settings' : 'ui-template'}
      aria-labelledby={heading} hidden={showingSubpage}>
      <PageHeader title={title} headingId={heading} headingRef={headingRef}
        className={workbench ? 'ui-resource-heading full-config-head-row' : undefined}
        actions={workbench && actions ? <Inline className="config-toolbar config-head-actions">{actions}</Inline> : actions} />
      {draftStatus && <span className="config-draft-status" role="status">{draftStatus}</span>}
      {tools}
      {children}
      {feedback && <div className={workbench ? 'config-feedback' : 'ui-template-feedback'}>{feedback}</div>}
      {dialogs}
    </section>
  </>
}

type WorkbenchProps = PageSlots & {
  workbench: true
  panelFeedback?: boolean
  panel: ReactNode
}

export type ResourcePageProps = WorkbenchProps | PageSlots & {
  workbench?: false
  subtitle?: ReactNode
  headerFeedback?: ReactNode
  list: ReactNode
  listLabel?: string
  empty?: ReactNode
  paging?: ReactNode
  drawer?: { title: string; content: ReactNode; onClose: () => void }
} & ({
  detail: ReactNode
  onBack: () => void
  backLabel?: string
  placeholder?: ReactNode
} | {
  detail?: never
  onBack?: never
  backLabel?: never
  placeholder?: never
})

const FeedbackSlot = createContext<HTMLDivElement | null | undefined>(undefined)

/** Keep the panel's live region and retry action mounted together, even when routed to the heading. */
export function WorkbenchFeedback({ children }: { children: ReactNode }) {
  const target = useContext(FeedbackSlot)
  // Wait for the heading ref instead of mounting a receipt twice on first render.
  return target ? createPortal(children, target) : target === null ? null : children
}

export function ResourcePage(props: ResourcePageProps) {
  const id = useId()
  const [slot, setSlot] = useState<HTMLDivElement | null>(null)
  const { title, headingId, actions, tools, feedback, dialogs } = props
  if (props.workbench) return <section className="ui-workbench" aria-labelledby={headingId ?? id}>
    <div className="ui-workbench-header">
      <PageHeader title={title} headingId={headingId ?? id}
        className={props.panelFeedback ? 'ui-resource-heading' : undefined}
        actions={props.panelFeedback ? <><div className="ui-workbench-feedback" ref={setSlot} />{actions}</> : actions} />
      {tools}
      {feedback}
    </div>
    <ScrollEdge fill><PanelOutlet><FeedbackSlot value={props.panelFeedback ? slot : undefined}>{props.panel}</FeedbackSlot></PanelOutlet></ScrollEdge>
    {dialogs}
  </section>
  const { subtitle, headerFeedback, list, listLabel, paging, empty, detail, drawer, onBack, backLabel, placeholder } = props
  const directory = <Stack>
    {tools}
    {empty || (listLabel ? <RecordList label={listLabel}>{list}</RecordList> : list)}
    {paging}
  </Stack>
  return <section className="ui-template" aria-labelledby={headingId ?? id}>
    <PageHeader title={title} subtitle={subtitle} headingId={headingId ?? id}
      className={headerFeedback ? 'ui-resource-heading' : undefined}
      actions={headerFeedback ? <><div className="ui-resource-feedback">{headerFeedback}</div>{actions}</> : actions} />
    {feedback}
    {onBack ? <DirectoryDetail directory={directory} detail={detail} onBack={onBack}
      placeholder={placeholder} backLabel={backLabel} /> : directory}
    {drawer && <Drawer open title={drawer.title} onOpenChange={drawer.onClose}
      actions={<IconButton icon="close" label="关闭" onClick={drawer.onClose} />}>{drawer.content}</Drawer>}
    {dialogs}
  </section>
}

export type DashboardPageProps = PageSlots & (
  { cards: ReactNode; panel?: ReactNode } | { cards?: never; panel: ReactNode }
)

export function DashboardPage({ title, headingId, actions, tools, feedback, cards, panel, dialogs }: DashboardPageProps) {
  const id = useId()
  return <section className="ui-template" aria-labelledby={headingId ?? id}>
    <PageHeader title={title} headingId={headingId ?? id} actions={actions} />
    {tools}
    {feedback}
    {cards != null && <Board>{cards}</Board>}
    {panel}
    {dialogs}
  </section>
}

type StreamProps = Pick<FixedToolbarProps, 'onScroll' | 'busy' | 'live' | 'fill'> & {
  mode?: 'feed'
  feedLabel?: string
  feed: ReactNode
  feedRef?: Ref<HTMLDivElement>
  activity?: ReactNode
} & ({ composer?: ReactNode; footer?: never } | { composer?: never; footer?: ReactNode }) & ({
  directory: ReactNode
  selected: boolean
  onBack: () => void
} | { directory?: never; selected?: never; onBack?: never })

export type ConversationPageProps = PageSlots & (StreamProps | {
  mode: 'workspace'
  headingRef?: Ref<HTMLHeadingElement>
  children: ReactNode
})

/** Reserve space at the end of the scroll range, including any active feedback. */
function measureComposer(footer: HTMLDivElement) {
  const toolbar = footer.parentElement!
  const measure = () => toolbar.style.setProperty('--composer-height', footer.offsetHeight + 'px')
  measure()
  const observer = new ResizeObserver(measure)
  observer.observe(footer)
  return () => {
    observer.disconnect()
    toolbar.style.removeProperty('--composer-height')
  }
}

export function ConversationPage(props: ConversationPageProps) {
  const { title, headingId, actions, feedback, dialogs } = props
  const id = useId()
  const workspace = useRef<HTMLElement>(null)
  const previousTitle = useRef(title)
  useLayoutEffect(() => {
    const changed = previousTitle.current !== title
    previousTitle.current = title
    const page = workspace.current
    if (changed && page) {
      resetPanelLayout(page)
      return focusPanelContent(page, page.querySelectorAll(':scope > :is(.ui-shortcuts, .ui-threads, .ui-text)'))
    }
  }, [title])
  if (props.mode === 'workspace') return <section ref={workspace} className="ui-template ui-template-stream" data-fill="true"
    aria-labelledby={headingId ?? id}>
    <PageHeader title={title} headingId={headingId ?? id} headingRef={props.headingRef} actions={actions} />
    {feedback}
    {props.tools}
    {props.children}
    {dialogs}
  </section>
  const { feedLabel, feed, feedRef, onScroll, busy, live, fill, tools, activity, composer, directory, selected, onBack } = props
  const footer = <>{activity}{composer ?? props.footer}</>
  const stream = <FixedToolbar label={feedLabel ?? title + '内容'} bodyRef={feedRef} toolbar={tools}
    onScroll={onScroll} busy={busy} live={live} fill={fill}
    footer={fill && composer != null
      ? <div className="ui-floating-composer" ref={measureComposer}>{footer}</div>
      : footer}>{feed}</FixedToolbar>
  return <section className="ui-template ui-template-stream" data-fill={fill || undefined}
    data-inset={fill || undefined} aria-labelledby={headingId ?? id}>
    <PageHeader title={title} headingId={headingId ?? id} actions={actions} />
    {feedback}
    {onBack ? <DirectoryDetail directory={directory} detail={selected ? stream : null}
      backLabel="返回会话" onBack={onBack} /> : stream}
    {dialogs}
  </section>
}

export interface TaskPageProps extends PageSlots {
  pending?: boolean
  standalone?: boolean
  announcement?: 'status' | 'alert'
  mark?: ReactNode
  onSubmit?: FormEventHandler<HTMLFormElement>
  children?: ReactNode
}

export function TaskPage({ title, headingId, mark, standalone = false, pending, announcement, onSubmit, children,
  actions, tools, feedback, dialogs }: TaskPageProps) {
  const generatedId = useId()
  const id = headingId ?? generatedId
  const framed = useContext(PageFrameContext)
  const ownsFrame = standalone && !framed
  const ref = useStartupPage<HTMLDivElement>(ownsFrame && !pending)
  if (pending) {
    const status = <LoadingDots label={title} />
    return framed ? <>{status}{dialogs}</> : <main className="ui-task-frame">{status}{dialogs}</main>
  }
  const card = <Card ref={ref} className="ui-template ui-template-task" role={announcement ?? 'region'} aria-labelledby={id}>
    <PageHeader title={<>{mark}{title}</>} headingId={id} />
    {tools}
    {onSubmit ? <form className="ui-task-form" aria-labelledby={id} onSubmit={onSubmit}>{children}</form> : children}
    {feedback}
    {actions && <Inline justify="end">{actions}</Inline>}
    {!ownsFrame && dialogs}
  </Card>
  return ownsFrame ? <main className="ui-task-frame" aria-labelledby={id}>{card}{dialogs}</main> : card
}
