import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App.jsx'
import './index.css'
import { Capacitor } from '@capacitor/core'
import { API_BASE_URL } from './config'

// Wake the (free-tier) API while the page and login screen load, so the first real request isn't a cold start.
fetch(`${API_BASE_URL}/api/health`, { cache: 'no-store' }).catch(() => {})

// Android back button / gesture in the app: go back one screen; on a home screen, put the app in the
// background (like other apps) instead of closing it and losing what was on screen.
if (Capacitor.isNativePlatform()) {
  import('@capacitor/app').then(({ App: NativeApp }) => {
    const HOMES = new Set(['/', '/collector', '/my-loan', '/login'])
    NativeApp.addListener('backButton', ({ canGoBack }) => {
      const path = window.location.pathname.replace(/\/+$/, '') || '/'
      if (canGoBack && !HOMES.has(path)) window.history.back()
      else NativeApp.minimizeApp()
    })
  }).catch(() => {})
}

// A deploy replaced the app's files while this page was open: load the new version once instead of failing
window.addEventListener('vite:preloadError', (event) => {
  try {
    if (sessionStorage.getItem('dv_reloaded_for_update')) return
    sessionStorage.setItem('dv_reloaded_for_update', '1')
  } catch { /* storage blocked: still reload once */ }
  event.preventDefault()
  window.location.reload()
})

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>,
)
