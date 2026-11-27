/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Port 5174 per docs/05-api/README.md (web-console); internal network only in production.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5174, strictPort: true },
  test: { environment: 'jsdom', setupFiles: ['./src/test-setup.ts'] },
})
