export function activate() {}

export function component({ context }) {
  const { createElement } = context.runtime.react
  return createElement('p', null, '示例观察记录：今天整理了 3 条样例笔记。')
}
