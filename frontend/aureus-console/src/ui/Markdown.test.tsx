import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { Markdown } from './Markdown'

function preview(source: string) {
  return renderToStaticMarkup(<Markdown>{source}</Markdown>)
}

test('文档标题位于卡片标题下，保留嵌套列表、任务和表格的语义', () => {
  const html = preview([
    '# 标题', '## 安装', '#### 进度', '3. 先**下载**', '   - [x] 已完成', '   - [ ] *下一步*',
    '', '> ~~旧版~~  ', '> `新版`', '', '---', '', '| 操作 | 次数 |', '| --- | ---: |', '| 读取 | 5 |',
  ].join('\n'))
  for (const part of ['<h4>标题</h4>', '<h5>安装</h5>', '<h6>进度</h6>', '<ol start="3"><li>先<strong>下载</strong>',
    '<ul><li>', '☑', '☐', '<em>下一步</em>', '<blockquote>', '<del>旧版</del>', '<br', '<code>新版</code>',
    '<hr', '<th scope="col">操作</th>', '<td data-align="right">5</td>']) expect(html).toContain(part)
})

test('未授权资源时只显示链接文字、图片替代文字及原始标签，代码不可变成标记', () => {
  const html = preview([
    '[**文档**](https://example.org/docs) ![示意图](https://example.org/logo.png)',
    '正文 <i>保留</i>。', '', '<iframe src="x"></iframe>', '', '```html', '<img src="x">', '```',
  ].join('\n'))
  expect(html).toContain('<strong>文档</strong> 示意图')
  expect(html).toContain('&lt;i&gt;保留&lt;/i&gt;')
  expect(html).toContain('&lt;iframe')
  expect(html).toContain('<code>&lt;img')
  expect(html).not.toMatch(/example\.org|<(a|img|iframe)\b/)
})

test('目录能引用后面的格式化标题，重名依次避开已有后缀，定位范围只在本份文档', () => {
  const resources = { link: (href: string) => href, image: () => undefined }
  const links = '[步骤](#中文-quick-start_v2) [首项](#GO) [次项](#go-1) [末项](#go-2) [缺失](#go-3)'
  const source = [links, '## 中文： **Quick** `Start_v2`！', '## Go', '## go-1', '> ## Go'].join('\n\n')
  const markup = renderToStaticMarkup(<Markdown resources={resources}>{source}</Markdown>)
  for (const name of ['中文-quick-start_v2', 'go', 'go-1', 'go-2']) expect(markup).toContain('href="#' + name + '"')
  expect(markup.match(/tabindex="-1"/gi)).toHaveLength(4)
  expect(markup).not.toMatch(/#go-3|target="_blank"/)
  expect(markup).toContain('缺失')
  expect(renderToStaticMarkup(<Markdown resources={resources}>{links}</Markdown>)).not.toContain('<a ')
  expect(preview(source)).not.toMatch(/<a |tabindex="-1"/i)
})

test('带链接的图片独立放大，外链放在按钮后面且不嵌套其他链接', () => {
  const resources = { link: () => 'https://example.org/', image: () => '/preview' }
  const html = renderToStaticMarkup(<Markdown resources={resources}>
    {'[**![截图](img.png)**](doc.md) [](doc.md)'}
  </Markdown>)
  expect(html).toContain('aria-label="查看截图"')
  expect(html).toContain('src="/preview"')
  expect(html).toContain('>打开链接</a>')
  expect(html).toContain('>https://example.org/</a>')
  expect(html.indexOf('</button>')).toBeLessThan(html.indexOf('<a '))
  expect(html).not.toMatch(/<figure|<dialog/)
})

test('嵌套层级与表格自动补齐的空单元格过多时，提示预览限制', () => {
  expect(preview('> '.repeat(50) + '正文')).toContain('内容嵌套过深')
  const sparse = '标题|'.repeat(150) + '\n' + '---|'.repeat(150) + '\n' + '|值|\n'.repeat(60)
  const html = preview(sparse + '\n' + sparse)
  expect(html).toContain('role="alert"')
  expect(html).toContain('表格或段落数量超出预览限制')
})
