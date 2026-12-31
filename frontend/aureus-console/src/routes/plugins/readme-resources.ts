import { isGitHubRepository, type LocalPluginPackage } from '../../plugins/plugin-manifest'
import type { MarkdownResources } from '../../ui/Markdown'

const unsafeCharacters = /[\\\x00-\x1f\x7f-\x9f]/

// URL 会把非常规 IPv4 写法转为点分十进制。网络图片自动加载，只接受公开主机或全球单播地址。
function publicImage(url: URL): boolean {
  const host = url.hostname.replace(/\.$/, '')
  if (url.origin === globalThis.location?.origin || host === globalThis.location?.hostname?.replace(/\.$/, '')) return false
  if (host.startsWith('[')) return /^\[[23][\da-f]{3}:/.test(host)
  if (!host.includes('.') || /(?:^|\.)(localhost|local|localdomain|lan|internal|home|home\.arpa)$/.test(host)) return false
  if (!/^[\d.]+$/.test(host)) return true
  const [first, second] = host.split('.').map(Number)
  return first !== 0 && first !== 10 && first !== 127 && first < 224
    && !(first === 100 && second >= 64 && second <= 127)
    && !(first === 169 && second === 254)
    && !(first === 172 && second >= 16 && second <= 31)
    && !(first === 192 && second === 168)
    && !(first === 198 && (second === 18 || second === 19))
}

function resolve(plugin: LocalPluginPackage, href: string, kind: 'image' | 'link'): string | undefined {
  if (unsafeCharacters.test(href)) return
  if (kind === 'link' && /^(?:(?:\.\/)?README\.md)?#/i.test(href)) {
    try {
      return decodeURIComponent(href.slice(href.indexOf('#')))
    } catch {
      return
    }
  }
  if (/^https?:\/\/[^/]/i.test(href)) {
    if (!URL.canParse(href)) return
    const url = new URL(href)
    if (url.username || url.password || (kind === 'image' && !publicImage(url))) return
    return url.href
  }

  // 先拆查询与锚点，再按路径段解码。不能让 URL 自动消解 ../，也不把转义的斜杠当成目录。
  const [raw] = href.split(/[?#]/, 1)
  let parts: string[]
  try {
    parts = raw.replace(/^(?:\.\/)+/, '').split('/').map(decodeURIComponent)
  } catch {
    return
  }
  if (parts.some(part => !part || part === '.' || part === '..' || unsafeCharacters.test(part)
    || /[/:]|%[\da-f]{2}/i.test(part))) return
  const { manifest, source, packageSha256 } = plugin
  if (kind === 'image') {
    const query = new URLSearchParams({ source, package_sha256: packageSha256, path: parts.join('/') })
    return '/api/plugins/' + encodeURIComponent(manifest.id) + '/readme-image?' + query
  }
  if (!isGitHubRepository(manifest.repository)) return
  return manifest.repository + '/blob/HEAD/' + parts.map(encodeURIComponent).join('/') + href.slice(raw.length)
}

export function readmeResources(plugin: LocalPluginPackage): MarkdownResources {
  return { link: href => resolve(plugin, href, 'link'), image: href => resolve(plugin, href, 'image') }
}
