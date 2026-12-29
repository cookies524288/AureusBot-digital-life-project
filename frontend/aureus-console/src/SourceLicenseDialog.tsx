import { useEffect, useState } from 'react'

import { DownloadButton, IconButton } from './ui/Button'
import { Text } from './ui/Composites'
import { Dialog } from './ui/Dialog'

const sourcePath = '/console/source.zip'
type SourceStatus = 'available' | 'missing' | 'failed'

export async function checkSourceArchive(signal: AbortSignal): Promise<SourceStatus> {
  const response = await fetch(sourcePath, { method: 'HEAD', mode: 'same-origin', cache: 'no-store', redirect: 'error', signal })
  if (response.status === 404) return 'missing'
  const mediaType = response.headers.get('Content-Type')?.split(';')[0]?.trim().toLowerCase()
  return response.status === 200 && mediaType === 'application/zip' ? 'available' : 'failed'
}

export function SourceLicenseDialog({ onClose }: { onClose: () => void }) {
  const [status, setStatus] = useState<SourceStatus | 'checking'>('checking')

  useEffect(() => {
    const controller = new AbortController()
    void checkSourceArchive(controller.signal).then(result => {
      if (!controller.signal.aborted) setStatus(result)
    }, () => {
      if (!controller.signal.aborted) setStatus('failed')
    })
    return () => controller.abort()
  }, [])

  return <Dialog open title="源码与许可" onOpenChange={onClose} actions={<>
    {status === 'available' && <DownloadButton href={sourcePath} icon="code" variant="primary" label="下载此版本的配套源码（ZIP）" />}
    <DownloadButton href="/console/notices.txt" label="下载控制台第三方通知（TXT）" />
    <IconButton icon="close" label="关闭" onClick={onClose} />
  </>}>
    <Text>AureusBot 采用 GNU Affero 通用公共许可证第 3 版（AGPL-3.0）。</Text>
    <Text role="status">
      {status === 'checking' && '正在检查配套源码…'}
      {status === 'missing' && '未附带配套源码。请向部署者索取此版本的源码。'}
      {status === 'failed' && '无法检查配套源码。请稍后重新打开此窗口。'}
      {status === 'available' && '可下载此版本的配套源码（ZIP）。'}
    </Text>
    <Text>控制台第三方通知可下载为 TXT 文件。</Text>
  </Dialog>
}
