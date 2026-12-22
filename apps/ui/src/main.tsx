import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './lib/theme'
import { startOffline } from './lib/offline'
import { handToReader } from './lib/router'
import App from './App.tsx'

if (!handToReader()) {
  startOffline()

  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}
