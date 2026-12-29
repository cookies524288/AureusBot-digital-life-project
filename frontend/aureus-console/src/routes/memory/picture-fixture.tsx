import { QueryClientProvider } from '@tanstack/react-query'
import { createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'

import { refreshAuth, useAuth } from '../../lib/auth'
import { createConsoleLive } from '../../lib/console-live'
import { createLiveQueryUpdates } from '../../lib/live-query'
import { queryClient } from '../../lib/query'
import '../../styles.css'
import { MemoryPageHeader } from './memory-page'
import { PICTURE_MEMORY_PATH } from './paths'
import PictureMemoryView from './pictures'

function Candidate() {
  const session = useAuth()
  const [open, setOpen] = useState(true)
  useEffect(() => {
    if (session.mode !== 'ready') return
    const live = createConsoleLive()
    const updates = createLiveQueryUpdates(queryClient)
    const stop = live.start({ onStatus: () => {}, onEvent: updates.onEvent, onPasswordRequired: () => { void refreshAuth() } })
    return () => { stop(); updates.stop() }
  }, [session.mode])
  if (session.mode !== 'ready') return <p>{session.mode === 'checking' ? '正在检查登录' : '需要登录'}</p>
  return <>
    <button type="button" onClick={() => setOpen(value => !value)}>{open ? '离开图片' : '进入图片'}</button>
    <button type="button" onClick={() => {
      document.documentElement.dataset.theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'
    }}>切换主题</button>
    {open && <>
      <MemoryPageHeader current={PICTURE_MEMORY_PATH} />
      <PictureMemoryView />
    </>}
  </>
}

const rootRoute = createRootRoute({ component: Candidate })
const router = createRouter({ routeTree: rootRoute })

void refreshAuth()
createRoot(document.getElementById('fixture')!).render(
  <QueryClientProvider client={queryClient}><RouterProvider router={router} /></QueryClientProvider>,
)
