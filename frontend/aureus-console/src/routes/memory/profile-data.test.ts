import { afterEach, expect, test, vi } from 'vitest'
import {
  browseProfiles, changeMaintenance, draftProfileEdit, previewMaintenance, readAliases, readMaintenance,
  writeAliases, type MaintenanceDetails,
} from './profile-data'
import { PROFILE_MAINTENANCE_PATH } from './paths'

const source = { instance: '合成实例', kind: 'person_profile_snapshots', source_key: 'group/1' }
const signal = new AbortController().signal
afterEach(() => vi.unstubAllGlobals())

test('画像目标、默认最新、历史查询和分页使用原 API', async () => {
  const fetch = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ items: [], total: 0 })))
  vi.stubGlobal('fetch', fetch)
  expect(PROFILE_MAINTENANCE_PATH).toBe('/memory/profiles')
  await browseProfiles({ search: '  群名片  ', includeVersions: false, page: 0 }, signal)
  await browseProfiles({ search: '12', includeVersions: true, page: 2 }, signal)
  const params = fetch.mock.calls.map(([path]) => Object.fromEntries(new URL(path as string, 'http://example.invalid').searchParams))
  expect(params).toEqual([{ q: '群名片', offset: '0', limit: '12', include_versions: 'false' },
    { q: '12', offset: '24', limit: '12', include_versions: 'true' }])
  expect(fetch.mock.calls[1][1]).toMatchObject({ signal, credentials: 'same-origin' })
})

test('保留来源标识、未改覆盖与证据顺序，别名与计划不串写', async () => {
  const fetch = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ ok: true })))
  vi.stubGlobal('fetch', fetch)
  const details: MaintenanceDetails = {
    choices: ['甲', '乙'], effective: { summary: '来源正文', aliases: ['来源别名'], evidence: [0, 1] },
    edit: { summary: null, aliases: null, evidence: null }, history: [],
  }
  expect(draftProfileEdit(details, '来源正文', '来源别名', [0, 1])).toEqual(details.edit)
  const edit = draftProfileEdit(details, ' 新正文 ', ' 人工甲\n\n人工乙 ', [])
  expect(edit).toEqual({ summary: '新正文', aliases: ['人工甲', '人工乙'], evidence: [] })
  await readMaintenance(source, signal)
  await previewMaintenance(source, edit, signal)
  await changeMaintenance('opaque/id', 'apply', signal)
  await changeMaintenance('opaque/id', 'undo', signal)
  await readAliases(18, signal)
  await writeAliases(18, ['手工别名'], signal)
  await writeAliases(18, null, signal)
  expect(new URL(fetch.mock.calls[0][0], 'http://example.invalid').searchParams.get('source')).toBe(JSON.stringify(Object.values(source)))
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ source: JSON.stringify(Object.values(source)), edit })
  expect(fetch.mock.calls.slice(2).map(([path, options]) => [path, options.method, options.body && JSON.parse(options.body)])).toEqual([
    ['/api/resources/profiles/maintenance/opaque%2Fid/apply', 'POST', undefined],
    ['/api/resources/profiles/maintenance/opaque%2Fid/undo', 'POST', undefined],
    ['/api/resources/profiles/18/aliases', undefined, undefined],
    ['/api/resources/profiles/18/aliases', 'PATCH', { aliases: ['手工别名'] }],
    ['/api/resources/profiles/18/aliases', 'PATCH', { aliases: null }],
  ])
})
