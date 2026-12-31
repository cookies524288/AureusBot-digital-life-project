import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { relative, resolve } from 'node:path'

import ts from 'typescript'
import { expect, test } from 'vitest'

import { inspectComposition } from './composition-rules.mjs'
import { inspectStyles } from './composition-css.mjs'

// Exercise the real checker and symbol aliases against isolated sources.
function inspect(files: Record<string, string>, entries: string[] = [], entryFile = 'page.tsx', parentRoute?: string) {
  const root = resolve('virtual-console')
  const path = (file: string) => relative(root, file).replaceAll('\\', '/')
  const contents = new Map(Object.entries(files).map(([file, source]) => ['src/' + file, source]))
  const options: ts.CompilerOptions = {
    jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler,
    noLib: true, types: [], paths: { '@/*': [root + '/src/*'] },
  }
  const host = ts.createCompilerHost(options, true)
  host.directoryExists = directory => [...contents.keys()].some(file => file.startsWith(path(directory) + '/'))
  host.fileExists = file => contents.has(path(file))
  host.readFile = file => contents.get(path(file))
  const program = ts.createProgram([...contents.keys()].map(file => resolve(root, file)), options, host)
  const sources = program.getSourceFiles().filter(file => !file.isDeclarationFile)
  const views = entries.map(name => ({ file: program.getSourceFile(resolve(root, 'src', entryFile))!, name, parentRoute }))
  const findings: string[] = []
  inspectComposition({ program, root, sources, views, report(file: ts.SourceFile, node: ts.Node, rule: string, owner: string, replacement: string) {
    expect(owner && replacement).toBeTruthy()
    findings.push([path(file.fileName), file.getLineAndCharacterOfPosition(node.getStart()).line + 1, rule].join(':'))
  } })
  return findings.sort()
}

const library = {
  'ui/Button.tsx': 'export function Button(props: unknown) { return <button /> }',
  'ui/index.ts': 'export { Button } from "./Button"',
}

test('文档渲染器、GFM、标题标识和语法树类型仅供共享 Markdown 组件导入', () => {
  const imports = `import ReactMarkdown, { type Components } from 'react-markdown'
    import remarkGfm from 'remark-gfm'
    import Slugger from 'github-slugger'
    import type { Root } from 'mdast'
    import type { Element } from 'hast'`
  const files = {
    'node_modules/react-markdown/index.d.ts': 'export default function Markdown(): unknown; export type Components = {}',
    'node_modules/remark-gfm/index.d.ts': 'export default function remarkGfm(): void',
    'node_modules/github-slugger/index.d.ts': 'export default class GithubSlugger {}',
    'node_modules/mdast/index.d.ts': 'export type Root = {}',
    'node_modules/hast/index.d.ts': 'export type Element = {}',
    'node_modules/rehype-raw/index.d.ts': 'export default function raw(): void',
    'ui/Markdown.tsx': imports,
  }
  expect(inspect(files)).toEqual([])
  expect(inspect({ ...files, 'page.tsx': imports }))
    .toEqual([1, 2, 3, 4, 5].map(line => `src/page.tsx:${line}:no-external-renderer`))
  for (const source of [
    "import Renderer, { MarkdownAsync } from 'react-markdown'",
    "export { default } from 'react-markdown'",
    "import * as helpers from 'remark-gfm'",
    "import { Root } from 'mdast'",
    "import { Element } from 'hast'",
    "import raw from 'rehype-raw'",
  ]) {
    expect(inspect({ ...files, 'ui/Markdown.tsx': source }), source)
      .toEqual(['src/ui/Markdown.tsx:1:no-external-renderer'])
  }
})

test('Markdown 不能直接写入 HTML 或向渲染器透传未审查的属性', () => {
  expect(inspect({
    'ui/Markdown.tsx': `const unsafe = <div dangerouslySetInnerHTML={{ __html: input }} />
      const spread = <Renderer {...options} />
      element.innerHTML = input`,
  })).toEqual([
    'src/ui/Markdown.tsx:1:no-presentation-prop',
    'src/ui/Markdown.tsx:2:no-presentation-prop',
    'src/ui/Markdown.tsx:3:no-dom-presentation',
  ])
})

test('T2 accepts public controls, aliases, named behavior and inline behavioral props', () => {
  expect(inspect({
    ...library,
    'page.tsx': `import { Button as Save } from "@/ui"
      export const Page = () => <><Save aria-label="保存" {...{ disabled: true }}>保存</Save></>`,
  })).toEqual([])
})

test('3.283 follows public template exports and checks every delegated settings return', () => {
  const entry = 'routes/config/index.tsx'
  const files = {
    'ui/Templates.tsx': 'export function SettingsPage(){return <section/>}',
    'ui/index.ts': 'export { SettingsPage } from "./Templates"',
  }
  const check = (branch: string) => inspect({
    ...files,
    [entry]: 'import Settings from "./settings"; export default function Page(){ return <Settings /> }',
    'routes/config/settings.tsx': `import { SettingsPage as Editor } from "@/ui"
      export default function RuntimeSettings(){
        ${branch}
        return <Editor/>
      }`,
  }, ['default'], entry)
  expect(check('if (busy) return null')).toEqual([])
  expect(check('if (busy) return <></>')).toEqual(['src/routes/config/settings.tsx:3:require-page-template'])
  expect(inspect({
    ...files,
    'page.tsx': 'import { SettingsPage } from "./ui"; export const Logs = () => <SettingsPage style={{}} />',
  }, ['Logs'])).toEqual(['src/page.tsx:1:no-presentation-prop'])
})

test('3.287 checks both stream route branches down to their final templates', () => {
  const library = { 'ui/Templates.tsx': 'export function ConversationPage(){return <section/>}' }
  const check = (source: string, audit: string) => inspect({
    ...library,
    'routes/timeline.tsx': `import { ConversationPage as Page } from '@/ui/Templates'
      export default function Timeline(){return record ? <MemorySource/> : <TimelineAudit/>}
      function MemorySource(){return ${source}}
      function TimelineAudit(){return ${audit}}`,
  }, ['default'], 'routes/timeline.tsx')
  expect(check('<Page/>', '<Page/>')).toEqual([])
  expect(check('<></>', '<Timeline/>')).toEqual([
    'src/routes/timeline.tsx:3:require-page-template', 'src/routes/timeline.tsx:4:require-page-template',
  ])
  const inbox = (catalog: string, settings: string) => inspect({
    ...library,
    'routes/inbox/index.tsx': `import InboxCatalog from './InboxCatalog'
      import Settings from './qq-settings'
      export function InboxBrowserCandidate(){return focus ? <Settings/> : <InboxCandidate/>}
      function InboxCandidate(){return <InboxCatalog/>}`,
    'routes/inbox/InboxCatalog.tsx': `import {ConversationPage} from '@/ui/Templates'
      export default function InboxCatalog(){return ${catalog}}`,
    'routes/inbox/qq-settings/index.tsx': `import Editor from '../../config/settings'
      export default function QQSettings(){return <Editor/>}`,
    'routes/config/settings.tsx': `import {ConversationPage} from '@/ui/Templates'
      export default function RuntimeSettings(){return ${settings}}`,
  }, ['InboxBrowserCandidate'], 'routes/inbox/index.tsx')
  expect(inbox('<ConversationPage/>', '<ConversationPage/>')).toEqual([])
  expect(inbox('<></>', '<></>')).toEqual([
    'src/routes/config/settings.tsx:2:require-page-template', 'src/routes/inbox/InboxCatalog.tsx:2:require-page-template',
  ])
})

test('only component titles can supply hints to the shared tooltip', () => {
  expect(inspect({
    'ui/Badge.tsx': '<span data-tooltip="text"/>',
    'ui/Button.tsx': '<button title="native"/>',
    'ui/Tile.tsx': '<g><title>native</title></g>',
  })).toEqual(['src/ui/Button.tsx:1:no-native-tooltip', 'src/ui/Tile.tsx:1:no-native-view'])
})

test('仅登记的组件可以将指定内容挂载到对应的浮层容器', () => {
  const portal = `import {createPortal} from 'react-dom'
    function WorkbenchFeedback({children}) { return createPortal(children, target) }`
  const types = { 'react-dom.d.ts': 'declare module "react-dom" {export function createPortal(a: any, b: any): any}' }
  expect(inspect({ ...types, 'ui/Templates.tsx': portal })).toEqual([])
  const media = portal.replace('WorkbenchFeedback', 'MediaPreview')
  expect(inspect({ ...types, 'ui/Media.tsx': media.replace('children, target', 'preview, document.body') })).toEqual([])
  expect(inspect({ ...types, 'ui/Media.tsx': media })).toContain('src/ui/Media.tsx:2:no-element-factory')
  const hint = portal.replace('WorkbenchFeedback', 'TooltipHost')
  expect(inspect({ ...types, 'ui/FieldHelp.tsx': hint })).toEqual([])
  expect(inspect({ ...types, 'ui/FieldHelp.tsx': hint.replace('target', 'document.body') }))
    .toEqual(['src/ui/FieldHelp.tsx:2:no-element-factory'])
  const deck = portal.replace('WorkbenchFeedback', 'DeckPortal')
  expect(inspect({ ...types, 'ui/NoticeCard.tsx': deck })).toEqual([])
  expect(inspect({ ...types, 'ui/NoticeCard.tsx': deck.replace('target', 'document.body') }))
    .toEqual(['src/ui/NoticeCard.tsx:2:no-element-factory'])
  expect(inspect({
    ...types,
    'ui/Templates.tsx': portal + `
      function Other() { return createPortal(children, target) }
      function WorkbenchFeedback() { return createPortal(children, document.body) }`,
    'page.tsx': portal,
  })).toEqual([
    'src/page.tsx:1:no-element-factory', 'src/page.tsx:2:no-element-factory',
    'src/ui/Templates.tsx:3:no-element-factory', 'src/ui/Templates.tsx:4:no-element-factory',
  ])
})

test('3.287 confines programmatic download anchors to their named owner and literal tag', () => {
  expect(inspect({
    'ui/download.ts': `document.createElement('a')
      document.createElement('button')
      document.createElement(tag)
      creator.createElement('a')`,
    'routes/download.ts': 'document.createElement("a")',
  })).toEqual([
    'src/routes/download.ts:1:no-element-factory',
    ...[2, 3, 4].map(line => 'src/ui/download.ts:' + line + ':no-element-factory'),
  ])
})

test('3.287 follows the memory alias and accepts only a real nested workbench panel', () => {
  const render = (panel: string, parent = '@memory-workbench') => inspect({
    'ui/Tabs.tsx': 'export function RoutePanel(){return <div/>}',
    'routes/memory/home.tsx': `import Text from './text-route'
      export default function MemoryHome(){return <Text/>}`,
    'routes/memory/text-route.tsx': `import {MemoryPanel} from './memory-page'
      export default function TextMemoryRoute(){return <MemoryPanel>数据</MemoryPanel>}`,
    'routes/memory/memory-page.tsx': `import {RoutePanel} from '@/ui/Tabs'
      export function MemoryPanel(){return ${panel}}`,
  }, ['default'], 'routes/memory/home.tsx', parent)
  expect(render('<RoutePanel/>')).toEqual([])
  expect(render('<></>')).toEqual(['src/routes/memory/memory-page.tsx:2:require-page-template'])
  expect(render('<MemoryPanel/>')).toEqual(['src/routes/memory/memory-page.tsx:2:require-page-template'])
  expect(render('<RoutePanel/>', '@console')).toEqual(['src/routes/memory/text-route.tsx:2:require-page-template'])
})

test('3.283 confines layout styles and unrelated controls to their own modules', () => {
  expect(inspect({
    'ui/Templates.tsx': 'import "./templates.css"; export function Board() { return <button/> }',
    'ui/SettingsLayout.tsx': 'import "./templates.css"; export function Editor() { return <dialog/> }',
    'page.tsx': 'import "./ui/templates.css"',
  })).toEqual([
    'src/page.tsx:1:no-page-css', 'src/ui/SettingsLayout.tsx:1:no-native-view',
    'src/ui/SettingsLayout.tsx:1:no-page-css', 'src/ui/Templates.tsx:1:no-native-view',
  ])
})

test('3.284 grants only the shared notice and feedback controls their own drawing tags', () => {
  expect(inspect({
    'ui/NoticeCard.tsx': 'import "./notices.css"; export const NoticeCard = () => <div><strong/><span/><button/></div>',
    'ui/Feedback.tsx': 'export const Feedback = () => <div><span/><strong/></div>',
    'notices/ToastHost.tsx': 'import "../ui/notices.css"; export const Host = () => <div/>',
  })).toEqual([
    'src/notices/ToastHost.tsx:1:no-native-view', 'src/notices/ToastHost.tsx:1:no-page-css',
    'src/ui/Feedback.tsx:1:no-native-view', 'src/ui/NoticeCard.tsx:1:no-native-view',
  ])
})

test('3.285 confines stage markup to shared controls and keeps toggles in Disclosure', () => {
  expect(inspect({
    'ui/Composites.tsx': 'export const StageRow = () => <details><strong/><span/></details>',
    'routes/round-flow.tsx': 'export const RoundFlow = () => <strong/>',
  })).toEqual([
    'src/routes/round-flow.tsx:1:no-native-view', 'src/ui/Composites.tsx:1:no-native-view',
  ])
})

test('3.287 checks the authenticated shell behind both exact providers without granting them template status', () => {
  const fixture = {
    'plugins/PluginRuntime.tsx': 'export function PluginRuntimeProvider(){ return null }',
    'notices/ToastHost.tsx': 'export function ToastHost(){ return null }',
    'ui/AppShell.tsx': 'export function AppShell(){ return <main/> }',
    'router.tsx': 'import { ConsoleShell } from "./Shell"; export function ProtectedLayout(){ return <ConsoleShell/> }',
  }
  const shell = (root: string) => ({
    ...fixture,
    'Shell.tsx': `import { PluginRuntimeProvider as Runtime } from "./plugins/PluginRuntime"
      import { ToastHost as Notices } from "./notices/ToastHost"
      import { AppShell as Frame } from "./ui/AppShell"
      function Pretend(){ return <Frame/> }
      export function ConsoleShell(){ return ${root} }`,
  })
  const valid = '<Runtime><Notices><Frame/></Notices></Runtime>'
  const check = (root: string) => inspect(shell(root), ['ProtectedLayout'], 'router.tsx')
  expect(check(valid)).toEqual([])
  for (const root of [
    '<Runtime><Notices><Pretend/></Notices></Runtime>',
    '<Pretend><Notices><Frame/></Notices></Pretend>',
    '<Runtime><Notices><Frame/><Pretend/></Notices></Runtime>',
    '<Runtime><Notices children={<Frame/>}/></Runtime>',
    `ok ? ${valid} : <Pretend/>`,
  ]) expect(check(root)).toEqual(['src/Shell.tsx:5:require-page-template'])
  expect(inspect({
    ...shell(valid),
    'page.tsx': 'import { ConsoleShell } from "./Shell"; export const Page = () => <ConsoleShell/>',
  }, ['Page'])).toEqual(['src/page.tsx:1:require-page-template'])
})

test('3.287 keeps page frames, startup motion, shell styles and native controls within their owners', () => {
  expect(inspect({
    'ui/PageFrame.tsx': 'export function PageFrame(){ return <div/> }',
    'ui/AppShell.tsx': 'import { PageFrame } from "./PageFrame"; export const AppShell = () => <main><PageFrame/><a/></main>',
    'page.tsx': 'import { AppShell as Frame } from "./ui/AppShell"; export const Page = () => <Frame/>',
    'ui/WindowBar.tsx': 'import { PageFrame } from "./PageFrame"; export const Bar = () => <header><PageFrame/><button/></header>',
    'ui/motion/startup.ts': 'element.classList.add("open")',
    'ui/gallery/DesignGallery.tsx': 'export const Gallery = () => <option/>',
    'ui/gallery/ShellExamples.tsx': 'export const Preview = () => <nav/>',
    'Shell.tsx': `import "./ui/motion/startup"
      import { PageFrame } from "./ui/PageFrame"
      import "./ui/shell.css"
      document.querySelector(".console-route")
      element.classList.add("open")
      export const Shell = () => <PageFrame style={{}}/>`,
  })).toEqual([
    'src/Shell.tsx:1:no-private-motion', 'src/Shell.tsx:3:no-page-css', 'src/Shell.tsx:4:no-private-selector',
    'src/Shell.tsx:5:no-dom-presentation', 'src/Shell.tsx:6:no-nested-frame', 'src/Shell.tsx:6:no-presentation-prop',
    'src/page.tsx:1:no-nested-frame',
    'src/ui/AppShell.tsx:1:no-native-view', 'src/ui/WindowBar.tsx:1:no-native-view', 'src/ui/WindowBar.tsx:1:no-nested-frame',
    'src/ui/gallery/DesignGallery.tsx:1:no-native-view', 'src/ui/gallery/ShellExamples.tsx:1:no-native-view',
  ])
})

test('3.287 confines measured layout and status artwork to separate dashboard owners', () => {
  expect(inspect({
    'ui/Dashboard.tsx': 'export function Tile(){ return <article><svg/></article> }',
    'ui/PackedBoard.tsx': 'export function PackedBoard(){ return <div><article/></div> }',
    'ui/StatusEmitter.tsx': 'export function Signal(){ return <svg><use/><button/></svg> }',
    'ui/Terminal.tsx': 'export const Screen = () => <section><pre/><img/></section>',
    'routes/overview.tsx': 'import { PackedBoard } from "../ui/PackedBoard"; export const Page = () => <PackedBoard/>',
  }, ['Page'], 'routes/overview.tsx')).toEqual([
    'src/routes/overview.tsx:1:require-page-template', 'src/ui/Dashboard.tsx:1:no-native-view',
    'src/ui/PackedBoard.tsx:1:no-native-view', 'src/ui/StatusEmitter.tsx:1:no-native-view',
    'src/ui/Terminal.tsx:1:no-native-view',
  ])
})

test('3.287 confines table, picker and field markup to their individual owners', () => {
  expect(inspect({
    'ui/DataTable.tsx': 'export function DataTable(){ return <table><option/></table> }',
    'ui/Picker.tsx': 'export function Picker(){ return <div><table/></div> }',
    'ui/editors.ts': 'export { Picker } from "./Picker"',
    'ui/gallery/ResourceExamples.tsx': 'export const Sample = () => <td/>',
    'routes/models/index.tsx': `import { Picker } from "../../ui/editors"
      export const Page = () => <><table/><Picker className="ui-picker"/></>`,
  })).toEqual([
    'src/routes/models/index.tsx:2:no-native-view', 'src/routes/models/index.tsx:2:no-presentation-prop',
    'src/ui/DataTable.tsx:1:no-native-view', 'src/ui/Picker.tsx:1:no-native-view',
    'src/ui/gallery/ResourceExamples.tsx:1:no-native-view',
  ])
})

test('3.289 confines native range markup to the shared slider', () => {
  expect(inspect({
    'ui/PixelSlider.tsx': 'export function PixelSlider(){ return <div><input type="range"/><span/></div> }',
    'ui/editors.ts': 'export { PixelSlider } from "./PixelSlider"',
    'routes/organs/index.tsx': `import { PixelSlider } from "../../ui/editors"
      export const Page = () => <><PixelSlider/><input type="range"/></>`,
    'ui/Management.tsx': 'export const Duplicate = () => <input type="range"/>',
  })).toEqual(['src/routes/organs/index.tsx:2:no-native-view', 'src/ui/Management.tsx:1:no-native-view'])
})

test('3.287 distinguishes the frame context from the frame itself through re-exports', () => {
  expect(inspect({
    'ui/PageFrame.tsx': `export function PageFrameContext(){ return null }
      export function PageFrame(){ return <PageFrameContext><div/></PageFrameContext> }`,
    'ui/index.ts': 'export { PageFrame as Container } from "./PageFrame"',
    'ui/Templates.tsx': 'import { Container } from "./index"; export function TaskPage(){ return <Container/> }',
    'page.tsx': 'import { Container as Panel } from "./ui"; export const Page = () => <Panel/>',
  }, ['Page'])).toEqual([
    'src/page.tsx:1:no-nested-frame', 'src/page.tsx:1:require-page-template',
    'src/ui/Templates.tsx:1:no-nested-frame',
  ])
})

test('3.283 rejects global control overrides and unknown selectors in layout owners', () => {
  const root = mkdtempSync(resolve(tmpdir(), 'aureus-layout-'))
  try {
    const styles = resolve(root, 'src/ui')
    mkdirSync(styles, { recursive: true })
    const templates = resolve(styles, 'templates.css')
    const settings = resolve(styles, 'settings-layout.css')
    const notices = resolve(styles, 'notices.css')
    const shell = resolve(styles, 'shell.css')
    const gallery = resolve(styles, 'gallery/gallery.css')
    mkdirSync(resolve(styles, 'gallery'))
    writeFileSync(shell, '.console-nav .shell-item {}\n#root > .desktop-titlebar .desktop-drag {}\n.ui-btn {}\n.console-nav .other {}\n#root .ui-btn {}')
    writeFileSync(gallery, '.ui-gallery .ui-btn {}\n.ui-btn {}\n.ui-gallery .ui-unknown {}\n.ui-gallery, .ui-icon {}')
    writeFileSync(notices, '.notice-card {}\n.notice-copy .fake {}\n.ui-btn {}\n.leaving {}')
    writeFileSync(templates, '.ui-template > .ui-page-header {}\n.ui-page-header {}\n.ui-template .fake {}')
    writeFileSync(settings, '.cfg-layout .cfg-search .ui-search-field {}\n.ui-btn {}')
    const lines: string[] = []
    inspectStyles(root, [templates, settings, notices, shell, gallery], ({ file, line }: {file: string; line: number}) => {
      lines.push(file + ':' + line)
    })
    expect(lines).toEqual(['src/ui/templates.css:2', 'src/ui/templates.css:3', 'src/ui/settings-layout.css:2',
      'src/ui/notices.css:2', 'src/ui/notices.css:3', 'src/ui/notices.css:4',
      'src/ui/shell.css:3', 'src/ui/shell.css:4', 'src/ui/shell.css:5',
      'src/ui/gallery/gallery.css:2', 'src/ui/gallery/gallery.css:3', 'src/ui/gallery/gallery.css:4'])
  } finally {
    rmSync(root, { recursive: true, force: true })
  }
})

test('T2 checks the actual drawing file, even for a helper, a fake library module or an unrelated native tag', () => {
  expect(inspect({
    'ui/Card.tsx': 'export const Card = () => <dialog />',
    'ui/Fake.tsx': 'export const Fake = () => <div/>',
    'lib/helper.tsx': 'export const Button = () => <section className="card" role="button"/>',
    'page.tsx': 'import { Button } from "./lib/helper"\nexport const Page = () => <Button />',
  })).toEqual([
    'src/lib/helper.tsx:1:no-native-view',
    'src/lib/helper.tsx:1:no-presentation-prop',
    'src/lib/helper.tsx:1:no-presentation-prop',
    'src/ui/Card.tsx:1:no-native-view',
    'src/ui/Fake.tsx:1:no-native-view',
  ])
})

test('T2 rejects presentation and mutable, computed or opaque spreads', () => {
  expect(inspect({
    ...library,
    'page.tsx': `import { Button } from "./ui"
      const attrs = {}
      Object.assign(attrs, { className: "private" })
      const page = <>
        <Button {...attrs} />
        <Button {...{...{style: {color: "red"}}}} />
        <Button {...{[unknown]: "x"}} />
        <Button role="switch" />
        <Button dangerouslySetInnerHTML={{__html: ""}} />
        <Button className="ui-btn" style={{}} />
      </>`,
  })).toEqual([
    'src/page.tsx:10:no-presentation-prop', 'src/page.tsx:10:no-presentation-prop',
    'src/page.tsx:5:no-opaque-props', 'src/page.tsx:6:no-opaque-props', 'src/page.tsx:7:no-opaque-props',
    'src/page.tsx:8:no-presentation-prop', 'src/page.tsx:9:no-presentation-prop',
  ])
})

test('T2 covers re-exported, renamed and computed factories, raw markup, DOM creation and mutation', () => {
  expect(inspect({
    'lib/create.ts': 'export { createElement as draw } from "react"',
    'page.tsx': `import { draw as make } from "./lib/create"
      import * as React from "react"
      const key = "createElement"
      const alias = key
      React[alias]("input")
      React["create" + "Element"]("button")
      const { createElement: render } = React
      document.createElementNS("", "svg")
      el.innerHTML = "<button/>"
      el.innerText = "copy"
      el.textContent = "copy"
      const css = el.style
      const Tag = "button"
      const page = <Tag />
      make("button")`,
  })).toEqual([
    'src/lib/create.ts:1:no-element-factory',
    ...[5, 6, 7, 8].map(line => 'src/page.tsx:' + line + ':no-element-factory'),
    ...[9, 10, 11, 12].map(line => 'src/page.tsx:' + line + ':no-dom-presentation'),
    'src/page.tsx:14:no-dynamic-element',
  ].sort())
})

test('T2 checks each actual route return, excluding nested callbacks, unused examples and imitations', () => {
  expect(inspect({
    ...library,
    'page.tsx': `import { Button as ResourcePage } from "./ui"
      export default function Page() {
        const unused = () => <ResourcePage/>
        if (!ready) return null
        return <ResourcePage/>
      }
      export const Logs = () => <></>`,
  }, ['default', 'Logs'])).toEqual(['src/page.tsx:5:require-page-template', 'src/page.tsx:7:require-page-template'])
})

test('T2 only a nested workbench panel can rely on its parent for the page template', () => {
  const files = {
    'ui/Tabs.tsx': 'export function RoutePanel(){return <div/>}',
    'ui/index.ts': 'export { RoutePanel } from "./Tabs"',
    'page.tsx': 'import { RoutePanel as Panel } from "./ui"; export const Logs = () => <Panel/>',
  }
  expect(inspect(files, ['Logs'], 'page.tsx', '@monitor-workbench')).toEqual([])
  expect(inspect(files, ['Logs'], 'page.tsx', '@console')).toEqual(['src/page.tsx:1:require-page-template'])
})

test('T3 follows indirect reverse dependencies and forbids styles, selectors and animation outside their owners', () => {
  expect(inspect({
    'ui/Card.tsx': 'import { page } from "@/lib/barrel"',
    'lib/barrel.ts': 'export { page } from "../routes/page"',
    'routes/page.ts': `export const page = () => import("./skin.css")
      document.querySelector(".ui-dialog-body")
      el.animate(frames)
      const { animate: start } = el
      new KeyframeEffect(el, frames)
      export * from "../ui/motion/controller"`,
    'ui/motion/controller.ts': 'element.animate(frames)',
    'ui/motion/fake.ts': 'element.animate(frames)',
  })).toEqual([
    'src/routes/page.ts:1:no-page-css', 'src/routes/page.ts:2:no-private-selector',
    'src/routes/page.ts:3:no-raw-animation', 'src/routes/page.ts:4:no-raw-animation',
    'src/routes/page.ts:5:no-raw-animation', 'src/routes/page.ts:6:no-private-motion',
    'src/ui/Card.tsx:1:ui-no-business-dependency', 'src/ui/motion/fake.ts:1:no-raw-animation',
  ])
})
