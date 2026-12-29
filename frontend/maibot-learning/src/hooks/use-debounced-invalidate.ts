/**
 * useDebouncedInvalidate —— 把连续发生的一阵成功合并成一次失效（D212）。
 *
 * 和防抖搜索不同，这里保留最后一次的 1.5 秒等待：期间再触发就重新计时。
 * 调用方传入稳定的 queryKey（模块级常量），组件卸载时取消尚未触发的失效。
 */
import { useCallback, useEffect, useRef } from 'react'

import { useQueryClient } from '@tanstack/react-query'

export function useDebouncedInvalidate(queryKey: readonly unknown[], delayMs: number) {
  const client = useQueryClient()
  const timer = useRef<number | null>(null)
  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current)
    },
    []
  )
  return useCallback(() => {
    if (timer.current !== null) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      timer.current = null
      void client.invalidateQueries({ queryKey, exact: true })
    }, delayMs)
  }, [client, queryKey, delayMs])
}
