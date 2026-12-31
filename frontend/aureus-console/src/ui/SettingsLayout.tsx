import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import { Button } from './Button'
import { Card } from './Card'
import { Text } from './Composites'
import { Icon } from './icons/Icon'
import { PickerPanel } from './Picker'
import { ScrollEdge } from './ScrollEdge'
import { SearchField } from './SearchField'
import { revealPanel } from './motion/updates'
import { useReadingPosition } from './reading'
import { Stack } from './Stack'
import { useTabIndicator } from './Tabs'
import './settings-layout.css'

export interface SettingsMatch {
  key: string
  title: string
  path: readonly string[]
}

export interface SettingsLayoutProps<Result extends SettingsMatch = SettingsMatch> {
  embedded?: boolean
  idPrefix?: string
  tabs: readonly { key: string; title: string; description?: string }[]
  selected: string
  selectSection: (key: string) => void
  draftCounts: ReadonlyMap<string, number>
  searchLabel: string
  search: string
  setSearch: (value: string) => void
  matches: readonly Result[]
  locate: (match: Result) => void
  busy: boolean
  sectionTitle?: ReactNode
  sectionActions?: ReactNode
  children: ReactNode
}

export function SettingsLayout<Result extends SettingsMatch>({ embedded, idPrefix, tabs, selected, selectSection, draftCounts,
  searchLabel, search, setSearch, matches, locate, busy, sectionTitle, sectionActions, children }: SettingsLayoutProps<Result>) {
  const generated = useId()
  const id = idPrefix ?? generated
  const section = tabs.find(tab => tab.key === selected)
  const searchInput = useRef<HTMLInputElement>(null)
  const [searchFocused, setSearchFocused] = useState(false)
  const indicator = useTabIndicator<HTMLElement>(selected,
    tabs.map(tab => `${tab.title}:${draftCounts.get(tab.key) ?? 0}`).join('|'), ':scope > [aria-current="true"]')
  const tabList = indicator.ref
  const details = useRef<HTMLDivElement>(null)
  const previous = useRef(selected)
  useReadingPosition(details, 'settings:' + id + ':' + selected)
  useLayoutEffect(() => {
    const list = tabList.current
    const active = list?.querySelector<HTMLElement>('[aria-current="true"]')
    if (!list || !active) return
    // Only move this directory. A gallery preview must not scroll the outer editor.
    const target = active.getBoundingClientRect()
    const view = list.getBoundingClientRect()
    list.scrollBy({
      left: Math.min(0, target.left - view.left) || Math.max(0, target.right - view.right),
      top: Math.min(0, target.top - view.top) || Math.max(0, target.bottom - view.bottom),
    })
  }, [selected, tabList])
  useLayoutEffect(() => {
    const changed = selected !== previous.current
    previous.current = selected
    if (changed && details.current) return revealPanel(details.current)
  }, [selected])
  const searchState = search.trim()
    ? matches.length ? `找到 ${matches.length} 项设置。` : '没有匹配的设置，可清空搜索返回。' : ''
  const open = searchFocused && !!searchState && !busy

  function clearSearch() {
    setSearch('')
    searchInput.current?.focus()
  }

  function choose(match: Result) {
    locate(match)
    setSearch('')
  }

  const searchKeyDown = (event: KeyboardEvent<HTMLFormElement>) => {
    if (busy || event.nativeEvent.isComposing) return
    const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button[data-result]'))
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
    if (event.key === 'Escape' && search) clearSearch()
    else if (event.key === 'Enter' && event.target === searchInput.current && matches[0]) choose(matches[0])
    else if (event.key === 'ArrowDown' && buttons[index + 1]) buttons[index + 1].focus()
    else if (event.key === 'ArrowUp' && index >= 0) (buttons[index - 1] ?? searchInput.current)?.focus()
    else return
    event.preventDefault()
  }

  const layout = <div className="full-config-workarea cfg-layout">
    <aside id={`${id}-sidebar`} className="config-sidebar">
      <form className="cfg-search" role="search" autoComplete="off" onSubmit={event => event.preventDefault()}
        onKeyDown={searchKeyDown} onFocus={() => setSearchFocused(true)}
        onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setSearchFocused(false) }}>
        <label className="ui-sr-only" htmlFor={`${id}-search`}>{searchLabel}</label>
        <SearchField id={`${id}-search`} ref={searchInput} name="settings-search" autoComplete="off" disabled={busy} value={search}
          role="combobox" aria-autocomplete="list" aria-expanded={open} aria-label={searchLabel}
          aria-controls={`${id}-search-results`} placeholder={searchLabel}
          onChange={event => setSearch(event.target.value)} />
        {search && <span role="button" aria-label="清空设置搜索" tabIndex={busy ? -1 : 0} aria-disabled={busy}
          onClick={busy ? undefined : clearSearch} onKeyDown={event => {
            if (busy || !['Enter', ' '].includes(event.key)) return
            event.preventDefault()
            clearSearch()
          }}>
          <Icon name="close" />
        </span>}
        <div className="cfg-search-results ui-picker" hidden={!open}>
          <PickerPanel id={`${id}-search-results`} label="设置搜索结果"
            header={<div id={`${id}-search-state`} className="cfg-search-state" role="status">{searchState}</div>}>
            {matches.map(match => <Button variant="ghost" data-motion-press="none" key={match.key} data-result
              role="option" tabIndex={-1} className="nav-item" disabled={busy} onClick={() => choose(match)}>
              <span>{match.title}</span>
              <span className="cfg-path">
                {match.path.map((segment, index) => <span key={index}>{segment}</span>)}
                <code>{match.key}</code>
              </span>
            </Button>)}
          </PickerPanel>
        </div>
      </form>
      <ScrollEdge className="cfg-tab-column"><nav {...indicator} className="cfg-tabs config-sections" aria-label="设置分区">
        <span className="ui-tab-indicator" aria-hidden="true" />
        {tabs.map(({ key, title }) => {
          const drafts = draftCounts.get(key) ?? 0
          return <Button variant="ghost" data-motion-press="none" type="button" key={key} className="nav-item" aria-current={selected === key}
            aria-disabled={selected === key} disabled={busy} onClick={() => selectSection(key)}>
            <span>{title}</span>{drafts ? <span className="count">改了 {drafts} 项</span> : null}
          </Button>
        })}
      </nav></ScrollEdge>
    </aside>
    <Card className="cfg-detail-card">
      <ScrollEdge className="cfg-detail-column">
        <div ref={details} id={`${id}-details`} className="cfg-details" role="region" aria-label="设置项" tabIndex={0}>
          <fieldset disabled={busy}>
            <legend className="ui-sr-only">配置字段</legend>
            <Stack className="config-detail-stack">
              <div className="cfg-section-head">
                <h3>{sectionTitle ?? section?.title}</h3>
                {sectionActions}
                {section?.description && <Text>{section.description}</Text>}
              </div>
              <section className="cfg-section-body" aria-label={section?.title}>
                {children}
              </section>
            </Stack>
          </fieldset>
        </div>
      </ScrollEdge>
    </Card>
  </div>
  return embedded ? <div className="full-config-settings" data-embedded-settings>{layout}</div> : layout
}
