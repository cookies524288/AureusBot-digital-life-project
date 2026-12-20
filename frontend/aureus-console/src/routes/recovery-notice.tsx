import { useState } from 'react'

import { acknowledgeCrash, useLastCrash } from '../lib/auth'
import { Button } from '../ui'

export function RecoveryNotice() {
  const summary = useLastCrash()
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState(false)
  if (!summary) return null

  async function acknowledge() {
    setPending(true)
    setFailed(false)
    try {
      await acknowledgeCrash()
    } catch {
      setFailed(true)
    } finally {
      setPending(false)
    }
  }

  const file = summary.log_file.split(/[\\/]/).at(-1)
  return <section className="console-page-banner ov-recovery" aria-label="异常退出提示">
    <strong>上次运行异常退出，程序已重新启动。</strong>
    <p><time dateTime={summary.time}>{new Date(summary.time).toLocaleString()}</time>
      {' · '}{[summary.exception_type, summary.task_name, summary.location].filter(Boolean).join(' · ')}</p>
    {file && <p>日志文件：{file}</p>}
    {failed && <p role="alert">确认失败，提示已保留。请重试。</p>}
    <Button size="sm" disabled={pending} onClick={() => void acknowledge()}>{pending ? '正在确认…' : '我知道了'}</Button>
  </section>
}
