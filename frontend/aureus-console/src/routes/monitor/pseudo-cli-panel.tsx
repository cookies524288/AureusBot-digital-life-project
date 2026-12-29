import { LoadingDots, Badge, Disclosure, IconButton, Inline, RegionFeedback, Stack, Text } from '../../ui'
import { MediaCanvas } from '../../ui/Media'
import { Terminal } from '../../ui/Terminal'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError } from '../../lib/api'
import { errorMessage, readRequestImage, type PseudoCliSnapshot, type RequestImage } from './monitor-data'

function RequestImageBody({ image }: { image: RequestImage }) {
  const [url, setUrl] = useState<string>()
  const [failure, setFailure] = useState<string>()
  useEffect(() => {
    const controller = new AbortController()
    let objectUrl: string | undefined
    void readRequestImage(image.image_ref, controller.signal).then(file => {
      if (controller.signal.aborted) return
      objectUrl = URL.createObjectURL(file)
      setUrl(objectUrl)
    }).catch(error => {
      if (!controller.signal.aborted) setFailure(error instanceof ApiError && error.status === 404
        ? '该请求的图片已失效。' : errorMessage(error))
    })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [image.image_ref])
  if (failure) return <Text role="alert">{failure}</Text>
  return url ? <MediaCanvas src={url} label={image.label} /> : <LoadingDots label="正在读取图片…" />
}

function RequestImagePanel({ image }: { image: RequestImage }) {
  const [open, setOpen] = useState(false)
  const detail = image.tier === 'high' ? '高清' : image.tier === 'thumbnail' ? '缩略图' : null
  const size = image.width && image.height ? image.width + ' × ' + image.height + ' 像素' : null
  return <Disclosure aria-label={`查看图片 ${image.position}`} summary={<Stack gap="xs">
    <Inline gap="xs">
      <Text>查看图片 {image.position}</Text>{detail && <Badge>{detail}</Badge>}{size && <Text>{size}</Text>}
    </Inline>
    <Text>{image.label}</Text>
  </Stack>}
    onToggle={event => setOpen(event.currentTarget.open)}>
    {open && <RequestImageBody image={image} />}
  </Disclosure>
}

export function resolveTerminalLayers(snapshot: PseudoCliSnapshot): string[] {
  if (snapshot.layers && snapshot.layers.length > 0) return snapshot.layers
  if (snapshot.mode === 'in_conversation') {
    return snapshot.active_scope ? ['大厅', snapshot.active_scope] : ['大厅']
  }
  if (snapshot.mode === 'lobby') return ['大厅']
  return ['待机']
}

function CopyRequest({ text, started }: { text: string; started?: PseudoCliSnapshot['request_started_at'] }) {
  const [copied, setCopied] = useState<boolean>()
  const request = useRef(0)
  useEffect(() => {
    setCopied(undefined)
    // A late clipboard result belongs to the request displayed when copying began.
    return () => { request.current++ }
  }, [text, started])
  async function copyContext() {
    const current = request.current
    try {
      await navigator.clipboard.writeText(text)
      if (request.current === current) setCopied(true)
    } catch {
      if (request.current === current) setCopied(false)
    }
  }
  return <Inline gap="xs" wrap={false}>
    <RegionFeedback compact phase={copied === undefined ? 'idle' : copied ? 'success' : 'error'}
      operation="复制结果" message={copied === undefined ? undefined : copied ? '已复制' : '复制失败，可手动复制'} />
    <IconButton icon="copy" variant="toolbar" label="复制上下文" disabled={!text} onClick={() => void copyContext()} />
  </Inline>
}

export function PseudoCliPanel({ snapshot, feedback, loading }: {
  snapshot?: PseudoCliSnapshot; feedback?: ReactNode; loading?: ReactNode
}) {
  const text = snapshot?.model_context_text ?? ''
  const preview = Boolean(text) && snapshot?.request_dispatched === false
  return <Terminal reserve title="伪 CLI 视野" layers={snapshot ? resolveTerminalLayers(snapshot) : []}
    label={!snapshot ? '请求状态' : preview ? '离线预览' : '最近一次有调用记录的请求'} text={snapshot ? text || '[暂无可显示的已发出请求]' : ''}
    feedback={feedback} actions={<>
      {preview && <Badge>离线预览</Badge>}
      <CopyRequest started={snapshot?.request_started_at} text={text} />
    </>}>
    {loading}
    {text && !preview && snapshot?.request_images?.map(image => <RequestImagePanel key={image.image_ref} image={image} />)}
  </Terminal>
}
