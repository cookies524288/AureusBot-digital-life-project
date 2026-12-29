import { QueryClientProvider } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'

import { logout, refreshAuth, useAuth } from '../../lib/auth'
import { createConsoleLive } from '../../lib/console-live'
import { createLiveQueryUpdates } from '../../lib/live-query'
import { queryClient } from '../../lib/query'
import '../../styles.css'
import { MemoryPanel } from './memory-page'
import TextMemoryView from './text'

function Candidate() {
  const session = useAuth()
  const [open, setOpen] = useState(true)
  const [graphQuery, setGraphQuery] = useState<string>()
  useEffect(() => {
    if (session.mode !== 'ready') return
    const live = createConsoleLive()
    const updates = createLiveQueryUpdates(queryClient)
    const stop = live.start({ onStatus: () => {}, onEvent: updates.onEvent, onPasswordRequired: () => { void refreshAuth() } })
    return () => { stop(); updates.stop() }
  }, [session.mode])
  if (session.mode !== 'ready') return <p>{session.mode === 'checking' ? '正在检查登录' : '需要登录'}</p>
  return <>
    <button type="button" onClick={() => setOpen(value => !value)}>{open ? '离开文字' : '进入文字'}</button>
    <button type="button" onClick={() => void logout()}>退出登录</button>
    <button type="button" onClick={() => {
      document.documentElement.dataset.theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'
    }}>切换主题</button>
    {graphQuery !== undefined && <p data-graph-query={graphQuery}>图谱查询：{graphQuery}</p>}
    {open && <MemoryPanel title="文字记忆"><TextMemoryView openGraph={setGraphQuery} /></MemoryPanel>}
  </>
}

void refreshAuth()
createRoot(document.getElementById('fixture')!).render(<QueryClientProvider client={queryClient}><Candidate /></QueryClientProvider>)
