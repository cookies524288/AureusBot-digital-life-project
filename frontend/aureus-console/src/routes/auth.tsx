import { type FormEvent, useState } from 'react'

import { cancelPasswordChange, changePassword, login, logout, useAuth } from '../lib/auth'
import { runActiveRequest } from '../lib/wait'
import { BrandMark, LoginMark } from '../shell-icons'

export default function AuthPage() {
  const state = useAuth()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  if (state.mode !== 'login' && state.mode !== 'change') return null
  const changing = state.mode === 'change'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    const password = String(values.get('password') ?? '')
    const newPassword = String(values.get('new-password') ?? '')
    const ok = await perform(() => changing ? changePassword(password, newPassword) : login(password))
    if (ok) form.reset()
  }

  async function perform(action: () => Promise<unknown>) {
    setPending(true)
    setError('')
    try {
      await runActiveRequest(action, 'save')
      return true
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure))
      return false
    } finally {
      setPending(false)
    }
  }

  return (
    <section className="console-auth-card" aria-labelledby="auth-heading">
      <h1 id="auth-heading">{changing ? <BrandMark /> : <LoginMark />}{changing ? '修改密码' : '登录 Aureus'}</h1>
      {state.mode === 'change' && state.mandatory && <p>现在使用的是默认密码，请先修改密码。</p>}
      {state.mode === 'login' && state.message && <p role="status">{state.message}</p>}
      <form onSubmit={submit} key={state.mode}>
        <label>{changing ? '当前密码' : '密码'}
          <input name="password" type="password" autoComplete="current-password" required autoFocus />
        </label>
        {changing && <label>新密码
          <input name="new-password" type="password" autoComplete="new-password" required />
        </label>}
        {error && <p className="console-error" role="alert">{error}</p>}
        <button type="submit" className="console-primary" disabled={pending}>
          {changing ? '修改密码' : '登录'}
        </button>
      </form>
      {state.mode === 'change' && (state.mandatory
        ? <button type="button" disabled={pending} onClick={() => void perform(logout)}>退出登录</button>
        : <button type="button" disabled={pending} onClick={cancelPasswordChange}>返回</button>)}
    </section>
  )
}
