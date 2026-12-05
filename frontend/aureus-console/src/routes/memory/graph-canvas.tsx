import { useLayoutEffect, useRef, useState } from 'react'

import { graphLabel, type GraphItem } from './graph-data'

interface Renderer { element: HTMLElement; draw(items: GraphItem[]): void; connectTheme(): void; clear(): void }
type Attributes = Record<string, string | (() => void)>
type Factory = (options: {
  el(tag: string, attributes: Attributes, ...children: HTMLElement[]): HTMLElement
  open(source: string): void
  label(item: GraphItem): string
}) => Renderer

let renderer: Promise<Factory> | undefined

function loadRenderer() {
  renderer ??= new Promise<Factory>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = '/assets/memory-graph.js'
    function finish(factory?: Factory) {
      script.onload = script.onerror = null
      script.remove()
      if (factory) resolve(factory)
      else { renderer = undefined; reject(new Error('无法加载关系图画布。')) }
    }
    script.onload = () => finish((window as Window & { createMemoryGraphCanvas?: Factory }).createMemoryGraphCanvas)
    script.onerror = () => finish()
    document.head.append(script)
  })
  return renderer
}

function createElement(tag: string, attributes: Attributes, ...children: HTMLElement[]) {
  const node = document.createElement(tag)
  for (const [name, value] of Object.entries(attributes)) {
    if (name === 'text' && typeof value === 'string') node.textContent = value
    else if (name === 'onclick' && typeof value === 'function') node.onclick = value
    else if (typeof value === 'string') node.setAttribute(name, value)
  }
  node.append(...children)
  return node
}

export function GraphCanvas({ items, open }: { items: GraphItem[]; open(source: string): void }) {
  const mount = useRef<HTMLDivElement>(null)
  const openItem = useRef(open)
  const [factory, setFactory] = useState<Factory>()
  const [error, setError] = useState('')

  useLayoutEffect(() => { openItem.current = open }, [open])
  useLayoutEffect(() => {
    let mounted = true
    void loadRenderer().then(value => { if (mounted) setFactory(() => value) }, (failure: Error) => {
      if (mounted) setError(failure.message)
    })
    return () => { mounted = false }
  }, [])
  useLayoutEffect(() => {
    if (!mount.current || !factory) return
    const canvas = factory({ el: createElement, label: graphLabel, open: source => openItem.current(source) })
    canvas.draw(items)
    mount.current.append(canvas.element)
    canvas.connectTheme()
    return () => { canvas.clear(); canvas.element.remove() }
  }, [factory, items])

  return <div className="console-graph-plot" ref={mount}>{error && <p role="alert">{error}</p>}</div>
}
