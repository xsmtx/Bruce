import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    // Production builds land directly where main.py's StaticFiles mount
    // already serves from (src/bruce/web/static/) -- no backend changes
    // needed to go live. This overwrites whatever is currently there.
    outDir: '../static',
    emptyOutDir: true,
  },
  server: {
    proxy: {
      // The real FastAPI backend owns everything under /api, including
      // the WebSocket routes (/api/ws/voice-events, /api/ws/action-events,
      // /api/ws/agent-events) -- proxying keeps the dev server same-origin
      // from the browser's perspective, so no CORS config changes are
      // needed for either HTTP or WebSocket traffic.
      '/api': {
        target: 'http://127.0.0.1:8420',
        ws: true,
      },
    },
  },
})
