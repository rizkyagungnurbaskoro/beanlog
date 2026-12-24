import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The SPA calls same-origin /api; in development Vite forwards it to FastAPI on
// loopback, so the backend needs no CORS configuration.
const backend = process.env.BEANLOG_API_ORIGIN ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: { '/api': { target: backend, changeOrigin: false } },
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
    proxy: { '/api': { target: backend, changeOrigin: false } },
  },
  test: {
    include: ['src/**/*.test.{ts,tsx}'],
    environment: 'node',
  },
})
