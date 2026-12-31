import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { Badge } from './Badge'
import { Button } from './Button'
import { CollectionDirectory, CollectionList, CollectionOption } from './Collection'
import { PreviewCard, PreviewList } from './PreviewCard'

test('The preview opens details separately from its side action', () => {
  const html = renderToStaticMarkup(<PreviewList cards label="笔记">
    <PreviewCard title="读书" badges={<Badge>周末</Badge>} aria-haspopup="dialog" onOpen={vi.fn()}
      disabled body={'原文'.repeat(100)} actions={<Button>收藏</Button>} />
  </PreviewList>)
  expect(html).toContain('aria-label="笔记"')
  expect(html).toContain('aria-haspopup="dialog"')
  expect(html).toContain('原文'.repeat(100))
  expect(html).toMatch(/disabled=""[^>]*>.*周末.*<\/button><button[^>]*><span data-button-face="">收藏<\/span><\/button>/)
})

test('Directory exposes the active choice and an independent count', () => {
  const html = renderToStaticMarkup(<CollectionDirectory title="来源" selection="网页">
    <CollectionList label="可用来源">
      <CollectionOption label="网页" description="来源说明" count={0} active onSelect={vi.fn()} />
    </CollectionList>
  </CollectionDirectory>)
  expect(html).toContain('aria-label="可用来源"')
  expect(html).toMatch(/aria-current="true".*网页.*来源说明.*>0<\/span>/)
})
