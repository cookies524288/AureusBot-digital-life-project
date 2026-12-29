import { hashKey, useQuery, useQueryClient, type Query, type QueryCache, type UseQueryOptions, type UseQueryResult } from '@tanstack/react-query'
import { useState } from 'react'

type PageKey = readonly [...unknown[], number | { page: number }]

/** Only the final page number (or offset) may vary. All other filters belong to the scope. */
export function pageIdentity(key: PageKey) {
  const last = key[key.length - 1] as number | { page: number }
  const page = typeof last === 'number' ? last : last.page
  const scope = hashKey([...key.slice(0, -1), typeof last === 'number' ? null : { ...last, page: undefined }])
  return { page, scope, hash: hashKey(key) }
}

type Page = ReturnType<typeof pageIdentity>

export function pagePlaceholder(target: Page, shown?: Page) {
  return <Data>(data: Data | undefined, previous?: Pick<Query, 'queryHash' | 'state'>) => {
    if (!shown || shown.scope !== target.scope || shown.page === target.page ||
        previous?.queryHash !== shown.hash || previous.state.status !== 'success' || previous.state.isInvalidated) return
    return data
  }
}

/** Cached destinations bypass placeholderData. Do not enable their controls until revalidation succeeds. */
export function pageView<Data>(query: UseQueryResult<Data>, cache: QueryCache, target: Page, shown?: Page) {
  if (query.isEnabled && query.data !== undefined && !query.isPlaceholderData && target.hash !== shown?.hash &&
      (query.fetchStatus !== 'idle' || query.isError)) {
    const previous = shown && cache.get<Data>(shown.hash)
    const rows = pagePlaceholder(target, shown)(previous?.state.data, previous)
    return {
      query: { ...query, data: rows ?? query.data, isPlaceholderData: true as const },
      page: rows !== undefined && shown ? shown.page : target.page,
      current: rows !== undefined ? shown : undefined,
    }
  }
  // The observer's last defined query can predate a scope change or an access failure.
  const current = query.isEnabled && query.data !== undefined ? query.isPlaceholderData ? shown : target : undefined
  return { query, page: current?.page ?? target.page, current }
}

/** Keep the displayed page number with its rows. Placeholder rows must be read-only. */
export function usePageQuery<Data, const Key extends PageKey>(
  options: Omit<UseQueryOptions<Data, Error, Data, Key>, 'placeholderData'>,
) {
  const target = pageIdentity(options.queryKey)
  const [shown, setShown] = useState<Page>()
  const client = useQueryClient()
  const query = useQuery({ ...options, meta: { ...options.meta, pageScope: target.scope },
    placeholderData: pagePlaceholder(target, shown) })
  const view = pageView(query, client.getQueryCache(), target, shown)
  if (view.current?.hash !== shown?.hash) setShown(view.current)
  return { query: view.query, page: view.page }
}
