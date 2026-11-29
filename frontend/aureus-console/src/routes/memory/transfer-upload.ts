import { useEffect, useRef, useState } from 'react'

import { beginActiveRequest } from '../../lib/wait'

export function transferError(error: unknown) {
  return error instanceof Error ? error.message : '操作未确认成功。'
}

type UploadState<Report> =
  | { phase: 'idle'; status?: string }
  | { phase: 'previewing' | 'writing'; status: string }
  | { phase: 'approved'; status: string; file: File; report: Report }
  | { phase: 'error'; error: string }

export function useTransferUpload<Report>(inspect: (file: File, signal: AbortSignal) => Promise<Report>,
  previewStatus: string, describe: (report: Report) => string, cancelStatus: string) {
  const input = useRef<HTMLInputElement>(null)
  const controller = useRef<AbortController>(null)
  const current = useRef<UploadState<Report>>({ phase: 'idle' })
  const [state, setState] = useState(current.current)

  function update(next: UploadState<Report>) {
    current.current = next
    setState(next)
  }

  function cancel() {
    if (current.current.phase === 'writing' || !input.current?.files?.length) return
    controller.current?.abort()
    controller.current = null
    input.current.value = ''
    update({ phase: 'idle', status: cancelStatus })
  }

  useEffect(() => {
    const field = input.current
    field?.addEventListener('cancel', cancel)
    return () => { field?.removeEventListener('cancel', cancel); controller.current?.abort() }
  }, [])

  async function run<Result>(operation: (signal: AbortSignal) => Promise<Result>, writing: boolean) {
    const request = new AbortController()
    controller.current = request
    const finish = beginActiveRequest(writing ? 'save' : 'read')
    request.signal.addEventListener('abort', finish, { once: true })
    try { return await operation(request.signal) }
    finally { finish(); if (controller.current === request) controller.current = null }
  }

  async function choose(file: File | undefined) {
    if (current.current.phase === 'writing') return
    controller.current?.abort()
    if (!file) { update({ phase: 'idle' }); return }
    const pending = { phase: 'previewing', status: previewStatus } as const
    update(pending)
    try {
      const report = await run(signal => inspect(file, signal), false)
      if (current.current === pending && input.current?.files?.[0] === file) {
        update({ phase: 'approved', file, report, status: describe(report) })
      }
    } catch (error) {
      if (current.current === pending && input.current?.files?.[0] === file) {
        update({ phase: 'error', error: `未通过预检：${transferError(error)}` })
      }
    }
  }

  async function confirm(operation: (file: File, signal: AbortSignal) => Promise<string>, status: string,
    allowed: (report: Report) => boolean = () => true) {
    const approved = current.current
    if (approved.phase !== 'approved' || input.current?.files?.[0] !== approved.file || !allowed(approved.report)) return
    const pending = { phase: 'writing', status } as const
    update(pending)
    try {
      const receipt = await run(signal => operation(approved.file, signal), true)
      if (current.current !== pending || !input.current) return
      input.current.value = ''
      update({ phase: 'idle', status: receipt })
    } catch (error) {
      if (current.current !== pending || !input.current) return
      input.current.value = ''
      update({ phase: 'error', error: `导入未确认成功：${transferError(error)}` })
    }
  }

  return { input, state, choose, cancel, confirm }
}
