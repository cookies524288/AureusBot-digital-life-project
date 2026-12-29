import { defaultParseSearch, defaultStringifySearch, useNavigate, useRouterState } from '@tanstack/react-router'
import { useCallback } from 'react'

export const learningTabs = ['overview', 'emoji', 'expression', 'jargon'] as const
export type LearningTab = typeof learningTabs[number]

export function learningTab(value: unknown): LearningTab {
  return learningTabs.find(tab => tab === value) ?? 'overview'
}

export function validateLearningSearch(search: Record<string, unknown>): { tab?: LearningTab } {
  const { tab, ...filters } = search
  const selected = learningTabs.find(value => value === tab)
  return { ...filters, tab: selected }
}

const learningFilter = /^(?:emoji|expression|jargon|learning)[A-Z]/

/** 学习筛选词用字面字符串，保持数字、布尔、JSON 等输入原样。 */
export function parseConsoleSearch(search: string): Record<string, unknown> {
  const parsed: Record<string, unknown> = { ...defaultParseSearch(search) }
  for (const [key, value] of new URLSearchParams(search)) {
    if (learningFilter.test(key)) parsed[key] = value
  }
  return parsed
}

export function stringifyConsoleSearch(search: Record<string, unknown>) {
  const regular = { ...search }
  const learning = new URLSearchParams()
  for (const [key, value] of Object.entries(search)) {
    if (!learningFilter.test(key) || typeof value !== 'string') continue
    learning.set(key, value)
    delete regular[key]
  }
  const parsed = defaultStringifySearch(regular)
  return learning.size > 0 ? `${parsed}${parsed ? '&' : '?'}${learning}` : parsed
}

function toParams(search: Record<string, unknown>) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(search)) {
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') params.set(key, String(value))
  }
  return params
}

export function useLearningSearchParams() {
  const search = useRouterState({ select: state => state.location.search })
  const navigate = useNavigate()
  const setSearch = useCallback((update: (params: URLSearchParams) => void, replace = false) => {
    void navigate({ to: '/learning', replace, search: (previous: Record<string, unknown>) => {
      const params = toParams(previous)
      update(params)
      return validateLearningSearch(Object.fromEntries(params))
    } })
  }, [navigate])
  return [toParams(search), setSearch] as const
}
