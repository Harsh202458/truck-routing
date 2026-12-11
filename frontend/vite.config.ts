import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The Django API runs on :8000 in development; proxying avoids CORS entirely.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  build: {
    // maplibre-gl alone is ~1.1 MB minified (~310 kB gzip). It is split into its own chunk
    // and lazy-loaded, so the form renders before it arrives; the warning adds nothing.
    chunkSizeWarningLimit: 1200,
  },
})
