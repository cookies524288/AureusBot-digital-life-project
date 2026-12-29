import { expect, test } from 'vitest'

import { flowGrid } from './FlowBoard'

test('两列之间不足 8px 时默认分行，极窄容器保持可读宽度', () => {
  for (const width of [120, 207]) {
    expect(flowGrid(width, 2)).toMatchObject({ columns: 1, rows: 2, tileWidth: 86, coreWidth: 76 })
  }
  expect(flowGrid(269, 2)).toMatchObject({ columns: 1, rows: 2, tileWidth: 86.08, coreWidth: 76 })
  expect(flowGrid(270, 2)).toMatchObject({ columns: 2, rows: 1, coreWidth: 76 })
  expect(flowGrid(329, 7)).toMatchObject({ columns: 2, rows: 4, stagePadX: 28, coreWidth: 76 })
  expect(flowGrid(1024, 7)).toMatchObject({ columns: 2, rows: 4, stagePadX: 28, tileWidth: 148, coreWidth: 92 })
})
