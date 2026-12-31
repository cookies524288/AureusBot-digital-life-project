import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import postcss from 'postcss'
import ts from 'typescript'

import { consoleRoutes } from './composition-graph-routes.mjs'

const consoleRoot = fileURLToPath(new URL('..', import.meta.url))
const localPath = (root, file) => relative(root, file).replaceAll('\\', '/')
const read = path => readFileSync(path, 'utf8')

// Vite injects both startup fragments outside the module graph.
const staticEntries = {
  'index.html': '98b9fa398d825ecfd5c83d94328e529aa04d795240d7af047afb80f93177f667',
  'vite.config.ts': 'dcc55a1370a5802a2a82052e1087ffc008475d59b6170631bd6cb4a96f81941a',
  '../../aureus/web/static/startup-shell.html': 'db36523cc6ea7fba5771043a4e3db9351dea085d6ac02661fc6d2427587ad0e7',
  '../../aureus/web/static/startup-theme.html': 'dbd3615fb4abbe4dd38351f335595e7a330e5290ac65296f31c975344c2708fa',
}

function compilerOptions(root) {
  const config = resolve(root, 'tsconfig.json')
  const defaults = {
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX,
    moduleResolution: ts.ModuleResolutionKind.Bundler,
  }
  if (!existsSync(config)) return defaults
  const { config: data, error } = ts.readConfigFile(config, read)
  if (error) throw new Error(ts.flattenDiagnosticMessageText(error.messageText, '\n'))
  return ts.parseJsonConfigFileContent(data, ts.sys, root, defaults, config).options
}

// The old standalone CSS and dependency fixtures deliberately omit their imported modules.
// Only root selection uses file names. Once reachable, even a test file is production code.
function entries(root, consoleApp, styles) {
  if (consoleApp) {
    for (const [name, expected] of Object.entries(staticEntries)) {
      const path = resolve(root, name)
      if (!existsSync(path) || createHash('sha256').update(read(path).replaceAll('\r\n', '\n')).digest('hex') !== expected) {
        throw new Error(`${name}:1 [production-entry] 静态入口缺失或已变更，请审核并更新入口清单。页面由共享组件绘制。`)
      }
    }
    const main = resolve(root, 'src/main.tsx')
    if (!existsSync(main)) throw new Error('src/main.tsx:1 [production-entry] 缺少控制台入口。')
    return [main]
  }
  for (const name of ['src/main.tsx', 'src/main.ts', 'src/main.jsx', 'src/main.js']) {
    if (existsSync(resolve(root, name))) return [resolve(root, name)]
  }
  const roots = []
  for (const file of ts.sys.readDirectory(resolve(root, 'src'), ['.ts', '.tsx', '.jsx', '.js', '.css'])) {
    if (file.endsWith('.css')) styles.add(resolve(file))
    else if (!/(?:[.-](?:test|spec|fixture)\.|\/(?:__tests__|fixtures)\/)/.test(file)) roots.push(file)
  }
  return roots
}

function stylesFrom(root, options, files) {
  function add(specifier, importer) {
    const candidates = [resolve(specifier.startsWith('/') ? root : dirname(importer), specifier.replace(/^\//, ''))]
    for (const [pattern, targets] of Object.entries(options.paths ?? {})) {
      const [prefix, suffix = ''] = pattern.split('*')
      if (pattern === specifier || (pattern.includes('*') && specifier.startsWith(prefix) && specifier.endsWith(suffix))) {
        const part = specifier.slice(prefix.length, specifier.length - suffix.length)
        for (const target of targets) candidates.push(resolve(options.baseUrl ?? root, target.replace('*', part)))
      }
    }
    const file = candidates.find(ts.sys.fileExists)
    if (!file || !file.endsWith('.css')) {
      throw new Error(`${localPath(root, importer)} [style-import] 样式表必须能静态解析到本地 CSS：${specifier}`)
    }
    files.add(file)
  }
  function follow() {
    // Set iteration also visits newly discovered imports and terminates on cycles.
    for (const file of files) {
      postcss.parse(read(file), { from: file }).walkAtRules(/^import$/i, rule => {
        const specifier = rule.params.match(/^(?:url\(\s*)?["']?([^"'\s);]+)/i)?.[1]
        if (!specifier) throw rule.error('请使用静态 CSS 路径。')
        add(specifier, file)
      })
    }
    return [...files]
  }
  return { add, follow }
}

export function productionGraph(root) {
  const consoleApp = resolve(root) === resolve(consoleRoot)
    || (existsSync(resolve(root, 'package.json')) && JSON.parse(read(resolve(root, 'package.json'))).name === 'aureus-console')
  const files = new Set()
  const roots = entries(root, consoleApp, files)
  const isolated = !consoleApp && !roots.some(file => /^src\/main\.[jt]sx?$/.test(localPath(root, file)))
  const options = { ...compilerOptions(root), allowJs: true, noResolve: false, types: [], noLib: !consoleApp }
  const styles = stylesFrom(root, options, files)
  const host = ts.createCompilerHost(options, true)
  const cache = ts.createModuleResolutionCache(root, host.getCanonicalFileName, options)
  host.resolveModuleNameLiterals = (literals, importer) => literals.map(literal => {
    const name = literal.text
    const specifier = name.startsWith('/') ? resolve(root, name.slice(1)) : name
    const resolved = ts.resolveModuleName(specifier, importer, options, host, cache)
    if (isolated || /[\\/]node_modules[\\/]/.test(importer)) return resolved
    const target = resolved.resolvedModule?.resolvedFileName
    if (name.endsWith('.css')) styles.add(name, importer)
    else if (!target && (consoleApp || /^[./@#]/.test(name) && !name.startsWith('@tanstack/'))) {
      throw new Error(`${localPath(root, importer)} [production-import] 生产依赖无法解析：${name}`)
    } else if (target && !/[\\/]node_modules[\\/]/.test(target)
      && !literal.parent?.importClause?.isTypeOnly && !literal.parent?.isTypeOnly) {
      // The TS resolver can substitute a declaration or TypeScript file while Vite runs JS.
      if (/\.d\.[cm]?ts$/.test(target) || (/\.tsx?$/.test(target) && !/\.tsx?$/.test(name)
        && ts.sys.fileExists(target.replace(/\.tsx?$/, '.js')))) {
        throw new Error(`${localPath(root, importer)} [production-import] 请消除类型与运行时源码歧义：${name}`)
      }
    }
    return resolved
  })
  const program = ts.createProgram(roots, options, host)
  const sources = program.getSourceFiles().filter(file =>
    !file.isDeclarationFile && !/[\\/]node_modules[\\/]/.test(file.fileName))
  for (const source of sources) {
    const path = localPath(root, source.fileName)
    function inspect(node) {
      if (ts.isCallExpression(node)) {
        const dynamic = node.expression.kind === ts.SyntaxKind.ImportKeyword
        const glob = ts.isPropertyAccessExpression(node.expression) && ts.isMetaProperty(node.expression.expression)
          && node.expression.name.text === 'glob'
        if ((dynamic && !(node.arguments[0] && ts.isStringLiteralLike(node.arguments[0])))
          || glob || (ts.isIdentifier(node.expression) && node.expression.text === 'require')) {
          const line = source.getLineAndCharacterOfPosition(node.getStart()).line + 1
          throw new Error(`${path}:${line} [production-import] 控制台入口须使用静态路径导入组件。`)
        }
      }
      ts.forEachChild(node, inspect)
    }
    inspect(source)
  }
  const views = consoleApp ? consoleRoutes(program, root) : []
  return { program, sources, styles: styles.follow(), views }
}
