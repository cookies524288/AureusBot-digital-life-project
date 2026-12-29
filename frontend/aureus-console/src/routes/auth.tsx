import { type FormEvent, useState } from 'react'

import { WaitStatus } from '../Shell'
import { IconButton, Field, Input, RegionFeedback, TaskPage, Text } from '../ui'
import { BrandMark, LoginMark } from '../ui/icons/marks'
import { cancelPasswordChange, changePassword, login, logout, useAuth } from '../lib/auth'
import { themePackMessage, useThemePackState } from '../lib/theme-pack'
import { runActiveRequest } from '../lib/wait'

export default function AuthPage() {
  const state = useAuth()
  const appearanceMessage = themePackMessage(useThemePackState())
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  if (state.mode !== 'login' && state.mode !== 'change') return null
  const changing = state.mode === 'change'
  const action = changing ? '修改密码' : '登录'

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

  return <TaskPage standalone key={state.mode} headingId="auth-heading" title={changing ? '修改密码' : '登录 Aureus'}
    mark={changing ? <BrandMark /> : <LoginMark />} onSubmit={submit} dialogs={<WaitStatus />}
    tools={<>
      {state.mode === 'change' && state.mandatory && <Text>请先修改默认密码。</Text>}
      {state.mode === 'login' && state.message && <Text role="status">{state.message}</Text>}
    </>}
    actions={state.mode === 'change' && (state.mandatory
      ? <IconButton icon="logout" label="退出登录" disabled={pending} onClick={() => void perform(logout)} />
      : <IconButton icon="chevronLeft" label="返回" disabled={pending} onClick={cancelPasswordChange} />)}>
    <Field label={changing ? '当前密码' : '密码'}>
      <Input name="password" type="password" autoComplete="current-password" required autoFocus />
    </Field>
    {changing && <Field label="新密码">
      <Input name="new-password" type="password" autoComplete="new-password" required />
    </Field>}
    <RegionFeedback operation={action} announcement={error ? 'alert' : 'status'}
      phase={error ? 'error' : appearanceMessage ? 'stale' : 'idle'} message={error || appearanceMessage} />
    <IconButton icon={changing ? 'password' : 'login'} label={action} type="submit" variant="primary" loading={pending} />
  </TaskPage>
}
