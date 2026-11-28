/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Backend targets for `npm run dev`; defaults match infra/docker-compose.yml ports.
const MERCHANT_API = process.env.MERCHANT_API_URL ?? 'http://localhost:8001'
const SIM_WORLD = process.env.SIM_WORLD_URL ?? 'http://localhost:8200'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { '/m/': MERCHANT_API, '/sim/': SIM_WORLD } },
  test: { environment: 'jsdom', setupFiles: ['./src/test-setup.ts'], include: ['src/**/*.test.{ts,tsx}'] },
})
