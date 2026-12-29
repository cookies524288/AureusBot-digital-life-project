import { useState } from 'react'
import { createRoot } from 'react-dom/client'

import { logout, refreshAuth, useAuth } from '../../lib/auth'
import { ToastHost } from '../../notices/ToastHost'
import '../../styles.css'
import GraphMemoryView from './graph'

function Candidate() {
  const session = useAuth()
  const [open, setOpen] = useState(false)
  if (session.mode !== 'ready') return <p>{session.mode === 'checking' ? '正在检查登录' : '需要登录'}</p>
  return <ToastHost>
    <button type="button" onClick={() => setOpen(value => !value)}>{open ? '离开图谱' : '进入图谱'}</button>
    <button type="button" onClick={() => void logout()}>退出登录</button>
    <button type="button" onClick={() => {
      document.documentElement.dataset.theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'
    }}>切换主题</button>
    {open && <GraphMemoryView initialQuery={new URLSearchParams(location.search).get('q') ?? ''} />}
  </ToastHost>
}

void refreshAuth()
createRoot(document.getElementById('fixture')!).render(<Candidate />)
