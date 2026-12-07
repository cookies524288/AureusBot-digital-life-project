import { type FormEvent, useState } from 'react'

import { Button, Field, Input, NoticeSurface } from '../ui'
import { cancelPasswordChange, changePassword, login, logout, useAuth } from '../lib/auth'
import { themePackMessage, useThemePackState } from '../lib/theme-pack'
import { useStartupPage } from '../lib/startup'
import { runActiveRequest } from '../lib/wait'
import { BrandMark, LoginMark } from '../shell-icons'

export default function AuthPage() {
  const state = useAuth()
  const appearanceMessage = themePackMessage(useThemePackState())
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const ref = useStartupPage(state.mode === 'login' || state.mode === 'change')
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
    <section ref={ref} className="ui-card console-auth-card" aria-labelledby="auth-heading">
      <h1 id="auth-heading">{changing ? <BrandMark /> : <LoginMark />}{changing ? '修改密码' : '登录 Aureus'}</h1>
      {state.mode === 'change' && state.mandatory && <p>现在使用的是默认密码，请先修改密码。</p>}
      {state.mode === 'login' && state.message && <p role="status">{state.message}</p>}
      {appearanceMessage && <NoticeSurface tone="warn">{appearanceMessage}</NoticeSurface>}
      <form onSubmit={submit} key={state.mode}>
        <Field label={changing ? '当前密码' : '密码'}>
          <Input name="password" type="password" autoComplete="current-password" required autoFocus />
        </Field>
        {changing && <Field label="新密码">
          <Input name="new-password" type="password" autoComplete="new-password" required />
        </Field>}
        {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}
        <Button type="submit" variant="primary" disabled={pending}>
          {changing ? '修改密码' : '登录'}
        </Button>
      </form>
      {state.mode === 'change' && (state.mandatory
        ? <Button type="button" disabled={pending} onClick={() => void perform(logout)}>退出登录</Button>
        : <Button type="button" disabled={pending} onClick={cancelPasswordChange}>返回</Button>)}
    </section>
  )
}
