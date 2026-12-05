import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { StatusEmitter } from './overview-motion'

const overviewStyles = readFileSync(new URL('./overview.css', import.meta.url), 'utf8')

test('总览星盘接入环境动效与材质包', () => {
  expect(renderToStaticMarkup(<StatusEmitter state="idle" />)).toContain('data-motion-slot="ambient-orbit"')
  for (const slot of ['star', 'wave', 'ring']) expect(overviewStyles).toContain(`var(--mat-overview-${slot}-color)`)
  expect(overviewStyles).not.toContain('@keyframes')
})
