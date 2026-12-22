import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The dev server passes API calls to uvicorn, so no CORS setup is needed.
const apiTarget = process.env.RECEIPT_API_TARGET || 'http://127.0.0.1:8000'
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': apiTarget,
      '/analyze': apiTarget,
      '/health': apiTarget,
    },
  },
})
