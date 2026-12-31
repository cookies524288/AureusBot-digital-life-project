import { dirname, relative, resolve } from 'node:path'

import ts from 'typescript'

import { layouts, owners, styleEntries, templates } from './composition-owners.mjs'

const motion = new Set(['src/ui/motion/controller.ts', 'src/ui/motion/presets.ts', 'src/ui/motion/smooth-scroll.ts',
  'src/ui/motion/updates.ts', 'src/ui/motion/overlay.ts', 'src/ui/motion/tilt.ts',
  'src/ui/motion/startup.ts', 'src/ui/motion/scrollbar.ts', 'src/ui/motion/layout.ts'])
const portalOwners = new Map([
  ['src/ui/Templates.tsx', ['WorkbenchFeedback', 'children', 'target']],
  ['src/ui/NoticeCard.tsx', ['DeckPortal', 'children', 'target']],
  ['src/ui/FieldHelp.tsx', ['TooltipHost', 'children', 'target']],
  ['src/ui/Media.tsx', ['MediaPreview', 'preview', 'document.body']],
])
const themePack = 'src/lib/theme-pack.ts'
const markdown = 'src/ui/Markdown.tsx'
const frames = new Set(['src/ui/AppShell.tsx', 'src/ui/gallery/DesignGallery.tsx'])
const shells = new Set(['src/Shell.tsx', 'src/ui/gallery/ShellExamples.tsx'])

const badProps = /^(?:class(?:Name|Names)?|styles?|css|sx|as|asChild|component|dangerouslySetInnerHTML|innerHTML|is|data-motion(?:-.+)?|data-ui-.+)$/
const passiveRole = /^(?:status|alert|region|group|list|listitem|note|heading|presentation|none)$/
const factory = /^(?:createElement(?:NS)?|cloneElement|createPortal|createFactory|jsx|jsxs|jsxDEV|createRoot|hydrateRoot)$/
const domMethods = /^(?:innerHTML|outerHTML|innerText|outerText|textContent|insertAdjacentHTML|insertAdjacentElement|createContextualFragment|createTextNode|replaceChildren|appendChild|attachShadow|adoptedStyleSheets|insertRule|cssText|className|classList|getContext|setHTML(?:Unsafe)?|setAttribute(?:NS)?|toggleAttribute)$/
const animation = /^(?:animate|startViewTransition|Animation|KeyframeEffect|ViewTimeline|ScrollTimeline)$/
const shellClasses = layouts.get('src/ui/shell.css').roots
const privateUi = new RegExp(`(?:^|[\\s>,+~:(])\\.(?:ui-[\\w-]+|${[...shellClasses].join('|')})(?![\\w-])`)
const business = /^src\/(?:routes\/|plugins\/|notices\/|(?:Shell|router|DesktopTitleBar|main)\.[jt]sx?$)/
const controlReplacement = {
  button: 'Button / IconButton', input: 'Input / Switch / FilePicker', select: 'Select',
  textarea: 'Textarea', dialog: 'Dialog / Drawer', details: 'Disclosure', a: 'NavItem',
}

function unpack(node) {
  while (node && (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isSatisfiesExpression(node)
    || ts.isNonNullExpression(node) || ts.isTypeAssertionExpression(node))) node = node.expression
  return node
}

function resolveSymbol(checker, symbol) {
  return symbol?.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol
}

function declaration(checker, expression) {
  return resolveSymbol(checker, checker.getSymbolAtLocation(expression))?.valueDeclaration
}

function stringKey(checker, key) {
  const value = unpack(key)
  if (ts.isStringLiteralLike(value)) return value.text
  if (ts.isBinaryExpression(value) && value.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    const left = stringKey(checker, value.left)
    const right = stringKey(checker, value.right)
    if (left !== undefined && right !== undefined) return left + right
  }
  const type = checker.getTypeAtLocation(value)
  if (type.isStringLiteral()) return type.value
}

function keyOf(checker, name) {
  if (ts.isComputedPropertyName(name)) return stringKey(checker, name.expression)
  return name.text
}

function presentation(name, value) {
  return !name || badProps.test(name) || (name === 'role' && !(value && ts.isStringLiteralLike(value) && passiveRole.test(value.text)))
}

// Even const objects with narrow annotations can acquire extra properties before render.
function safeSpread(checker, expression) {
  const value = unpack(expression)
  return ts.isObjectLiteralExpression(value) && value.properties.every(prop => ts.isSpreadAssignment(prop)
    ? safeSpread(checker, prop.expression) : !presentation(keyOf(checker, prop.name), unpack(prop.initializer)))
}

function importedModule(node) {
  if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return node.moduleSpecifier
  if (ts.isImportEqualsDeclaration(node) && ts.isExternalModuleReference(node.moduleReference)) return node.moduleReference.expression
  if (ts.isCallExpression(node) && (node.expression.kind === ts.SyntaxKind.ImportKeyword
    || (ts.isIdentifier(node.expression) && node.expression.text === 'require'))) return node.arguments[0]
}

// A provider is transparent only at this boundary, with exactly one child and no other props.
function shellRoot(node, checker, path) {
  function from(tag, file, name) {
    const origin = declaration(checker, tag)
    return origin?.name?.text === name && path(origin.getSourceFile()) === file
  }
  for (const [file, name] of [['src/plugins/PluginRuntime.tsx', 'PluginRuntimeProvider'], ['src/notices/ToastHost.tsx', 'ToastHost']]) {
    if (!ts.isJsxElement(node) || node.openingElement.attributes.properties.length
      || !from(node.openingElement.tagName, file, name)) return false
    const children = node.children.filter(child => !ts.isJsxText(child) || child.text.trim())
    if (children.length !== 1) return false
    node = children[0]
  }
  const app = ts.isJsxElement(node) ? node.openingElement : node
  return (ts.isJsxOpeningElement(app) || ts.isJsxSelfClosingElement(app)) && from(app.tagName, 'src/ui/AppShell.tsx', 'AppShell')
}

// These edges delegate a route branch, never authorize a business renderer as a template.
const renderers = new Map([
  ['src/routes/memory/home.tsx#MemoryHome', ['src/routes/memory/text-route.tsx#TextMemoryRoute']],
  ['src/routes/inbox/index.tsx#InboxBrowserCandidate', [
    'src/routes/inbox/index.tsx#InboxCandidate',
    'src/routes/inbox/qq-settings/index.tsx#QQSettings',
  ]],
  ['src/routes/inbox/index.tsx#InboxCandidate', ['src/routes/inbox/InboxCatalog.tsx#InboxCatalog']],
  ['src/routes/inbox/qq-settings/index.tsx#QQSettings', ['src/routes/config/settings.tsx#RuntimeSettings']],
  ['src/routes/timeline.tsx#Timeline', ['src/routes/timeline.tsx#TimelineAudit', 'src/routes/timeline.tsx#MemorySource']],
])

// Inspect every rendered branch, excluding nested callbacks and unused JSX expressions.
function checkView({ file, name, implementation, parentRoute, shell }, checker, path, report) {
  const module = checker.getSymbolAtLocation(file)
  const exported = module && checker.getExportsOfModule(module).find(symbol => symbol.name === name)
  let source = implementation ?? resolveSymbol(checker, exported)?.valueDeclaration
    ?? file.statements.find(statement => ts.isFunctionDeclaration(statement) && statement.name?.text === name)
  if (source && ts.isVariableDeclaration(source)) source = unpack(source.initializer)
  if (source && ts.isExportAssignment(source)) source = unpack(source.expression)
  const reject = node => report(node.getSourceFile(), node, 'require-page-template', 'src/ui', '使用已登记页面模板作为返回根节点')
  if (!source?.body) {
    reject(source?.name ?? file.statements[0]?.getFirstToken() ?? file.endOfFileToken)
    return
  }
  let rendered = false
  function root(expression) {
    const node = unpack(expression)
    if (!node || node.kind === ts.SyntaxKind.NullKeyword || node.kind === ts.SyntaxKind.FalseKeyword) return
    if (ts.isConditionalExpression(node)) {
      root(node.whenTrue)
      root(node.whenFalse)
      return
    }
    rendered = true
    if (shell) {
      if (!shellRoot(node, checker, path)) reject(node.getFirstToken() ?? node)
      return
    }
    if (ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = (ts.isJsxElement(node) ? node.openingElement : node).tagName
      const origin = declaration(checker, tag)
      if (origin) {
        const owner = path(origin.getSourceFile())
        // Verify the shell implementation before accepting the protected branch. No regular route can use it as a page.
        if (path(file) === 'src/router.tsx' && name === 'ProtectedLayout' && ts.isJsxSelfClosingElement(node)
          && !node.attributes.properties.length && owner === 'src/Shell.tsx' && origin.name?.text === 'ConsoleShell') {
          checkView({ file: origin.getSourceFile(), implementation: origin, shell: true }, checker, path, report)
          return
        }
        if (templates.get(owner)?.includes(origin.name?.text)) return
        // Only the nested workbenches supply the frame and tab navigation for RoutePanel.
        if (owner === 'src/ui/Tabs.tsx' && origin.name?.text === 'RoutePanel' &&
          ['@monitor-workbench', '@memory-workbench'].includes(parentRoute)) return
        if (parentRoute === '@memory-workbench' && owner === 'src/routes/memory/memory-page.tsx'
          && origin.name?.text === 'MemoryPanel' && file !== origin.getSourceFile()) {
          checkView({ file: origin.getSourceFile(), implementation: origin, parentRoute }, checker, path, report)
          return
        }
        const renderer = `${owner}#${origin.name?.text}`
        const delegated = renderers.get(`${path(file)}#${source.name?.text}`)
        if (ts.isJsxSelfClosingElement(node) && (delegated?.includes(renderer) ||
          (path(file) === 'src/routes/config/index.tsx' && renderer === 'src/routes/config/settings.tsx#RuntimeSettings'))) {
          checkView({ file: origin.getSourceFile(), implementation: origin, parentRoute }, checker, path, report)
          return
        }
        if (owner.includes('/@tanstack/react-router/') && ['Outlet', 'Navigate'].includes(origin.name?.text)) return
      }
      reject(tag)
    } else reject(node.getFirstToken() ?? node)
  }
  function walk(node) {
    if (ts.isReturnStatement(node)) root(node.expression)
    else if (!ts.isFunctionLike(node)) ts.forEachChild(node, walk)
  }
  if (ts.isBlock(source.body)) walk(source.body)
  else root(source.body)
  if (!rendered) reject(source.name ?? source.getFirstToken())
}

export function inspectComposition({ program, sources, root, report, views = [] }) {
  const checker = program.getTypeChecker()
  const local = filename => relative(root, filename).replaceAll('\\', '/')
  const path = file => local(file.fileName)
  const dependencies = new Map()
  for (const file of sources) {
    const owner = path(file)
    const tags = owners.get(owner)
    const edges = []
    dependencies.set(owner, edges)
    const reject = (node, rule, replacement, library = 'src/ui') => report(file, node, rule, library, replacement)

    function checkImport(specifier) {
      if (!ts.isStringLiteralLike(specifier)) {
        reject(specifier.parent, 'no-runtime-ui-import', '仅加载宿主已登记的页面描述', 'src/plugins')
        return
      }
      const target = specifier.text
      if (/\.(?:css|scss|sass|less|styl|pcss)(?:$|[?#])/i.test(target)) {
        if (styleEntries.get(owner) !== target) reject(specifier, 'no-page-css', '样式由已登记的组件或模板提供')
        return
      }
      const source = checker.getSymbolAtLocation(specifier)?.declarations?.find(ts.isSourceFile)
      const filename = source?.fileName ?? ts.resolveModuleName(target, file.fileName, program.getCompilerOptions(), ts.sys).resolvedModule?.resolvedFileName
      const dependency = filename ? local(filename) : local(resolve(dirname(file.fileName), target))
      if (!dependency.includes('node_modules/')) edges.push({ dependency, specifier })
      if (dependency.startsWith('src/ui/motion/') && !motion.has(owner) && !tags
        && owner !== themePack) {
        reject(specifier, 'no-private-motion', '由组件使用共享动效预设', 'src/ui/motion')
      }
      if (dependency === 'src/ui/class-name.ts' && !tags) reject(specifier, 'no-private-ui', '使用公开组件属性')
      if (dependency === 'src/plugins/loader.ts') reject(specifier, 'no-plugin-loader', '由宿主渲染插件描述', 'src/plugins')
      if (/^react\/jsx(?:-dev)?-runtime$/.test(target)) reject(specifier, 'no-element-factory', '使用公开组件 JSX')
      // 仅允许文档组件使用同步渲染、GFM 和标题标识。语法树依赖只读类型。
      if (owner === markdown && ts.isImportDeclaration(specifier.parent)) {
        const clause = specifier.parent.importClause
        const bindings = clause?.namedBindings
        if ((target === 'github-slugger' || target === 'remark-gfm') && clause?.name && !bindings) return
        if (target === 'react-markdown' && clause?.name && (!bindings || (ts.isNamedImports(bindings)
          && bindings.elements.every(item => item.isTypeOnly && (item.propertyName ?? item.name).text === 'Components')))) return
        if ((target === 'mdast' || target === 'hast') && clause?.isTypeOnly && bindings && ts.isNamedImports(bindings)) return
      }
      if (dependency.includes('node_modules/') && !/^(?:react(?:-dom)?(?:\/.*)?|@tanstack\/react-(?:router|query))$/.test(target)) {
        reject(specifier, 'no-external-renderer', '使用宿主提供的组件与动效')
      }
    }

    function checkElement(node) {
      const tag = node.tagName
      const name = tag.getText(file)
      if (owner === markdown) {
        for (const prop of node.attributes.properties) {
          if (ts.isJsxSpreadAttribute(prop) || prop.name.getText(file) === 'dangerouslySetInnerHTML')
            reject(prop, 'no-presentation-prop', '文档只传入明确的属性，原始 HTML 保留为文字')
        }
      }
      if (ts.isJsxNamespacedName(tag) || (ts.isIdentifier(tag) && /^[a-z]|-/.test(name))) {
        for (const prop of node.attributes.properties) {
          if (ts.isJsxAttribute(prop) && prop.name.getText(file) === 'title') {
            reject(prop, 'no-native-tooltip', '使用共享组件提示，原生节点请使用 data-tooltip')
          }
        }
        if (!tags?.has(name)) reject(node, 'no-native-view', controlReplacement[name] ?? '使用共享布局、文本或领域组件')
      } else {
        const origin = declaration(checker, tag)
        const source = origin && path(origin.getSourceFile())
        if ((source === 'src/ui/PageFrame.tsx' && origin.name?.text === 'PageFrame' && !frames.has(owner))
          || (source === 'src/ui/AppShell.tsx' && origin.name?.text === 'AppShell' && !shells.has(owner))) {
          reject(tag, 'no-nested-frame', '页面模板由外壳提供唯一 PageFrame', 'src/ui/AppShell.tsx')
        }
        if (tags) return
        const type = checker.getTypeAtLocation(tag)
        if (type.flags & (ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.TypeParameter)
          || (type.isUnion() ? type.types : [type]).some(t => t.flags & ts.TypeFlags.StringLike)) {
          reject(tag, 'no-dynamic-element', '直接引用公开组件，避免字符串标签和未知渲染器')
        }
      }
      if (tags) return
      for (const prop of node.attributes.properties) {
        if (ts.isJsxSpreadAttribute(prop)) {
          if (!safeSpread(checker, prop.expression)) reject(prop, 'no-opaque-props', '显式传入已命名的行为和内容属性')
        } else {
          const value = prop.initializer
          if (presentation(prop.name.getText(file), value && ts.isJsxExpression(value) ? value.expression : value)) {
            reject(prop, 'no-presentation-prop', '选择组件变体、命名插槽或标准控件')
          }
        }
      }
    }

    function checkAccess(node, key) {
      if (factory.test(key) && !(key === 'createRoot' && owner === 'src/main.tsx')) {
        if (key === 'createPortal' && portalOwners.has(owner)) {
          const [portalOwner, content, target] = portalOwners.get(owner)
          const binding = ts.isImportSpecifier(node) ? node : ts.isCallExpression(node)
            && checker.getSymbolAtLocation(node.expression)?.declarations?.find(ts.isImportSpecifier)
          if (binding && binding.parent.parent.parent.moduleSpecifier.text === 'react-dom'
            && !binding.propertyName && (binding === node || (
              ts.findAncestor(node, ts.isFunctionLike)?.name?.text === portalOwner
              && node.arguments.length === 2 && node.arguments[0].getText() === content
              && node.arguments[1].getText() === target))) return
        }
        if (key === 'cloneElement' && ['src/ui/Field.tsx', 'src/ui/FormRow.tsx'].includes(owner)) return
        if (owner === 'src/ui/download.ts' && key === 'createElement' && ts.isPropertyAccessExpression(node)
          && node.expression.getText() === 'document' && ts.isCallExpression(node.parent)
          && node.parent.arguments.length === 1 && node.parent.arguments[0].text === 'a') return
        if (owner === themePack && key === 'createElement' && ts.isCallExpression(node.parent)
          && ['style', 'link'].includes(node.parent.arguments[0]?.text)) return
        reject(node, 'no-element-factory', '使用公开组件 JSX')
      }
      if (animation.test(key) && !motion.has(owner)) reject(node, 'no-raw-animation', '由组件使用共享动效预设', 'src/ui/motion')
      if (owner === markdown && /^(?:innerHTML|outerHTML|insertAdjacentHTML|setHTML(?:Unsafe)?)$/.test(key))
        reject(node, 'no-dom-presentation', '文档中的原始 HTML 保留为文字')
      if (tags || motion.has(owner)) return
      if (key === 'classList' && owner === 'src/lib/theme.ts') return
      if (key === 'textContent' && owner === themePack && node.getText() === 'reducedMotionGuard.textContent') return
      // The expression workbench also has a text field named "style".
      if (domMethods.test(key) || (key === 'style' && !(checker.getNonNullableType(checker.getTypeAtLocation(node)).flags & ts.TypeFlags.StringLike))) {
        let operation = node
        while ((ts.isPropertyAccessExpression(operation.parent) || ts.isElementAccessExpression(operation.parent)
          || ts.isCallExpression(operation.parent)) && operation.parent.expression === operation) operation = operation.parent
        if (ts.isBinaryExpression(operation.parent) && operation.parent.left === operation) operation = operation.parent
        reject(operation, 'no-dom-presentation', '由公开组件管理 DOM 与样式')
      }
    }

    function visit(node) {
      const specifier = importedModule(node)
      if (specifier) checkImport(specifier)
      if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) checkElement(node)
      if (ts.isPropertyAccessExpression(node)) checkAccess(node, node.name.text)
      if (ts.isElementAccessExpression(node)) checkAccess(node, stringKey(checker, node.argumentExpression))
      if (ts.isImportSpecifier(node) || ts.isExportSpecifier(node)
        || (ts.isBindingElement(node) && ts.isObjectBindingPattern(node.parent))) {
        checkAccess(node, keyOf(checker, node.propertyName ?? node.name))
      }
      if ((ts.isNewExpression(node) || ts.isCallExpression(node)) && ts.isIdentifier(node.expression)) {
        const symbol = resolveSymbol(checker, checker.getSymbolAtLocation(node.expression))
        const name = symbol?.name ?? node.expression.text
        if (animation.test(name) || factory.test(name)) checkAccess(node, name)
      }
      if (!tags && !motion.has(owner) && ts.isStringLiteralLike(node) && privateUi.test(node.text)) {
        reject(node, 'no-private-selector', '通过公开属性或 ref 访问组件')
      }
      ts.forEachChild(node, visit)
    }
    visit(file)
  }

  // Follow barrels and neutral helpers so that an indirect edge cannot reverse ownership.
  function reachesBusiness(target, visited) {
    if (visited.has(target)) return false
    visited.add(target)
    return business.test(target) || dependencies.get(target)?.some(edge => reachesBusiness(edge.dependency, visited))
  }
  for (const [owner, edges] of dependencies) {
    if (!owner.startsWith('src/ui/')) continue
    for (const { dependency, specifier } of edges) {
      if (reachesBusiness(dependency, new Set())) {
        report(specifier.getSourceFile(), specifier, 'ui-no-business-dependency', 'src/ui', '通过公开属性接收业务内容')
      }
    }
  }
  for (const view of views) checkView(view, checker, path, report)
}
