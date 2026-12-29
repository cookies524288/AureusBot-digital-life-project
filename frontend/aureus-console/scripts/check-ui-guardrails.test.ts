import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, expect, test } from 'vitest'
import { inspectLegacy } from './check-ui-guardrails.mjs'

const script = fileURLToPath(new URL('./check-ui-guardrails.mjs', import.meta.url))
const directories: string[] = []

afterEach(() => {
  for (const directory of directories.splice(0)) rmSync(directory, { recursive: true, force: true })
})

function fixture(files: Record<string, string>, config: unknown) {
  const root = mkdtempSync(join(tmpdir(), 'aureus-ui-'))
  directories.push(root)
  for (const directory of ['routes', 'plugins', 'notices', 'ui']) {
    mkdirSync(join(root, 'src', directory), { recursive: true })
  }
  for (const [filename, source] of Object.entries({ 'src/shell.css': '', ...files })) {
    const file = join(root, filename)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, source, 'utf8')
  }
  const configPath = join(root, 'custom.json')
  writeFileSync(configPath, JSON.stringify(config), 'utf8')
  return { root, configPath }
}

// D310 token tests are independent of D536. A valid token does not authorize page CSS.
function run(files: Record<string, string>, config: unknown = {}) {
  const { root, configPath } = fixture(files, config)
  const errors: string[] = []
  try {
    const passed = inspectLegacy(root, configPath, (line: string) => errors.push(line))
    return { status: passed ? 0 : 1, stderr: errors.join('\n') }
  } catch (error) {
    return { status: 1, stderr: '[configuration] ' + error }
  }
}

function cli(files: Record<string, string>, config: unknown = {}) {
  const { root, configPath } = fixture(files, config)
  return spawnSync(process.execPath, [script, '--root', root, '--config', configPath], { encoding: 'utf8' })
}

test('命令行同时检查组件与样式，含旧规则与源行号', () => {
  const result = cli({
    'src/main.tsx': 'import "./routes/view.css"\nexport const View = () => <button>运行</button>',
    'src/routes/view.css': [
      '/* page styles */',
      '.page { display: grid; color: #fff; }',
      '.page .ui-switch-track { transition: color var(--motion-fast); }',
    ].join('\n'),
  })
  expect(result.status).toBe(1)
  expect(result.stderr).toContain('src/main.tsx:2 —')
  expect(result.stderr).toContain('[no-hardcoded-color] src/routes/view.css:2 —')
  expect(result.stderr).toContain('[no-page-css] src/routes/view.css:2 —')
  expect(result.stderr).toContain('[no-private-selector] src/routes/view.css:3 —')
  expect(result.stderr).toContain('[no-private-motion] src/routes/view.css:3 — src/ui/motion/')
})

test('命令行拒绝永久例外，允许无违规组合', () => {
  const approved = cli({ 'src/main.tsx': 'export const Title = () => <>标题</>' })
  expect(approved.stderr).toBe('')
  expect(approved.status).toBe(0)
  expect(approved.stdout).toContain('前端架构检查通过')
  const denied = cli({}, { exceptions: [{ file: 'src/routes/graph.css', rule: 'no-hardcoded-color', reason: '绘图' }] })
  expect(denied.status).toBe(1)
  expect(denied.stderr).toContain('永久例外清单必须为空')
})

test('允许页面布局、变量色、注释和单向导入', () => {
  const result = run({
    'src/routes/settings/page.css': [
      '/* #fff; @keyframes demo {}; dialog::backdrop {} */',
      '#abc { display: grid; color: var(--mat-card-text); }',
      '.page :is(.ui-select, .ui-select-wrap) { width: 100%; }',
      '.page { box-shadow: 0 0 0 rgb(var(--ping-rgb) / .45); color: hsl(var(--primary)); }',
      '.page::before { content: "/* #fff */"; background: transparent; }',
      '.page { filter: url(#abc); }',
    ].join('\n'),
    'src/routes/settings/index.tsx': 'import { Button } from "../../ui"',
    'src/ui/nested/Card.tsx': [
      '/* import "../../routes/old.ts" */',
      'const sample = `import("../../plugins/old")`',
      'import { Card } from "../Card"',
      'export { useTheme } from "../../lib/theme"',
      '// export * from "../../Shell"',
    ].join('\n'),
  })
  expect(result.status).toBe(0)
  expect(result.stderr).toBe('')
})

test('报告颜色、控件皮肤与关键帧的相对路径及原始行号', () => {
  const result = run({
    'src/routes/bad.css': [
      '/* 文档里的 #fff 不是 CSS 声明。',
      '   rgb(1 2 3) */',
      '.page { color: #fff; }',
      '.page { box-shadow: 0 2px 0 rgba(0,0,0,.5); }',
      '.page { background: hsl(15 50% 50%); }',
      '.page select { background: url("data:image/svg+xml,%3Csvg%3E"); }',
      'dialog::backdrop { color: currentColor; }',
      'dialog[open] { animation: flip 1s; }',
      '.page button:active { box-shadow: 0 2px 0 var(--gold); }',
      '.page .ui-switch-track { inline-size: 15px; }',
      '@media (prefers-reduced-motion: no-preference) {',
      '  @keyframes flip { from { opacity: 0; } to { opacity: 1; } }',
      '}',
    ].join('\n'),
  })
  expect(result.status).toBe(1)
  for (const line of [3, 4, 5]) expect(result.stderr).toContain(`[no-hardcoded-color] src/routes/bad.css:${line} —`)
  for (const line of [6, 7, 8, 9, 10]) expect(result.stderr).toContain(`[no-route-widget-skin] src/routes/bad.css:${line} —`)
  expect(result.stderr).toContain('[no-route-keyframes] src/routes/bad.css:12 —')
  expect(result.stderr.split('\n').filter(Boolean)).toHaveLength(9)
})

test('拦截静态、重新导出、动态及仅副作用导入的反向依赖', () => {
  const result = run({
    'src/ui/nested/bad.tsx': [
      'import {',
      '  makeRoute as build,',
      '} from "../../routes/overview"',
      'export type { Plugin } from "../../plugins/PluginHost"',
      'const lazy = () => import("../../Shell.tsx")',
      'import "..\\..\\routes\\shared.css"',
    ].join('\r\n'),
  })
  expect(result.status).toBe(1)
  for (const line of [3, 4, 5, 6]) expect(result.stderr).toContain(`[ui-no-reverse-import] src/ui/nested/bad.tsx:${line} —`)
  expect(result.stderr.split('\n').filter(Boolean)).toHaveLength(4)
})

test('临时清单及其清理命令都不再可用', () => {
  const files = {
    'src/main.tsx': 'export const View = () => <button>旧按钮</button>',
    'scripts/composition-inventory.json': '[{"rule":"no-native-view"}]',
  }
  const result = cli(files)
  expect(result.status).toBe(1)
  expect(result.stderr).toContain('[no-native-view] src/main.tsx:1')
  const { root } = fixture(files, {})
  const prune = spawnSync(process.execPath, [script, '--root', root, '--prune'], { encoding: 'utf8' })
  expect(prune.status).toBe(1)
  expect(prune.stderr).toContain('--prune')
})

test('报告路由、插件、提醒与外壳里的硬编码间距或字号', () => {
  const result = run({
    'src/routes/nested/layout.css': [
      '@media (max-width: 820px) {',
      '  .page { padding: var(--space-sm) 8px; }',
      '  .page { margin-inline: -0.5rem; column-gap: 2em; }',
      '  .page { padding-block: calc(8px + 2px); }',
      '  .page { gap: calc(var(--layout-stack-gap) + 4px) .5EM; }',
      '  .page { font-size: clamp(12px, 2vw, 20px); }',
      '  .page { font-size: var(--local-font, 1rem); }',
      '  .page { font-size: calc(1e1px); }',
      '}',
    ].join('\r\n'),
    'src/plugins/host.css': '.host { margin-inline-start: 6PX; }',
    'src/notices/notices.css': '.notice { font-size: 10pt; }',
    'src/shell.css': '.shell { row-gap: 1rem; }',
    'src/ui/shell.css': '.console-nav { gap: 6px; }',
  })
  expect(result.status).toBe(1)
  for (const line of [2, 3, 4, 5]) {
    expect(result.stderr).toContain(`[no-hardcoded-spacing] src/routes/nested/layout.css:${line} —`)
  }
  for (const line of [6, 7, 8]) {
    expect(result.stderr).toContain(`[no-hardcoded-font-size] src/routes/nested/layout.css:${line} —`)
  }
  expect(result.stderr).toContain('[no-hardcoded-spacing] src/plugins/host.css:1 —')
  expect(result.stderr).toContain('[no-hardcoded-font-size] src/notices/notices.css:1 —')
  expect(result.stderr).toContain('[no-hardcoded-spacing] src/shell.css:1 —')
  expect(result.stderr).toContain('[no-hardcoded-spacing] src/ui/shell.css:1 —')
  expect(result.stderr.split('\n').filter(Boolean)).toHaveLength(11)
})

test('允许零值、像素微调、布局变量、字号变量及专用几何属性', () => {
  const result = run({
    'src/routes/layout.css': [
      '.page { padding: 0 -1px 2px; margin: auto 0px; row-gap: normal; }',
      '.page { padding-inline: var(--layout-page-x); margin-block: inherit; }',
      '.page { gap: calc(var(--layout-stack-gap) + (4px * 2)); }',
      '.page { font-size: var(--text-body); font-size: inherit; }',
      '.page { font-size: calc(var(--text-h2) - 1px); }',
      '.page { font-size: 90%; transform: translateY(12px); width: 4em; }',
      '.page::before { content: "margin: 8px"; /* font-size: 3rem; */ }',
    ].join('\n'),
    'src/ui/tokens.css': ':root { --space-sm: 10px; --text-body: 16px; font-size: 16px; }',
    'src/shell.css': '.shell { gap: var(--space-sm); color: #123; }',
  })
  expect(result.status).toBe(0)
  expect(result.stderr).toBe('')
})

test('检查器不接受指定单条规则的永久例外', () => {
  const result = run({
    'src/routes/graph.css': '.node { margin-left: -3.5px; }',
  }, { exceptions: [{ file: 'src/routes/graph.css', rule: 'no-hardcoded-spacing', reason: '图元以绘图锚点为中心。' }] })
  expect(result.status).toBe(1)
  expect(result.stderr).toContain('永久例外清单必须为空')
})

test('报告所有受检位置的硬编码圆角和层级', () => {
  const result = run({
    'src/routes/nested/shapes.css': [
      '@media (width > 640px) {',
      '  .shape { border-radius: 50% 11px / 0 var(--radius-xs); }',
      '  .shape { border-top-left-radius: 0.5rem; }',
      '  .shape { border-start-end-radius: var(--mat-card-radius, 16px); }',
      '  .shape { z-index: 2 !important; }',
      '  .shape { z-index: var(--layer-dialog, 30); }',
      '}',
    ].join('\n'),
    'src/plugins/host.css': '.host { border-radius: 3vw; }',
    'src/notices/notices.css': '.notice { z-index: 900; }',
    'src/shell.css': '.shell { border-end-start-radius: 1em; z-index: -2; }',
  })
  expect(result.status).toBe(1)
  for (const line of [2, 3, 4]) expect(result.stderr).toContain(`[no-hardcoded-radius] src/routes/nested/shapes.css:${line} —`)
  for (const line of [5, 6]) expect(result.stderr).toContain(`[no-hardcoded-z-index] src/routes/nested/shapes.css:${line} —`)
  expect(result.stderr).toContain('[no-hardcoded-radius] src/plugins/host.css:1 —')
  expect(result.stderr).toContain('[no-hardcoded-z-index] src/notices/notices.css:1 —')
  expect(result.stderr).toContain('[no-hardcoded-radius] src/shell.css:1 —')
  expect(result.stderr).toContain('[no-hardcoded-z-index] src/shell.css:1 —')
  expect(result.stderr.split('\n').filter(Boolean)).toHaveLength(9)
})

test('允许标准形状、层级保留值、材质变量和主题定义', () => {
  const result = run({
    'src/routes/shapes.css': [
      '.shape { border-radius: 0 0px 50% 999px; border-top-right-radius: inherit; }',
      '.shape { border-radius: var(--mat-card-radius, var(--radius-panel)); border-end-end-radius: var(--radius-xs) 0; }',
      '.shape { border-radius: initial; border-start-start-radius: unset; }',
      '.shape { z-index: 0; z-index: -1; z-index: auto; z-index: inherit; z-index: initial; z-index: unset; }',
      '.shape { z-index: var(--layer-nav, 0) !important; }',
      '.shape::before { content: "border-radius: 8px; z-index: 10"; /* z-index: 30; */ }',
    ].join('\n'),
    'src/ui/tokens.css': ':root { --radius-sm: 10px; --layer-dialog: 200; border-radius: 4px; z-index: 5; }',
  })
  expect(result.status).toBe(0)
  expect(result.stderr).toBe('')
})

test.each([
  { file: 'src/routes/*.css', rule: 'no-hardcoded-color', reason: '不允许通配符' },
  { file: 'src/routes/subdir', rule: 'no-hardcoded-color', reason: '不允许目录' },
  { file: 'src/routes/ok.css', rule: 'no-hardcoded-color', reason: '            ' },
  { file: 'src/routes/ok.css', rule: 'misspelled', reason: '不允许未知规则' },
])('拒绝无效的精确例外 $file $rule $reason', entry => {
  const result = run({}, { exceptions: [entry] })
  expect(result.status).toBe(1)
  expect(result.stderr).toContain('[configuration]')
})
