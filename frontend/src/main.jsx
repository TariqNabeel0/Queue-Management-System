import React from 'react'
import { createRoot } from 'react-dom/client'

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

createRoot(document.getElementById('root')).render(
  <main>
    <h1>Voice Agent Call Queue</h1>
    <a href={new URL('/docs', apiBaseUrl).href}>Backend API reference</a>
  </main>,
)

