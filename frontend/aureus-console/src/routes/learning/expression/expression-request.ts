import { useEffect, useRef } from 'react'

import { getAuth } from '../../../lib/auth'

/** 页面关闭时取消请求，并拒绝使用先前登录状态下返回的结果。 */
export function useExpressionRequest() {
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])

  return async <Result,>(request: (signal: AbortSignal) => Promise<Result>) => {
    const session = getAuth()
    const controller = new AbortController()
    active.current = controller
    try {
      const result = await request(controller.signal)
      controller.signal.throwIfAborted()
      if (getAuth() !== session) throw new DOMException('登录状态已变更。', 'AbortError')
      return result
    } finally {
      if (active.current === controller) active.current = null
    }
  }
}
