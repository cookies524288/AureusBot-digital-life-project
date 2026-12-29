import { QueryClientProvider } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'

import { login, refreshAuth, useAuth } from '../../lib/auth'
import { queryClient } from '../../lib/query'
import { ToastHost } from '../../notices/ToastHost'
import ModelsPage from './index'
import '../../styles.css'

function Fixture() {
  const session = useAuth()
  const [open, setOpen] = useState(() => !new URLSearchParams(location.search).has('closed'))
  const [error, setError] = useState('')
  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    try { await login(String(new FormData(event.currentTarget).get('password'))) }
    catch (failure) { setError(failure instanceof Error ? failure.message : '登录失败。') }
  }
  if (session.mode === 'login') return <main><h1>登录候选</h1>
    <form onSubmit={event => void signIn(event)}><label>密码<input type="password" name="password" /></label><button>登录</button></form>
    {error && <p role="alert">{error}</p>}</main>
  if (session.mode !== 'ready') return null
  return <ToastHost>
    <main className="console-main">
      <button type="button" onClick={() => setOpen(value => !value)}>{open ? '离开模型' : '回到模型'}</button>
      {open && <ModelsPage />}
    </main>
  </ToastHost>
}

void refreshAuth()
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queryClient}><Fixture /></QueryClientProvider>)
