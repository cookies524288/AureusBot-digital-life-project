import GithubSlugger from 'github-slugger'
import { Lexer, type MarkedToken, type Token } from 'marked'
import { createRef, useMemo, useState, type ReactNode, type RefObject } from 'react'

import { Text } from './Composites'
import { MediaPreview } from './Media'
import './markdown.css'

class PreviewLimit extends Error {}

// Marked 会按表头宽度补齐缺失的单元格。每格进入行内解析队列时计数，避免短文本膨胀成大表。
class PreviewLexer extends Lexer {
  private remaining = 16_384

  override inline(source: string, tokens?: Token[]) {
    if (--this.remaining < 0) throw new PreviewLimit('表格或段落数量超出预览限制。')
    return super.inline(source, tokens)
  }
}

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

type Headings = Map<string, RefObject<HTMLHeadingElement | null>>
type DocumentResources = MarkdownResources & { slugger: GithubSlugger; headings: Headings }

function headingText(tokens: Token[]): string {
  return tokens.map(token => {
    if (token.type === 'br') return ' '
    if (token.type === 'image') return token.text
    if ('tokens' in token && token.tokens) return headingText(token.tokens)
    return 'text' in token ? token.text : ''
  }).join('')
}

// React 渲染目录项时整份文档的标题已收集完毕，排在标题之前的链接也能找到目标。
function HeadingLink({ fragment, headings, image, children }: {
  fragment: string; headings: Headings; image: boolean; children: ReactNode
}) {
  const name = fragment.toLowerCase().replaceAll(' ', '-')
  const target = headings.get(name)
  if (!target) return children
  const anchor = <a href={'#' + name} data-image-link={image || undefined} onClick={event => {
    event.preventDefault()
    target.current?.scrollIntoView({ block: 'start', inline: 'nearest' })
    target.current?.focus({ preventScroll: true })
  }}>{image ? '跳转到标题' : children}</a>
  return image ? <span>{children} {anchor}</span> : anchor
}

function renderTokens(tokens: Token[], resources?: DocumentResources, depth = 0, link?: { hasImage: boolean }): ReactNode {
  if (depth > 32) throw new PreviewLimit('内容嵌套过深，无法预览。')
  const nested = (items: Token[]) => renderTokens(items, resources, depth + 1, link)
  return (tokens as MarkedToken[]).map((token, key) => {
    switch (token.type) {
      case 'space':
      case 'def': return null
      case 'text': return token.tokens ? nested(token.tokens) : token.text
      case 'escape': return token.text
      case 'image': {
        const src = resources?.image(token.href)
        if (!src) return token.text
        if (link) link.hasImage = true
        return <MarkdownImage key={key + ':' + src} src={src} label={token.text || '图片'} />
      }
      case 'link': {
        if (link || !resources) return nested(token.tokens)
        const href = resources.link(token.href)
        if (!href) return nested(token.tokens)
        // 图片本身是放大按钮。即使嵌在强调标记中，也把外链移至其后，避免嵌套交互元素。
        const label = { hasImage: false }
        const content = renderTokens(token.tokens, resources, depth + 1, label)
        if (href.startsWith('#')) return <HeadingLink key={key} fragment={href.slice(1)}
          headings={resources.headings} image={label.hasImage}>{token.tokens.length ? content : href}</HeadingLink>
        return label.hasImage
          ? <span key={key}>{content} <a data-image-link href={href} target="_blank" rel="noopener noreferrer">打开链接</a></span>
          : <a key={key} href={href} target="_blank" rel="noopener noreferrer">{token.tokens.length ? content : href}</a>
      }
      case 'html': return token.block ? <p key={key} data-literal>{token.raw}</p> : token.raw
      case 'paragraph': return <p key={key}>{nested(token.tokens)}</p>
      case 'heading': {
        const title = nested(token.tokens)
        const name = resources?.slugger.slug(headingText(token.tokens))
        const ref = name ? createRef<HTMLHeadingElement>() : undefined
        if (ref && name) resources?.headings.set(name, ref)
        const tabIndex = ref ? -1 : undefined
        if (token.depth === 1) return <h4 key={key} ref={ref} tabIndex={tabIndex}>{title}</h4>
        if (token.depth === 2) return <h5 key={key} ref={ref} tabIndex={tabIndex}>{title}</h5>
        return <h6 key={key} ref={ref} tabIndex={tabIndex}>{title}</h6>
      }
      case 'strong': return <strong key={key}>{nested(token.tokens)}</strong>
      case 'em': return <em key={key}>{nested(token.tokens)}</em>
      case 'del': return <del key={key}>{nested(token.tokens)}</del>
      case 'br': return <br key={key} />
      case 'hr': return <hr key={key} />
      case 'blockquote': return <blockquote key={key}>{nested(token.tokens)}</blockquote>
      case 'codespan': return <code key={key}>{token.text}</code>
      case 'code': return <pre key={key} tabIndex={0} aria-label="代码块"><code>{token.text}</code></pre>
      case 'list': return token.ordered
        ? <ol key={key} start={token.start === '' ? undefined : token.start}>{nested(token.items)}</ol>
        : <ul key={key}>{nested(token.items)}</ul>
      case 'list_item': return <li key={key}>{nested(token.tokens)}</li>
      case 'checkbox': return <span key={key} role="img" aria-label={token.checked ? '已完成' : '待完成'}>
        {token.checked ? '☑ ' : '☐ '}
      </span>
      case 'table': return <div key={key} tabIndex={0} role="region" aria-label="表格">
        <table>
          <thead><tr>{token.header.map((cell, column) =>
            <th key={column} scope="col" data-align={cell.align}>{nested(cell.tokens)}</th>)}</tr></thead>
          <tbody>{token.rows.map((row, index) => <tr key={index}>{row.map((cell, column) =>
            <td key={column} data-align={cell.align}>{nested(cell.tokens)}</td>)}</tr>)}</tbody>
        </table>
      </div>
    }
  })
}

export function Markdown({ children, resources }: { children: string; resources?: MarkdownResources }) {
  return useMemo(() => {
    try {
      const context: DocumentResources | undefined = resources &&
        { ...resources, slugger: new GithubSlugger(), headings: new Map() }
      return <div className="ui-markdown">{renderTokens(new PreviewLexer().lex(children), context)}</div>
    } catch (error) {
      return <Text role="alert">{error instanceof PreviewLimit ? error.message : '无法解析 Markdown 内容。'}</Text>
    }
  }, [children, resources])
}
