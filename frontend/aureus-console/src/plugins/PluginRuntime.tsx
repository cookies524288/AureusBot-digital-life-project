import { useQuery } from '@tanstack/react-query'
import { createContext, useContext, useLayoutEffect, useState, useSyncExternalStore, type ReactNode } from 'react'

import { ApiError } from '../lib/api'
import { emptySnapshot, PluginManager } from './PluginManager'
import { fetchPluginList, pluginListKey } from './plugin-api'

const Context = createContext<PluginManager | null>(null)
const noSubscribe = () => () => {}
const empty = () => emptySnapshot

export function PluginRuntimeProvider({ children }: { readonly children: ReactNode }) {
  const [runtime] = useState(() => new PluginManager())
  const { active, errors } = useSyncExternalStore(runtime.subscribe, runtime.getSnapshot, empty)
  // Keep observing invalidations when a contribution is open away from plugin management.
  const list = useQuery({
    queryKey: pluginListKey, queryFn: ({ signal }) => fetchPluginList(signal), enabled: active.length > 0,
  })
  useLayoutEffect(runtime.observeSession, [runtime])
  useLayoutEffect(() => {
    if (!active.length && !errors.length) return
    if (list.error instanceof ApiError && (list.error.status === 401 || list.error.status === 403)) runtime.close()
    else if (list.data) runtime.reconcile(list.data.plugins)
  }, [runtime, active, errors, list.data, list.error])
  return <Context.Provider value={runtime}>{children}</Context.Provider>
}

export function usePluginRuntime() { return useContext(Context) }

export function usePluginContributions() {
  const runtime = usePluginRuntime()
  return useSyncExternalStore(runtime?.subscribe ?? noSubscribe, runtime?.getSnapshot ?? empty, empty)
}

export function usePluginErrors() {
  return usePluginContributions().errors
}

export function useActivePlugins() {
  return usePluginContributions().active
}
