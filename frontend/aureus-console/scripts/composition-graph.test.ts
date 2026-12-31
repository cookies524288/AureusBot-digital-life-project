import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'
import { afterEach, expect, test } from 'vitest'

import { productionGraph } from './composition-graph.mjs'
import { consoleRoutes } from './composition-graph-routes.mjs'

const consoleRoot = fileURLToPath(new URL('../', import.meta.url))
const directories: string[] = []
afterEach(() => {
  for (const directory of directories.splice(0)) rmSync(directory, { recursive: true, force: true })
})

function fixture(files: Record<string, string>) {
  const root = mkdtempSync(join(tmpdir(), 'aureus-reachability-'))
  directories.push(root)
  for (const [name, content] of Object.entries(files)) {
    const path = join(root, name)
    mkdirSync(dirname(path), { recursive: true })
    writeFileSync(path, content)
  }
  return root
}

test('T1 follows aliases, lazy children, re-exports, production fixtures and CSS imports', () => {
  const root = fixture({
    'tsconfig.json': JSON.stringify({ compilerOptions: { paths: { '@/*': ['./src/*'] } } }),
    'src/main.tsx': "import './shell'; const child = () => import('@/routes/nested')",
    'src/shell.tsx': "import '/src/shared.js'",
    'src/shared.js': 'export const menu = 1',
    'src/routes/nested/index.ts': "export * from '../../hidden.test'",
    'src/hidden.test.ts': "export { default } from './view-fixture'",
    'src/view-fixture.tsx': "import '@/private.css'; export default () => <button/>",
    'src/unused-fixture.tsx': 'export default () => <dialog/>',
    'src/private.css': '/* @import "comment"; */ @import url("./nested.css") screen;',
    'src/nested.css': '@import "./private.css";',
  })
  const { sources, styles } = productionGraph(root)
  const path = (file: string) => relative(root, file).replaceAll('\\', '/')
  expect(sources.map((source: ts.SourceFile) => path(source.fileName)).sort()).toEqual([
    'src/hidden.test.ts', 'src/main.tsx', 'src/routes/nested/index.ts',
    'src/shared.js', 'src/shell.tsx', 'src/view-fixture.tsx',
  ])
  expect(styles.map(path).sort()).toEqual(['src/nested.css', 'src/private.css'])
})

test.each([
  ["import('./missing')", 'production-import'],
  ['import(path)', 'production-import'],
  ["import.meta.glob('./*.tsx')", 'production-import'],
  ["require('./view')", 'production-import'],
  ["import './missing.css'", 'style-import'],
])('T1 rejects uninspectable imports %s', (source, rule) => {
  expect(() => productionGraph(fixture({ 'src/main.ts': source }))).toThrow(rule)
})

test('the retired package loader has no special import privileges', () => {
  const root = fixture({
    'src/main.ts': "import './plugins/loader'",
    'src/plugins/loader.ts': "export const load = (entryPath: string) => import(/* @vite-ignore */ entryPath)",
  })
  expect(() => productionGraph(root)).toThrow('src/plugins/loader.ts:1 [production-import]')
})

test('T1 rejects runtime JavaScript hidden by a declaration', () => {
  const root = fixture({
    'src/main.tsx': "import { draw } from './view.js'; draw()",
    'src/view.d.ts': 'export declare function draw(): void',
    'src/view.js': "export function draw() { document.createElement('dialog') }",
  })
  expect(() => productionGraph(root)).toThrow('运行时源码歧义')
})

test('T1 refuses missing or extra HTML entries even when main.tsx exists', () => {
  const html = readFileSync(resolve(consoleRoot, 'index.html'), 'utf8')
  for (const extra of ['', '<link rel="stylesheet" href="extra.css">', '<script>paint()</script>', '<button/>']) {
    const root = fixture({
      'package.json': JSON.stringify({ name: 'aureus-console' }),
      'src/main.tsx': 'export {}',
      'index.html': extra ? html + extra : '',
    })
    expect(() => productionGraph(root)).toThrow('index.html:1 [production-entry]')
  }
})

test('T1 verifies external renderers with normalized line endings before following the entry', () => {
  const files = ['index.html', 'vite.config.ts', '../../aureus/web/static/startup-shell.html',
    '../../aureus/web/static/startup-theme.html']
  const root = fixture({ 'frontend/aureus-console/package.json': JSON.stringify({ name: 'aureus-console' }) })
  const app = resolve(root, 'frontend/aureus-console')
  for (const file of files) {
    const path = resolve(app, file)
    mkdirSync(dirname(path), { recursive: true })
    const text = readFileSync(resolve(consoleRoot, file), 'utf8').replace(/\r?\n/g, '\r\n')
    writeFileSync(path, text + '/* additional UI */')
    expect(() => productionGraph(app)).toThrow(file + ':1 [production-entry]')
    writeFileSync(path, text)
  }
  expect(() => productionGraph(app)).toThrow('src/main.tsx:1 [production-entry]')
})

test('T1 reconciles real route mounts, lazy panels, redirects and bookmarks', () => {
  const { program, sources, views } = productionGraph(consoleRoot)
  const files = sources.map((file: ts.SourceFile) => relative(consoleRoot, file.fileName).replaceAll('\\', '/'))
  expect(files).toEqual(expect.arrayContaining([
    'src/DesktopTitleBar.tsx', 'src/Shell.tsx', 'src/notices/ToastHost.tsx', 'src/plugins/PluginRuntime.tsx',
    'src/ui/NoticeCard.tsx', 'src/ui/Feedback.tsx', 'src/notices/toast.ts',
    'src/ui/AppShell.tsx', 'src/ui/WindowBar.tsx', 'src/ui/motion/startup.ts', 'src/ui/motion/scrollbar.ts',
    'src/ui/gallery/ShellExamples.tsx', 'src/ui/gallery/TaskExamples.tsx',
    'src/ui/gallery/DesignGallery.tsx', 'src/routes/learning/jargon/index.tsx',
  ]))
  const routes = views.map((view: { route: string }) => view.route)
  expect(routes).toEqual(expect.arrayContaining(['@not-found', '/auth/', '/monitor/logs', '/plugins']))
  for (const path of ['/', '/extensions/$', '/memory/operations', '/memory/inspection']) expect(routes).not.toContain(path)

  // Replace one source in memory to exercise drift without changing a checkout.
  function changed(name: string, before: string, after: string) {
    const options = program.getCompilerOptions()
    const host = ts.createCompilerHost(options, true)
    const original = program.getSourceFile(resolve(consoleRoot, name))
    const replacement = ts.createSourceFile(original.fileName, original.text.replace(before, after), options.target, true)
    host.getSourceFile = path => program.getSourceFile(path) === original ? replacement : program.getSourceFile(path)
    const candidate = ts.createProgram(program.getRootFileNames(), options, host)
    return () => consoleRoutes(candidate, consoleRoot)
  }
  expect(changed('src/router.tsx', 'peopleRoute,', '')).toThrow('路由未挂载')
  expect(changed('src/router.tsx', "path: '/people'", "path: '/extra'")).toThrow('未登记或重复的路由 /extra')
  expect(changed('src/lib/bookmarks.ts', "'/keys',", '')).toThrow('缺少书签 /keys')
  expect(changed('src/lib/bookmarks.ts', "'/people',", "'/extra',")).toThrow('未登记或重复的书签 /extra')
}, 20_000)
