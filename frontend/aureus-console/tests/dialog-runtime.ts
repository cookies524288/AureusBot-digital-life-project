// Let the source console's Vite server resolve the same modules as the components under test.
import { createElement as h } from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'

export { h, createRoot, flushSync }
