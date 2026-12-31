import { Lexer, type MarkedToken, type Token } from 'marked'
import { useMemo, type ReactNode } from 'react'

import { Text } from './Composites'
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

// 只使用 Marked 内置语法。网址、语言名和原始 HTML 均不进入元素属性。
function renderTokens(tokens: Token[], depth = 0): ReactNode {
  if (depth > 32) throw new PreviewLimit('内容嵌套过深，无法预览。')
  const nested = (items: Token[]) => renderTokens(items, depth + 1)
  return (tokens as MarkedToken[]).map((token, key) => {
    switch (token.type) {
      case 'space':
      case 'def': return null
      case 'text': return token.tokens ? nested(token.tokens) : token.text
      case 'escape':
      case 'image': return token.text
      case 'link': return nested(token.tokens)
      case 'html': return token.block ? <p key={key} data-literal>{token.raw}</p> : token.raw
      case 'paragraph': return <p key={key}>{nested(token.tokens)}</p>
      case 'heading': {
        const title = nested(token.tokens)
        if (token.depth === 1) return <h4 key={key}>{title}</h4>
        if (token.depth === 2) return <h5 key={key}>{title}</h5>
        return <h6 key={key}>{title}</h6>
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

/** 仅排版可信范围内的文档结构，链接和图片都不加载外部资源。 */
export function Markdown({ children }: { children: string }) {
  return useMemo(() => {
    try {
      return <div className="ui-markdown">{renderTokens(new PreviewLexer().lex(children))}</div>
    } catch (error) {
      return <Text role="alert">{error instanceof PreviewLimit ? error.message : '无法解析 Markdown 内容。'}</Text>
    }
  }, [children])
}
