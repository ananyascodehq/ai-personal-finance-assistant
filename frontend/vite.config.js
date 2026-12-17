import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The dev server passes API calls to uvicorn, so no CORS setup is needed.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
