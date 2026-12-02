/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const consoleApiTarget = process.env.CONSOLE_API_URL ?? 'http://localhost:8002'
const simWorldTarget = process.env.SIM_WORLD_URL ?? 'http://localhost:8200'

// Port 5174 per docs/05-api/README.md (web-console); internal network only in production.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5174,
    strictPort: true,
    // The labels test reads the core tool registry; only vitest may reach outside the app.
    fs: process.env.VITEST ? { allow: ['../..'] } : undefined,
    proxy: {
      '/console/': { target: consoleApiTarget, changeOrigin: true },
      '/sim/': { target: simWorldTarget, changeOrigin: true },
    },
  },
  test: { environment: 'jsdom', setupFiles: ['./src/test-setup.ts'] },
})
