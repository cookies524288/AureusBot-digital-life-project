import { expect, test } from 'vitest'

import { resolveRootBookmark } from '../../lib/bookmarks'
import { PICTURE_MEMORY_PATH } from './paths'

test('主页候选不替换旧书签，旧图片书签仍直达图片', () => {
  expect(resolveRootBookmark('#memory')).toBe('/legacy#memory')
  expect(resolveRootBookmark('#images')).toBe(PICTURE_MEMORY_PATH)
})
