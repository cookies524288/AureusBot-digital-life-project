import { lazy, Suspense, useState } from 'react'

import { PageHeader, Tabs } from '../../ui'
import './learning.css'
import { learningTab, useLearningSearchParams, type LearningTab } from './learning-search'

const Overview = lazy(() => import('./overview'))
const Emoji = lazy(() => import('./emoji'))
const Expression = lazy(() => import('./expression'))
const Jargon = lazy(() => import('./jargon'))

const panes = {
  overview: { label: '总览与文本学习', Component: Overview },
  emoji: { label: '表情包', Component: Emoji },
  expression: { label: '表达方式', Component: Expression },
  jargon: { label: '黑话', Component: Jargon },
} as const

export default function LearningWorkbench() {
  const [params, update] = useLearningSearchParams()
  const tab = learningTab(params.get('tab'))
  const [overviewVisited, setOverviewVisited] = useState(tab === 'overview')
  if (tab === 'overview' && !overviewVisited) setOverviewVisited(true)
  return <section className="learning-workbench" aria-labelledby="learning-title">
    <PageHeader title="学习工作台" headingId="learning-title" />
    <Tabs className="learning-tabs" value={tab} aria-label="学习工作台" onValueChange={value => update(search => search.set('tab', value))}
      items={(Object.keys(panes) as LearningTab[]).map(id => {
        const { label, Component } = panes[id]
        return { id, label, content: (id === tab || (id === 'overview' && overviewVisited))
          ? <Suspense fallback={<p role="status">正在打开{label}…</p>}><Component /></Suspense> : null }
      })} />
  </section>
}
