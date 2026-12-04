import { useNavigate, useSearch } from '@tanstack/react-router'
import { useTranslation } from 'react-i18next'
import { lazy, Suspense, type KeyboardEvent, useEffect, useRef, useState } from 'react'

import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useMediaQuery } from '@/hooks/use-media-query'
import type { DataListView } from '@/hooks/useDataList'

import { ExpressionManagementPage, type ExpressionFilters } from '../expression'
import type { JargonFilters } from '../jargon'
const EmojiManagementPage = lazy(async () => ({ default: (await import('../emoji')).EmojiManagementPage }))
const JargonManagementPage = lazy(async () => ({ default: (await import('../jargon')).JargonManagementPage }))

export function LearningPage() {
  const { t } = useTranslation()
  const { tab } = useSearch({ from: '/protected/' })
  const navigate = useNavigate({ from: '/' })
  const isMobile = useMediaQuery('(max-width: 1023.98px)')
  const expressionView = useRef<DataListView<ExpressionFilters> | undefined>(undefined)
  const jargonView = useRef<DataListView<JargonFilters> | undefined>(undefined)
  const [emojiVisited, setEmojiVisited] = useState(tab === 'emoji')
  useEffect(() => {
    if (tab === 'emoji') setEmojiVisited(true)
  }, [tab])
  function moveTab(event: KeyboardEvent<HTMLDivElement>) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    const tabs = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')]
    const current = tabs.indexOf(event.target as HTMLButtonElement)
    if (current < 0) return
    const next = { ArrowRight: (current + 1) % tabs.length,
      ArrowLeft: (current + tabs.length - 1) % tabs.length, Home: 0, End: tabs.length - 1 }[event.key]
    if (next === undefined) return
    event.preventDefault()
    event.stopPropagation()
    if (current !== next) {
      const root = event.currentTarget.getRootNode() as Document | ShadowRoot
      const destination = (['expression', 'jargon', 'emoji'] as const)[next]
      const targetId = tabs[next].id
      void navigate({ to: '/', search: () => ({ tab: destination }) }).then(() => {
        requestAnimationFrame(() => root.getElementById(targetId)?.focus())
      })
    }
  }
  const browserHeader = (
    <TabsList onKeyDownCapture={moveTab} aria-label={t('sidebar.menu.learning')} className="w-auto shrink-0">
      <TabsTrigger value="expression" size="sm" className="min-w-0 px-3 text-xs">
        {t('sidebar.menu.expressionManagement')}
      </TabsTrigger>
      <TabsTrigger value="jargon" size="sm" className="min-w-0 px-3 text-xs">
        {t('sidebar.menu.slangManagement')}
      </TabsTrigger>
      <TabsTrigger value="emoji" size="sm" className="min-w-0 px-3 text-xs">
        {t('sidebar.menu.emojiManagement')}
      </TabsTrigger>
    </TabsList>
  )

  return (
    <Tabs
      value={tab}
      onValueChange={(value) => {
        if (value !== 'expression' && value !== 'jargon' && value !== 'emoji') {
          throw new Error(`未知的学习页签: ${value}`)
        }
        void navigate({ to: '/', search: () => ({ tab: value }) })
      }}
      className="flex h-full min-h-0 flex-col overflow-hidden"
    >
      {/* 手机页签独立于各业务页头。 */}
      {isMobile && (
        <div className="shrink-0 overflow-x-auto px-3 pt-3 sm:px-4">{browserHeader}</div>
      )}
      <TabsContent value="expression" className="mt-0 min-h-0 flex-1 overflow-hidden">
        <ExpressionManagementPage
          browserHeader={isMobile ? undefined : browserHeader}
          retainedView={expressionView}
        />
      </TabsContent>
      <TabsContent value="jargon" className="mt-0 min-h-0 flex-1 overflow-hidden">
        <Suspense fallback={<p role="status">正在打开黑话…</p>}>
        <JargonManagementPage
          browserHeader={isMobile ? undefined : browserHeader}
          retainedView={jargonView}
        />
        </Suspense>
      </TabsContent>
      {(emojiVisited || tab === 'emoji') && (
        <TabsContent
          value="emoji"
          forceMount
          className="mt-0 min-h-0 flex-1 overflow-hidden max-lg:overflow-y-auto data-[state=inactive]:hidden"
        >
          <Suspense fallback={<p role="status">正在打开表情包…</p>}>
          <EmojiManagementPage
            browserHeader={isMobile ? undefined : browserHeader}
            isActive={tab === 'emoji'}
          />
          </Suspense>
        </TabsContent>
      )}
    </Tabs>
  )
}
