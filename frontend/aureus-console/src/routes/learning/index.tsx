import { lazy, Suspense, useState } from 'react'

import { LoadingDots, ResourcePage, Tabs } from '../../ui'
import { learningTab, useLearningSearchParams, type LearningTab } from './learning-search'

const Overview = lazy(() => import('./overview'))
const Emoji = lazy(() => import('./emoji'))
const Expression = lazy(() => import('./expression'))
const Jargon = lazy(() => import('./jargon'))

const panes = {
  overview: { label: '文本学习', Component: Overview },
  emoji: { label: '表情包', Component: Emoji },
  expression: { label: '表达方式', Component: Expression },
  jargon: { label: '黑话', Component: Jargon },
} as const

export default function LearningWorkbench() {
  const [params, update] = useLearningSearchParams()
  const tab = learningTab(params.get('tab'))
  const readingScope = tab === 'expression'
    ? JSON.stringify([params.get('expressionView') || 'list', params.get('expressionScope') || ''])
    : tab === 'jargon' ? params.get('jargonSource') || '' : ''
  const [overviewVisited, setOverviewVisited] = useState(tab === 'overview')
  if (tab === 'overview' && !overviewVisited) setOverviewVisited(true)
  return <ResourcePage workbench panelFeedback title="学习" headingId="learning-title"
    panel={<Tabs value={tab} readingScope={readingScope} data-card-viewport="" data-fill={tab === 'emoji' || undefined} aria-label="学习"
      onValueChange={value => update(search => search.set('tab', value))}
      items={(Object.keys(panes) as LearningTab[]).map(id => {
        const { label, Component } = panes[id]
        return { id, label, content: (id === tab || (id === 'overview' && overviewVisited))
          ? <Suspense fallback={<LoadingDots label={'正在打开' + label + '…'} />}><Component /></Suspense> : null }
      })} />} />
}
