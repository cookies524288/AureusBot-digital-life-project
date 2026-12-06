import { readdirSync, readFileSync } from 'node:fs'
import { relative, resolve } from 'node:path'
import { parseArgs } from 'node:util'
import { fileURLToPath } from 'node:url'

const rules = {
  'no-hardcoded-color': '使用 tokens.css 的语义色或 surfaces.css 的 --mat-* 材质槽位。',
  'no-route-widget-skin': '使用 src/ui/ 的通用控件及材质槽位，路由只调整外层布局。',
  'no-route-keyframes': '在 src/ui/motion/ 定义动效，由路由使用该动效类。',
  'no-hardcoded-spacing': '使用 tokens.css 的 --layout-* 或 --space-* 间距变量。',
  'no-hardcoded-font-size': '使用 tokens.css 的 --text-* 字号变量。',
  'no-hardcoded-radius': '使用 tokens.css 的 --radius-* 或 surfaces.css 的 --mat-* 圆角变量。',
  'no-hardcoded-z-index': '使用 tokens.css 的 --layer-* 层级变量。',
  'ui-no-reverse-import': '通用部件通过 props 接收业务内容，避免引用路由、插件或外壳。',
}

const privateControl = /\.ui-(?:select-wrap::(?:before|after)|switch-track|dialog-(?:head|body|actions)|page-header-(?:main|subtitle|actions)|field-(?:label|description|error)|search-icon|empty-(?:icon|title|desc|action)|pager-info|disclosure-summary|tab-(?:list|panel))(?![\w-])/i
const buttonSelector = /(?:^|[\s>+~,(])button(?![\w-])|\[\s*role\s*=\s*["']?button\b|\.(?:btn|ui-btn(?:-(?:primary|danger|ghost|sm|icon))?)(?![\w-])/i
const colorItem = /#(?:[\da-f]{8}|[\da-f]{6}|[\da-f]{4}|[\da-f]{3})(?![\w-])|\b(?:rgba?|hsla?)\(/gi
const quoted = /"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'/g
const normalize = path => path.replaceAll('\\', '/')
const blank = text => text.replace(/[^\r\n]/g, ' ')
const spacingProperty = /^(?:(?:padding|margin)(?:-[a-z-]+)?|(?:row-|column-)?gap)$/
const dimensions = /(?<![\w.-])([+-]?(?:\d*\.\d+|\d+)(?:e[+-]?\d+)?)(px|rem|em|pt)\b(?!-)/gi
const customVariable = /\bvar\(\s*--[\w-]+\s*[,)]/i
const textVariable = /\bvar\(\s*--text-[\w-]+\s*[,)]/
const radiusProperty = /^border(?:-[a-z-]+)?-radius$/
const radiusDimensions = /(?<![\w.-])([+-]?(?:\d*\.\d+|\d+)(?:e[+-]?\d+)?)(%|[a-z]+)(?![\w-])/gi
const layerValue = /^(?:auto|0|-1|inherit|initial|unset|revert(?:-layer)?|var\(\s*--layer-[\w-]+\s*(?:,\s*(?:auto|0|-1)\s*)?\))\s*(?:!\s*important)?\s*$/i

function readExceptions(configPath) {
  const config = JSON.parse(readFileSync(configPath, 'utf8'))
  if (!config || Array.isArray(config) || typeof config !== 'object'
    || Object.keys(config).some(key => key !== 'exceptions')
    || ('exceptions' in config && !Array.isArray(config.exceptions))) {
    throw new Error('配置应为对象，exceptions 应为数组。')
  }
  return new Set((config.exceptions ?? []).map((entry, index) => {
    const file = typeof entry?.file === 'string' ? normalize(entry.file) : ''
    if (!/^src\/(?:[^/]+\/)*[^/]+\.(?:css|tsx?)$/.test(file)
      || file !== file.trim() || /[*?\[\]{}:\0]|(?:^|\/)\.{1,2}(?:\/|$)/.test(file)
      || !Object.hasOwn(rules, entry.rule)
      || typeof entry.reason !== 'string' || !entry.reason.trim()) {
      throw new Error(`exceptions[${index}] 需要精确文件路径、已知规则名和具体原因。`)
    }
    return `${file}\0${entry.rule}`
  }))
}

function* filesIn(directory, extension) {
  for (const entry of readdirSync(directory, { withFileTypes: true }).sort((left, right) => left.name.localeCompare(right.name))) {
    const file = resolve(directory, entry.name)
    if (entry.isDirectory()) yield* filesIn(file, extension)
    if (entry.isFile() && extension.test(entry.name)) yield file
  }
}

function hasLiteralChannels(value) {
  // 只辨认原始色彩通道，斜杠之后的不透明度可由页面按需要指定。
  let nesting = 0
  let channels = ''
  for (const token of value.matchAll(/[()/]|[^()/]+/g)) {
    if (token[0] === '(') nesting += 1
    else if (token[0] === ')') nesting -= 1
    else if (!nesting) {
      if (token[0] === '/') break
      channels += token[0]
    }
    if (nesting < 0) break
  }
  return /(?:^|[\s,])[+-]?(?:\d|\.\d)/.test(channels)
}

function spacingLiterals(value) {
  // 只豁免含变量的 calc() 内部，仍检查同一属性中的其他分量。
  const functions = []
  for (const token of value.matchAll(/([\w-]+)?\(|\)/g)) {
    if (token[0] !== ')') functions.push(token)
    else {
      const start = functions.pop()
      if (start?.[1]?.toLowerCase() !== 'calc') continue
      const end = token.index + 1
      const expression = value.slice(start.index, end)
      if (customVariable.test(expression)) {
        value = value.slice(0, start.index) + blank(expression) + value.slice(end)
      }
    }
  }
  return [...value.matchAll(dimensions)].filter(([, number, unit]) => {
    const magnitude = Math.abs(Number(number))
    const normalizedUnit = unit.toLowerCase()
    return magnitude !== 0 && normalizedUnit !== 'pt'
      && !(normalizedUnit === 'px' && (magnitude === 1 || magnitude === 2))
  })
}

function checkCss(text, report, checkRouteSkin) {
  // 注释及字符串不改变偏移量，诊断仍指向原始文件的行号。
  const css = text.replace(/"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|\/\*[\s\S]*?\*\//g,
    token => token.startsWith('/*') ? blank(token) : token)
  const selectors = []
  let start = 0
  let parentheses = 0

  function declaration(end) {
    const entry = /^\s*([\w-]+)\s*:\s*/.exec(css.slice(start, end))
    if (!entry || !selectors.length) return
    const valueStart = start + entry[0].length
    const value = css.slice(valueStart, end)
    const unquoted = value.replace(quoted, blank).replace(/\burl\([^)]*\)/gi, blank)
    const property = entry[1].toLowerCase()
    if (spacingProperty.test(property)) {
      for (const literal of spacingLiterals(unquoted)) report('no-hardcoded-spacing', valueStart + literal.index)
    }
    if (property === 'font-size' && !textVariable.test(unquoted)) {
      for (const literal of unquoted.matchAll(dimensions)) report('no-hardcoded-font-size', valueStart + literal.index)
    }
    if (radiusProperty.test(property)) {
      // var() 的备用值同样是实际几何，不能用它绕开圆角标尺。
      for (const literal of unquoted.matchAll(radiusDimensions)) {
        const [, amount, unit] = literal
        if (Number(amount) === 0 || (unit === '%' && Number(amount) === 50)
          || (unit.toLowerCase() === 'px' && Number(amount) === 999)) continue
        report('no-hardcoded-radius', valueStart + literal.index)
      }
    }
    if (property === 'z-index' && !layerValue.test(unquoted)) report('no-hardcoded-z-index', valueStart)
    if (!checkRouteSkin) return
    for (const color of unquoted.matchAll(colorItem)) {
      if (color[0].startsWith('#') || hasLiteralChannels(unquoted.slice(color.index + color[0].length))) {
        report('no-hardcoded-color', valueStart + color.index)
      }
    }
    if (/\burl\(\s*["']?data:image\/svg\+xml/i.test(value)) report('no-route-widget-skin', valueStart)
    const selector = selectors.join(' ')
    if ((/^animation(?:-name)?$/i.test(entry[1]) && /\bdialog\s*\[\s*open\b/i.test(selector))
      || (property === 'box-shadow' && buttonSelector.test(selector)
        && !/^\s*(?:none|initial|unset|inherit)\s*(?:!important)?\s*$/i.test(value))) {
      report('no-route-widget-skin', start + entry[0].search(/\S/))
    }
  }

  const boundaries = /"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|[(){};]/g
  for (const match of css.matchAll(boundaries)) {
    const token = match[0]
    if (token === '(') parentheses += 1
    if (token === ')') parentheses -= 1
    if (parentheses || token.length !== 1) continue
    if (token === '{') {
      const prelude = css.slice(start, match.index)
      const selector = prelude.trim()
      const location = start + prelude.search(/\S/)
      if (checkRouteSkin && /^@(?:-\w+-)?keyframes\b/i.test(selector)) report('no-route-keyframes', location)
      if (checkRouteSkin && (/\bdialog\b[^,]*::backdrop\b/i.test(selector) || privateControl.test(selector))) {
        report('no-route-widget-skin', location)
      }
      selectors.push(selector)
    } else if (token === ';' || token === '}') {
      declaration(match.index)
      if (token === '}') selectors.pop()
    } else continue
    start = match.index + 1
  }
}

function checkImports(text, file, root, report) {
  // 单个字符串和注释作为整体消费，正文中的 import 示例不会成为语句。
  const tokens = [...text.matchAll(/\/\/[^\r\n]*|\/\*[\s\S]*?\*\/|"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|`(?:\\[\s\S]|[^`\\])*`|[\w$]+|[^\s]/g)]
    .filter(token => !token[0].startsWith('//') && !token[0].startsWith('/*'))
  const value = index => tokens[index]?.[0]
  const isString = token => token && (/^["']/.test(token) || (token.startsWith('`') && !token.includes('${')))

  for (let index = 0; index < tokens.length; index += 1) {
    const keyword = value(index)
    if ((keyword !== 'import' && keyword !== 'export') || value(index - 1) === '.') continue
    let target = index + 1
    if (keyword === 'import' && value(target) === '(') target += 1
    else if (!isString(value(target))) {
      if (value(target) === 'type') target += 1
      if (keyword === 'export' && value(target) !== '*' && value(target) !== '{') continue
      if (value(target) === '.' || value(target) === ':') continue
      let braces = 0
      for (; target < tokens.length; target += 1) {
        const token = value(target)
        if (token === '{') braces += 1
        if (token === '}') braces -= 1
        if (braces < 0 || (!braces && [';', 'import', 'export', '='].includes(token))) break
        if (!braces && token === 'from') {
          target += 1
          break
        }
      }
    }
    const specifier = value(target)
    if (!isString(specifier)) continue
    const imported = normalize(specifier.slice(1, -1).split(/[?#]/, 1)[0]).replace(/\/{2,}/g, '/')
    if (!/^\.{1,2}\//.test(imported)) continue
    const destination = normalize(relative(root, resolve(file, '..', imported)))
    if (/^src\/(?:routes(?:\/|$)|plugins(?:\/|$)|Shell(?:\.tsx?)?$)/.test(destination)) {
      report('ui-no-reverse-import', tokens[target].index)
    }
  }
}

function run() {
  const { values } = parseArgs({ options: { root: { type: 'string' }, config: { type: 'string' } } })
  const root = resolve(values.root ?? fileURLToPath(new URL('../', import.meta.url)))
  const config = resolve(values.config ?? fileURLToPath(new URL('./check-ui-guardrails.config.json', import.meta.url)))
  const exceptions = readExceptions(config)
  let violations = 0

  function checkFile(file, check) {
    const name = normalize(relative(root, file))
    const text = readFileSync(file, 'utf8')
    const reported = new Set()
    check(text, (rule, offset) => {
      const line = text.slice(0, offset).split('\n').length
      const key = `${rule}:${line}`
      if (exceptions.has(`${name}\0${rule}`) || reported.has(key)) return
      reported.add(key)
      console.error(`[${rule}] ${name}:${line} — ${rules[rule]}`)
      violations += 1
    })
  }

  for (const directory of ['routes', 'plugins', 'notices']) {
    for (const file of filesIn(resolve(root, 'src', directory), /\.css$/)) {
      checkFile(file, (text, report) => checkCss(text, report, directory === 'routes'))
    }
  }
  checkFile(resolve(root, 'src/shell.css'), (text, report) => checkCss(text, report, false))
  for (const file of filesIn(resolve(root, 'src/ui'), /\.tsx?$/)) {
    checkFile(file, (text, report) => checkImports(text, file, root, report))
  }
  if (violations) process.exitCode = 1
  else console.log('前端架构检查通过。')
}

try {
  run()
} catch (error) {
  console.error(`[configuration] ${error.message}`)
  process.exitCode = 1
}
