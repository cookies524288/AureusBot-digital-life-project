import { QueryClientProvider } from '@tanstack/react-query'
import { useState, useSyncExternalStore, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'

import { login, refreshAuth, useAuth } from '../../lib/auth'
import { queryClient } from '../../lib/query'
import { getWaitMessage, subscribeWait } from '../../lib/wait'
import PersonaPage from './index'
import '../../styles.css'

function Fixture() {
  const auth = useAuth()
  const [open, setOpen] = useState(true)
  const [error, setError] = useState('')
  const wait = useSyncExternalStore(subscribeWait, getWaitMessage)
  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const secret = new FormData(event.currentTarget).get('password')
    try { await login(String(secret)) } catch (failure) { setError(String(failure)) }
  }
  if (auth.mode === 'login') return <main className="console-main"><h1>登录候选</h1>
    <form onSubmit={event => void signIn(event)}><label>密码<input type="password" name="password" /></label><button>登录</button></form>
    {error && <p role="alert">{error}</p>}</main>
  if (auth.mode !== 'ready') return <p>没有可用会话</p>
  return <main className="console-main">
    <button type="button" onClick={() => setOpen(value => !value)}>{open ? '离开人设' : '进入人设'}</button>
    <button type="button" onClick={() => { document.documentElement.dataset.theme = 'dark' }}>深色主题</button>
    {wait && <p role="status">{wait}</p>}
    {open && <PersonaPage />}
  </main>
}

void refreshAuth()
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queryClient}><Fixture /></QueryClientProvider>)
