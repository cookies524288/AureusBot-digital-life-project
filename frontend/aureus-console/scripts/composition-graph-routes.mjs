import { resolve } from 'node:path'
import ts from 'typescript'

// Match the review groups in 3.287. A pathless layout has an @id and /auth/ is the
// index inside /auth. Redirects are destinations, never pretend component entries.
const groups = {
  A: ['@root', '/', '/auth', '/auth/', '@console'],
  B: ['/config', '/persona', '/keys', '/prompts', '/models', '/organs'],
  C: ['/overview', '/timeline', '/chat', '@monitor-workbench', '/monitor', '/monitor/logs', '/inbox'],
  D: ['/people', '/learning', '@memory-workbench', '/memory', '/memory/text', '/memory/profiles',
    '/memory/images', '/memory/graph', '/data-management', '/memory/flow', '/memory/operations', '/memory/inspection'],
  E: ['/plugins', '/extensions/$'],
}
const redirects = new Map([['/', '/overview'], ['/memory/operations', '/memory/text'], ['/memory/inspection', '/memory/text']])
const publicPath = path => path.startsWith('/') && !['/', '/auth', '/auth/', '/extensions/$'].includes(path)

function fail(message, node) {
  const file = node?.getSourceFile()
  const line = file ? file.getLineAndCharacterOfPosition(node.getStart()).line + 1 : 1
  throw new Error(`${file?.fileName ?? 'src/router.tsx'}:${line} [route-inventory] ${message}，请核对路由树、书签与组件清单。`)
}

function prop(node, key) {
  if (!node || !ts.isObjectLiteralExpression(node) || node.properties.some(ts.isSpreadAssignment)) {
    fail('路由配置必须显式列出属性', node)
  }
  return node.properties.find(item => item.name?.text === key)?.initializer
}

function declarations(source) {
  return source.statements.filter(ts.isVariableStatement).flatMap(item => [...item.declarationList.declarations])
}

export function consoleRoutes(program, root) {
  const router = program.getSourceFile(resolve(root, 'src/router.tsx'))
  const bookmarks = program.getSourceFile(resolve(root, 'src/lib/bookmarks.ts'))
  if (!router || !bookmarks) fail('控制台入口未引用路由或书签')
  const checker = program.getTypeChecker()
  const views = []
  const remaining = new Set(Object.values(groups).flat())
  const destinations = new Set([...remaining].filter(publicPath))
  const calls = new Map()
  let options
  function collect(node) {
    if (ts.isCallExpression(node)) {
      const name = node.expression.getText()
      if (name === 'createRouter') {
        if (options) fail('存在多个路由树', node)
        options = node.arguments[0]
      }
      if (name === 'createRoute' || name === 'createRootRoute') {
        if (!ts.isVariableDeclaration(node.parent)) fail('缺少路由声明', node)
        calls.set(node.parent.name.getText(), node.arguments[0])
      }
    }
    ts.forEachChild(node, collect)
  }
  collect(router)

  function literal(node) {
    if (node && ts.isStringLiteralLike(node)) return node.text
    const type = node && checker.getTypeAtLocation(node)
    if (!type?.isStringLiteral()) fail('路径必须是可解析的字面量', node)
    return type.value
  }
  function addView(route, component, parentRoute) {
    if (!component) fail(`缺少 ${route} 的组件`)
    let symbol
    if (ts.isIdentifier(component)) symbol = checker.getSymbolAtLocation(component)
    else {
      if (!ts.isCallExpression(component) || component.expression.getText() !== 'lazyRouteComponent') {
        fail(`${route} 未显式引用组件`, component)
      }
      const [loader, exported] = component.arguments
      const request = loader?.body
      if (!request || !ts.isCallExpression(request) || request.expression.kind !== ts.SyntaxKind.ImportKeyword) {
        fail(`${route} 无法确定懒加载入口`, loader)
      }
      const module = checker.getSymbolAtLocation(request.arguments[0])
      const name = exported ? literal(exported) : 'default'
      symbol = module && checker.getExportsOfModule(module).find(item => item.name === name)
    }
    if (!symbol) fail(`${route} 无法解析组件`, component)
    const target = symbol.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol
    const file = target.valueDeclaration?.getSourceFile()
    if (!file || file.isDeclarationFile) fail(`${route} 没有可检查的组件源码`, component)
    views.push({ route, parentRoute, file, name: target.name })
  }
  function visit(node, parent, prefix, parentRoute) {
    const nested = node && ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)
      && node.expression.name.text === 'addChildren'
    const name = nested ? node.expression.expression.getText() : node?.getText()
    const config = calls.get(name)
    if (!config || !calls.delete(name)) fail(`未知或重复的路由声明 ${name}`, node)
    if (prop(config, 'getParentRoute')?.body?.getText() !== parent) fail(`${name} 的父路由不匹配`, config)
    const path = prop(config, 'path')
    const route = !parent ? '@root' : path ? prefix + literal(path) : '@' + literal(prop(config, 'id'))
    if (!remaining.delete(route)) fail(`未登记或重复的路由 ${route}`, config)
    const component = prop(config, 'component')
    if (redirects.has(route)) {
      const body = component?.body
      if (!body || !ts.isJsxSelfClosingElement(body) || body.tagName.getText() !== 'Navigate') {
        fail(`${route} 只应跳转`, config)
      }
      const to = body.attributes.properties.find(item => item.name?.text === 'to')?.initializer
      if (literal(to?.expression ?? to) !== redirects.get(route)) fail(`${route} 跳转目标不符`, config)
    } else addView(route, component, parentRoute)
    if (!parent) addView('@not-found', prop(config, 'notFoundComponent'))
    if (nested) {
      const children = node.arguments[0]
      if (!children || !ts.isArrayLiteralExpression(children)) fail('子路由必须显式列出', node)
      for (const child of children.elements) visit(child, name, path ? route : prefix, route)
    }
  }
  visit(prop(options, 'routeTree'), undefined, '')
  if (remaining.size || calls.size) fail(`路由未挂载 ${[...remaining, ...calls.keys()].join(', ')}`)
  addView('@pending', prop(options, 'defaultPendingComponent'))
  addView('@error', prop(options, 'defaultErrorComponent'))

  const table = declarations(bookmarks).find(item => item.name.getText() === 'consoleDestinations')?.initializer
  const array = table && ts.isAsExpression(table) ? table.expression : table
  if (!array || !ts.isArrayLiteralExpression(array)) fail('缺少书签清单', table)
  for (const entry of array.elements) {
    const path = literal(entry)
    if (!destinations.delete(path)) fail(`未登记或重复的书签 ${path}`, entry)
  }
  if (destinations.size) fail(`缺少书签 ${[...destinations].join(', ')}`, array)
  return views
}
