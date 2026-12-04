import { useEffect, useState } from 'react'
import { ImageIcon } from 'lucide-react'

import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

interface EmojiThumbnailProps {
  src: string
  alt?: string
  className?: string
  /** 服务端仍在生成缩略图时的最大重试次数。 */
  maxRetries?: number
  retryInterval?: number
}

type PreviewState = {
  src: string
  status: 'loading' | 'loaded' | 'error'
  url?: string
}

/** 图片请求、生成等待与 Object URL 均归当前来源所有（3.153 C1）。 */
export function EmojiThumbnail({
  src,
  alt = '表情包',
  className,
  maxRetries = 5,
  retryInterval = 1500,
}: EmojiThumbnailProps) {
  const [preview, setPreview] = useState<PreviewState>({ src, status: 'loading' })

  if (preview.src !== src) setPreview({ src, status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let objectUrl: string | undefined
    let retries = 0

    async function load() {
      try {
        const response = await fetch(src, { credentials: 'include', signal: controller.signal })
        if (controller.signal.aborted) return
        if (response.status === 202 && retries < maxRetries) {
          retries += 1
          timer = setTimeout(() => { void load() }, retryInterval)
          return
        }
        if (!response.ok || response.status === 202) {
          setPreview({ src, status: 'error' })
          return
        }
        const blob = await response.blob()
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setPreview({ src, status: 'loaded', url: objectUrl })
      } catch (error) {
        if (controller.signal.aborted) return
        console.error('加载图片失败:', error)
        setPreview({ src, status: 'error' })
      }
    }

    void load()
    return () => {
      controller.abort()
      clearTimeout(timer)
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [src, maxRetries, retryInterval])

  if (preview.src !== src || preview.status === 'loading') {
    return <Skeleton className={cn('h-full w-full', className)} />
  }
  if (preview.status === 'error' || !preview.url) {
    return <div role="img" aria-label={`${alt || '图片'}加载失败`}
      className={cn('flex h-full w-full items-center justify-center bg-muted', className)}>
      <ImageIcon aria-hidden="true" className="h-8 w-8 text-muted-foreground" />
    </div>
  }
  return <img src={preview.url} alt={alt} onError={() => setPreview({ src, status: 'error' })}
    className={cn('h-full w-full object-contain', className)} />
}
