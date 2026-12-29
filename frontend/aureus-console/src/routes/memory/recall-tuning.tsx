import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ButtonLabel, LoadingDots, DecisionButton, IconButton, Field, Inline, Input, ScrollEdge, SearchField, Select } from '../../ui'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { configError, configKey } from '../config/config-data'
import { AuditPager } from './audit-pager'
import { MemoryPageHeader } from './memory-page'
import { TEXT_MEMORY_PATH } from './paths'
import { RecallPreview } from './recall-preview'
import { applyTuning, browseTuningFacts, buildTuningSample, compareTuning, type TuningComparison, type TuningDraft, type TuningFact } from './recall-tuning-data'

type Outcome = { phase: 'idle' | 'comparing' | 'applying' }
  | { phase: 'compared'; comparison: TuningComparison }
  | { phase: 'done'; running: number; saved: number; restart: boolean }
  | { phase: 'failed'; message: string }
type FactPage = { search: string; page: number; items: TuningFact[]; total: number }
const emptyDraft = (): TuningDraft => ({ keywords: '', facts: [] })

function ComparisonResults({ comparison, drafts, candidate, choose }: {
  comparison: TuningComparison; drafts: TuningDraft[]; candidate?: number; choose: (limit: number) => void
}) {
  const { report, sample } = comparison
  return <fieldset>
    <legend>本次比较结果</legend>
    <p>{report.coverage}</p>
    <p>当前运行值：{report.running} 条。下次启动的已保存值：{report.saved} 条。</p>
    <p>共比较 {sample.cases.length} 个查询。多返回的条数只是可能增加的阅读代价，不代表整体质量提升。</p>
    <ul>{report.results.map(result => <li key={result.limit}>
      <strong>{result.is_running ? '当前运行值' : '候选值'}：{result.limit} 条</strong>
      {sample.candidates.includes(result.limit) && <label><Input type="radio" name="tuning-candidate"
        checked={candidate === result.limit} onChange={() => choose(result.limit)} />选用 {result.limit} 条</label>}
      <p>命中 {result.found_total} 条期望资料；共返回 {result.result_count_total} 条；{result.empty_cases} 个查询没有结果。
        {!result.is_running && ` 比运行值${result.found_delta > 0 ? `多命中 ${result.found_delta} 条` : result.found_delta < 0
          ? `少命中 ${-result.found_delta} 条` : '未多命中期望资料'}，返回条数变化 ${result.result_count_delta}。`}</p>
      <ol>{result.cases.map((entry, index) => {
        const rank = new Map(entry.found.map(hit => [hit.key, hit.rank]))
        return <li key={index}>样本 {index + 1}（{sample.cases[index].keywords.join('、')}）：{entry.result_count ? `返回 ${entry.result_count} 条` : '没有结果'}
          <ul className="console-audit-event">{drafts[index].facts.map(fact => <li key={fact.key}>
            {fact.text}：{rank.has(fact.key) ? `第 ${rank.get(fact.key)} 名` : '未命中'}
          </li>)}</ul>
        </li>
      })}</ol>
    </li>)}</ul>
  </fieldset>
}

export function RecallTuning({ back }: { back: () => void }) {
  const client = useQueryClient()
  const title = useRef<HTMLHeadingElement>(null)
  const action = useRef<AbortController>(null)
  const catalog = useRef<AbortController>(null)
  const [drafts, setDrafts] = useState<TuningDraft[]>([emptyDraft()])
  const [limits, setLimits] = useState(['', '', ''])
  const [active, setActive] = useState(0)
  const [search, setSearch] = useState('')
  const [facts, setFacts] = useState<FactPage>()
  const [loading, setLoading] = useState(false)
  const [catalogError, setCatalogError] = useState('')
  const [outcome, setOutcome] = useState<Outcome>({ phase: 'idle' })
  const [candidate, setCandidate] = useState<number>()
  const applying = outcome.phase === 'applying'

  useEffect(() => {
    title.current?.focus()
    return () => { action.current?.abort(); catalog.current?.abort() }
  }, [])

  function clearComparison() {
    action.current?.abort()
    action.current = null
    setCandidate(undefined)
    setOutcome({ phase: 'idle' })
  }

  function editDrafts(next: TuningDraft[]) {
    clearComparison()
    setDrafts(next)
  }

  function clearFacts() {
    catalog.current?.abort()
    catalog.current = null
    setLoading(false)
    setFacts(undefined)
    setDrafts(current => current.map(draft => ({ ...draft, facts: [] })))
  }

  async function loadFacts(query: string, page: number) {
    catalog.current?.abort()
    const request = new AbortController()
    catalog.current = request
    setFacts(undefined)
    setCatalogError('')
    setLoading(true)
    try {
      const data = await browseTuningFacts(query, page, request.signal)
      if (!request.signal.aborted) setFacts({ search: query, page, ...data })
    } catch (error) {
      if (!request.signal.aborted) {
        if (error instanceof ApiError && [403, 409].includes(error.status)) {
          clearComparison()
          clearFacts()
        }
        setCatalogError(configError(error))
      }
    } finally {
      if (catalog.current === request) { catalog.current = null; setLoading(false) }
    }
  }

  async function compare() {
    if (action.current) return
    setCandidate(undefined)
    const request = new AbortController()
    action.current = request
    try {
      const sample = buildTuningSample(drafts, limits)
      setOutcome({ phase: 'comparing' })
      const comparison = await compareTuning(sample, request.signal)
      if (!request.signal.aborted) setOutcome({ phase: 'compared', comparison })
    } catch (error) {
      if (!request.signal.aborted) {
        if (error instanceof ApiError && [403, 404].includes(error.status)) clearFacts()
        setOutcome({ phase: 'failed', message: configError(error) })
      }
    } finally {
      if (action.current === request) action.current = null
    }
  }

  async function apply() {
    if (action.current || catalog.current || outcome.phase !== 'compared' || candidate === undefined) return
    const { comparison } = outcome
    const request = new AbortController()
    action.current = request
    setOutcome({ phase: 'applying' })
    try {
      const receipt = await applyTuning(comparison, candidate, request.signal)
      void client.invalidateQueries({ queryKey: configKey, exact: true })
      void client.invalidateQueries({ queryKey: queryKeys.overview, refetchType: 'none' })
      if (!request.signal.aborted) setOutcome({ phase: 'done', running: comparison.report.running, saved: receipt.saved, restart: receipt.restart_required })
    } catch (error) {
      if (!request.signal.aborted) {
        if (error instanceof ApiError && [403, 404, 409].includes(error.status)) clearFacts()
        const refused = error instanceof ApiError && [401, 403, 404, 409, 422].includes(error.status)
        setOutcome({ phase: 'failed', message: refused
          ? `未应用：${configError(error)} 请重新比较后再确认。`
          : `无法确认是否已保存：${configError(error)} 不会自动重发。请在设置中检查已保存值。` })
      }
    } finally {
      if (action.current === request) action.current = null
    }
  }

  function toggleFact(fact: TuningFact) {
    editDrafts(drafts.map((draft, index) => index !== active ? draft : { ...draft, facts: draft.facts.some(item => item.key === fact.key)
      ? draft.facts.filter(item => item.key !== fact.key) : [...draft.facts, fact] }))
  }

  return <section className="console-memory-home console-memory-subpage" aria-label="检索调优">
    <MemoryPageHeader current={TEXT_MEMORY_PATH} />
    <section className="console-memory-panel console-audit" aria-labelledby="tuning-title">
      <h2 ref={title} tabIndex={-1} id="tuning-title">检索调优</h2>
    <div><IconButton icon="chevronLeft" label="返回记忆检修" type="button" onClick={back} disabled={applying} /></div>
    <RecallPreview />
    <h3>显式查询条数比较</h3>
    <p>仅比较显式查询未指定条数时的默认值；不影响自然召回或指定条数的查询。只用当前获准的会话派生事实，不读聊天原文、不调用模型。</p>
    <fieldset disabled={applying} className="console-audit">
      <legend>查询样本（最多 5 个）</legend>
      {drafts.map((draft, index) => <section className="console-audit" key={index} aria-label={`样本 ${index + 1}`}>
        <div className="console-audit-actions">
          <label>样本 {index + 1} 的关键词<Input type="text" maxLength={62} value={draft.keywords}
            onChange={event => editDrafts(drafts.map((item, position) => position === index ? { ...item, keywords: event.target.value } : item))} /></label>
          <IconButton icon="trash" type="button" disabled={drafts.length === 1} onClick={() => {
            editDrafts(drafts.filter((_, position) => position !== index)); setActive(active === index ? 0 : active > index ? active - 1 : active)
          }} label={`移除样本 ${index + 1}`} />
        </div>
        <ul className="console-audit-event">{draft.facts.map(fact => <li key={fact.key}>{fact.text}{' '}
          <IconButton icon="unlink" label="移出样本" type="button" onClick={() => editDrafts(drafts.map((item, position) => position === index
            ? { ...item, facts: item.facts.filter(selected => selected.key !== fact.key) } : item))} /></li>)}</ul>
      </section>)}
      <div><IconButton icon="plus" label="添加查询样本" type="button" disabled={drafts.length >= 5} onClick={() => {
        editDrafts([...drafts, emptyDraft()]); setActive(drafts.length)
      }} /></div>
      <p>输入 1–3 个关键词，以空格分隔；每个样本选 1–5 条期望资料。</p>
      <form className="console-audit-actions" onSubmit={event => { event.preventDefault(); void loadFacts(search.trim(), 0) }}>
        <Field label="样本资料搜索"><SearchField value={search} maxLength={100} onChange={event => setSearch(event.target.value)} /></Field>
        <IconButton icon="search" label="查找可用资料" type="submit" />
        <Field label="将资料加入"><Select value={active} onChange={event => setActive(Number(event.target.value))}>
          {drafts.map((_, index) => <option key={index} value={index}>样本 {index + 1}</option>)}
        </Select></Field>
      </form>
      {loading && <LoadingDots label="正在读取可用资料…" />}
      {catalogError && <p role="alert">{catalogError}</p>}
      {facts && <>
        {facts.total === 0 && <p>没有可选的获准资料。可修改搜索词；无授权或已失效的资料不会列出。</p>}
        <ScrollEdge><div className="console-audit-list">{facts.items.map(fact => {
          const checked = drafts[active].facts.some(item => item.key === fact.key)
          return <label className="console-audit-record" key={fact.key}>
            <Input type="checkbox" checked={checked} disabled={!checked && drafts[active].facts.length >= 5} onChange={() => toggleFact(fact)} />{fact.text}
          </label>
        })}</div></ScrollEdge>
        {facts.total > 0 && <AuditPager label="可用资料分页" page={facts.page} total={facts.total} move={page => { void loadFacts(facts.search, page) }} />}
      </>}
    </fieldset>
    <form className="console-audit" onSubmit={event => { event.preventDefault(); void compare() }}>
      <fieldset disabled={applying} className="console-audit-actions">
        <legend>候选条数（1–20，最多 3 个）</legend>
        {limits.map((limit, index) => <label key={index}>候选 {index + 1}<Input type="number" min={1} max={20} step={1}
          value={limit} onChange={event => { clearComparison(); setLimits(limits.map((value, position) => position === index ? event.target.value : value)) }} /></label>)}
        <IconButton icon="compare" label="比较候选" type="submit" disabled={outcome.phase === 'comparing'} />
      </fieldset>
    </form>
    <div role="status">
      {outcome.phase === 'comparing' && <p>正在比较，本次比较不会保存设置…</p>}
      {outcome.phase === 'applying' && <p>正在复核并保存…</p>}
      {outcome.phase === 'done' && <p>已保存下次启动值：{outcome.saved} 条。当前运行值仍为 {outcome.running} 条。{outcome.restart ? '请重启 Aureus 使设置生效。' : '没有需要重启的更改。'}</p>}
    </div>
    {outcome.phase === 'failed' && <p role="alert">{outcome.message}</p>}
    {outcome.phase === 'compared' && <>
      <ComparisonResults comparison={outcome.comparison} drafts={drafts} candidate={candidate} choose={setCandidate} />
      <Inline gap="xs">
        <DecisionButton choice="confirm" label={candidate === undefined ? '确认应用' : `确认应用 ${candidate} 条`}
          type="button" disabled={candidate === undefined || loading} onClick={() => { void apply() }} />
        <ButtonLabel reserve={['20 条']}>{candidate !== undefined && `${candidate} 条`}</ButtonLabel>
      </Inline>
    </>}
    </section>
  </section>
}
