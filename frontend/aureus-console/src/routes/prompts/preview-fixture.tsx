import { QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { createRoot } from 'react-dom/client'

import { queryClient } from '../../lib/query'
import { PromptPreview } from './prompt-preview'
import '../../styles.css'
import '../console-pages.css'

function Fixture() {
  const [organ, choose] = useState('')
  return <main className="console-main">
    <button type="button" onClick={() => choose('replyer')}>预览回复器</button>
    <button type="button" onClick={() => choose('vlm')}>预览视觉器官</button>
    {organ && <PromptPreview key={organ} organ={organ} close={() => choose('')} />}
  </main>
}

createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queryClient}><Fixture /></QueryClientProvider>)
