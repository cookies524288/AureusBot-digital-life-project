import { useEffect, useState } from 'react'

import { Button } from './ui/Button'
import { Dialog } from './ui/Dialog'
import { Icon } from './ui/icons/Icon'
import { Stack } from './ui/Stack'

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

  return <Dialog open title="源码与许可" onOpenChange={onClose} actions={<Button onClick={onClose}>关闭</Button>}>
    <Stack>
      <div>AureusBot 采用 GNU Affero 通用公共许可证第 3 版（AGPL-3.0）。</div>
      <div role="status">
        {status === 'checking' && '正在检查配套源码…'}
        {status === 'missing' && '当前安装包未附带配套源码，请向部署者索取此版本的源码。'}
        {status === 'failed' && '无法检查配套源码，请稍后重新打开此窗口。'}
        {status === 'available' && <a className="ui-btn ui-btn-primary" href={sourcePath} download>
          <Icon name="download" />下载此版本的配套源码（ZIP）
        </a>}
      </div>
      <div><a className="ui-btn" href="/console/notices.txt" download>下载控制台第三方通知（TXT）</a></div>
    </Stack>
  </Dialog>
}
