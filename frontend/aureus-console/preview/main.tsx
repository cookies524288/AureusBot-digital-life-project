import { createRoot } from 'react-dom/client'
import '../src/styles.css'
import { PluginExamples } from '../src/plugins/gallery/PluginExamples'
import { TooltipHost } from '../src/ui/FieldHelp'
import { DesignGallery } from '../src/ui/gallery/DesignGallery'
import './tune.css'

createRoot(document.getElementById('root')!).render(<>
  <TooltipHost />
  <DesignGallery pluginPreview={<PluginExamples />} />
</>)
