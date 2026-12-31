import GithubSlugger from 'github-slugger'
import type { ElementContent } from 'hast'
import type { Root, RootContent } from 'mdast'
import { Component, memo, useState, type ReactNode } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { Text } from './Composites'
import { MediaPreview } from './Media'
import './markdown.css'

/** 调用方根据文档来源验证并解析地址。未授权的链接和图片只显示文字。 */
export interface MarkdownResources {
  link: (href: string) => string | undefined
  image: (href: string) => string | undefined
}

function MarkdownImage({ src, label }: { src: string; label: string }) {
  const [open, setOpen] = useState(false)
  const [failed, setFailed] = useState(false)
  return <MediaPreview inline label={label} src={src} open={open} onOpenChange={setOpen}
    error={failed ? '图片加载失败。' : undefined}
    onError={() => setFailed(true)} onRetry={() => setFailed(false)} />
}

interface MarkdownProps {
  children: string
  resources?: MarkdownResources
  headingLevel?: 1 | 2 | 3 | 4 | 5 | 6
}

function headingText(node: RootContent): string {
  if ('value' in node) return node.value
  if ('alt' in node) return node.alt ?? ''
  return 'children' in node ? node.children.map(headingText).join('') : ' '
}

// 在转换成表格元素前按表头宽度计入空单元格。先限制深度，再提取标题，支持前向引用。
function prepareDocument(root: Root, level: number, headings?: Set<string>) {
  const slugger = new GithubSlugger()
  let remaining = 16_384
  function inspect(node: Root | RootContent, depth: number): string | undefined {
    if (depth > 32) return '内容嵌套过深，无法预览。'
    if (node.type === 'paragraph') remaining--
    if (node.type === 'table') remaining -= node.children.length * (node.align?.length ?? node.children[0].children.length)
    if (remaining < 0) return '表格或段落数量超出预览限制。'
    if ('children' in node) {
      for (const child of node.children) {
        const error = inspect(child, depth + 1)
        if (error) return error
      }
    }
    if (node.type === 'heading') {
      node.depth = Math.min(6, level + node.depth - 1) as typeof node.depth
      const name = headings && slugger.slug(headingText(node))
      if (name) {
        headings.add(name)
        node.data = { hProperties: { 'data-markdown-heading': name, tabIndex: -1 } }
      }
    }
  }
  const error = inspect(root, 0)
  if (error) root.children = [{
    type: 'paragraph', data: { hProperties: { role: 'alert' } }, children: [{ type: 'text', value: error }],
  }]
}

function hasImage(node: ElementContent): boolean {
  return node.type === 'element' && (node.tagName === 'img' && !!node.properties.src || node.children.some(hasImage))
}

const components: Components = {
  input: ({ checked }) => <span role="img" aria-label={checked ? '已完成' : '待完成'}>{checked ? '☑' : '☐'}</span>,
  p: ({ children, role }) => role === 'alert' ? <Text role="alert">{children}</Text> : <p>{children}</p>,
  pre: ({ children }) => <pre tabIndex={0} aria-label="代码块">{children}</pre>,
  table: ({ children }) => <div tabIndex={0} role="region" aria-label="表格"><table>{children}</table></div>,
  th: ({ children, style }) => <th scope="col" data-align={style?.textAlign}>{children}</th>,
  td: ({ children, style }) => <td data-align={style?.textAlign}>{children}</td>,
  img: ({ src, alt }) => typeof src === 'string' && src
    ? <MarkdownImage key={src} src={src} label={alt || '图片'} /> : alt,
  a({ children, href, node }) {
    if (node?.properties.dataFootnoteBackref !== undefined) return null
    if (!href) return children
    // 放大按钮不能嵌入链接。即使图片有强调标记，也把链接单独放在图片之后。
    const image = node?.children.some(hasImage) || undefined
    const label = children || href
    const anchor = href.startsWith('#')
      ? <a href={href} data-image-link={image} onClick={event => {
        event.preventDefault()
        const container = event.currentTarget.closest('.ui-markdown')
        const target = container?.querySelector<HTMLElement>('[data-markdown-heading="' + CSS.escape(href.slice(1)) + '"]')
        target?.scrollIntoView({ block: 'start', inline: 'nearest' })
        target?.focus({ preventScroll: true })
      }}>{image ? '跳转到标题' : label}</a>
      : <a href={href} data-image-link={image} target="_blank" rel="noopener noreferrer">{image ? '打开链接' : label}</a>
    return image ? <span>{children} {anchor}</span> : anchor
  },
}

class DocumentBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed ? <Text role="alert">无法解析 Markdown 内容。</Text> : this.props.children
  }
}

export const Markdown = memo(function Markdown({ children, resources, headingLevel = 4 }: MarkdownProps) {
  const headings = resources && new Set<string>()
  const checkDocument = () => (root: Root) => prepareDocument(root, headingLevel, headings)
  function resolve(value: string, key: string) {
    // Markdown 中的危险协议不可转交给包内路径解析器。解析后的地址也必须符合文档边界。
    if (!resources || !value || value.startsWith('//') || (/^[^/?#]*:/.test(value) && !/^https?:\/\/[^/]/i.test(value))) return
    const href = key === 'src' ? resources.image(value) : key === 'href' ? resources.link(value) : undefined
    if (!href || /[\\\x00-\x1f\x7f]/.test(href)) return
    if (key === 'src' && /^\/(?!\/)/.test(href)) return href
    if (key === 'href' && href.startsWith('#')) {
      try {
        const name = decodeURIComponent(href.slice(1)).toLowerCase().replaceAll(' ', '-')
        return headings?.has(name) ? '#' + name : undefined
      } catch {
        return
      }
    }
    if (!/^https?:\/\/[^/]/i.test(href) || !URL.canParse(href)) return
    const url = new URL(href)
    if (!url.username && !url.password) return url.href
  }
  return <div className="ui-markdown"><DocumentBoundary key={children}>
    <ReactMarkdown remarkPlugins={[remarkGfm, checkDocument]} components={components} urlTransform={resolve}
      remarkRehypeOptions={{ footnoteLabel: '脚注', footnoteLabelTagName: 'h' + headingLevel }}>
      {children}
    </ReactMarkdown>
  </DocumentBoundary></div>
})
