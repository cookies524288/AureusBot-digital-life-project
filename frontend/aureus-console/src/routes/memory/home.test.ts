import { expect, test } from 'vitest'

import { resolveAuthNext, resolveRootBookmark } from '../../lib/bookmarks'
import { MEMORY_HOME_PATH, PICTURE_MEMORY_PATH } from './paths'

test('记忆主页接管自身书签，旧图片书签仍直达图片', () => {
  expect(MEMORY_HOME_PATH).toBe('/memory')
  expect(resolveRootBookmark('#memory')).toBe(MEMORY_HOME_PATH)
  expect(resolveRootBookmark('#images')).toBe(PICTURE_MEMORY_PATH)
  expect(resolveAuthNext(MEMORY_HOME_PATH)).toBe(MEMORY_HOME_PATH)
})
