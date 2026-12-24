import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
const t = process.env.BACKEND_URL || 'http://localhost:8000'
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': t, '/ws': { target: t.replace('http', 'ws'), ws: true } } },
  test: { globals: true, environment: 'jsdom', setupFiles: './src/test/setup.ts', css: true, restoreMocks: true },
})
