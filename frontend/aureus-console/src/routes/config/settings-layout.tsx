import { useEffect, useRef, type KeyboardEvent, type ReactNode } from 'react'

import { Button, IconButton, ScrollEdge, SearchField, Stack } from '../../ui'
import type { Match } from './destinations'
import { FieldHelp } from './field-help'

interface SettingsLayoutProps {
  tabs: readonly { key: string; title: string; description: string }[]
  selected: string
  selectSection: (key: string) => void
  draftCounts: ReadonlyMap<string, number>
  searchLabel: string
  search: string
  setSearch: (value: string) => void
  matches: Match[]
  locate: (match: Match) => void
  busy: boolean
  notice: ReactNode
  sectionActions: ReactNode
  children: ReactNode
}

export function SettingsLayout({ tabs, selected, selectSection, draftCounts, searchLabel, search,
  setSearch, matches, locate, busy, notice, sectionActions, children }: SettingsLayoutProps) {
  const section = tabs.find(tab => tab.key === selected)
  const searchInput = useRef<HTMLInputElement>(null)
  const results = useRef<HTMLDivElement>(null)
  const tabList = useRef<HTMLElement>(null)
  useEffect(() => {
    tabList.current?.querySelector<HTMLElement>('[aria-current="true"]')
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [selected, tabs])
  const searchState = search.trim()
    ? matches.length ? `找到 ${matches.length} 项设置。` : '没有匹配的设置，可清空搜索返回。' : ''

  function clearSearch() {
    setSearch('')
    searchInput.current?.focus()
  }

  const searchKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    const buttons = Array.from(results.current?.querySelectorAll<HTMLButtonElement>('button[data-result]') ?? [])
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
    if (event.key === 'Escape' && search) clearSearch()
    else if (event.key === 'Enter' && event.target === searchInput.current && matches[0]) locate(matches[0])
    else if (event.key === 'ArrowDown' && buttons[index + 1]) buttons[index + 1].focus()
    else if (event.key === 'ArrowUp' && index >= 0) (buttons[index - 1] ?? searchInput.current)?.focus()
    else return
    event.preventDefault()
  }

  return <div className="full-config-workarea cfg-layout">
    <aside id="cf-sidebar" className="config-sidebar cfg-sidebar card" onKeyDown={searchKeyDown}>
      <form className="cfg-search" role="search" autoComplete="off" onSubmit={event => event.preventDefault()}>
        <label className="ui-sr-only" htmlFor="cf-search">{searchLabel}</label>
        <SearchField id="cf-search" ref={searchInput} name="settings-search" autoComplete="off" disabled={busy} value={search}
          aria-label={searchLabel} aria-controls="cf-search-results" placeholder={searchLabel}
          onChange={event => setSearch(event.target.value)} />
        <IconButton size="sm" icon="close" hidden={!search} disabled={busy} onClick={clearSearch} label="清空设置搜索" />
      </form>
      <div id="cf-search-state" className="cfg-search-state" role="status">{searchState}</div>
      <div id="cf-search-results" ref={results} className="cfg-search-results" hidden={!matches.length}
        role="region" aria-label="设置搜索结果">
        {matches.map(match => {
          return <Button variant="ghost" data-motion-press="none" type="button" data-result key={match.key} className="nav-item" disabled={busy} onClick={() => locate(match)}>
            <span>{match.title}</span>
            <span className="cfg-path">{[...match.path, match.key].join(' · ')}</span>
          </Button>
        })}
      </div>
      <ScrollEdge><nav ref={tabList} className="cfg-tabs config-sections" aria-label="设置分区">
        {tabs.map(({ key, title }) => {
          const drafts = draftCounts.get(key) ?? 0
          return <Button variant="ghost" data-motion-press="none" type="button" key={key} className="nav-item" aria-current={selected === key}
            aria-disabled={selected === key} disabled={busy} onClick={() => selectSection(key)}>
            <span>{title}</span>{drafts ? <span className="count">改了 {drafts} 项</span> : null}
          </Button>
        })}
      </nav></ScrollEdge>
    </aside>
    <ScrollEdge className="qq-settings-detail-column cfg-detail-column">
      <fieldset id="cf-details" className="qq-settings-fields cfg-details" role="region" aria-label="设置项"
        tabIndex={0} disabled={busy}>
        <legend className="console-sr-only">配置字段</legend>
        <Stack className="config-detail-stack">
          {notice}
          <div className="card">
            <div className="card-head cfg-section-head">
              <h3><FieldHelp id="config-section-help" title={section?.title ?? '设置'}>{section?.description}普通设置自动保存，生效时间见各项说明。</FieldHelp></h3>
              {sectionActions}
            </div>
            <section className="cfg-section-body" aria-label={section?.title}>
              {children}
            </section>
          </div>
        </Stack>
      </fieldset>
    </ScrollEdge>
  </div>
}
