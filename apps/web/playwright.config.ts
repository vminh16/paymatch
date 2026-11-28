import { defineConfig } from '@playwright/test'

// E2E against the running app; uses the machine's Chrome so no browser download is needed.
export default defineConfig({
  testDir: './e2e',
  outputDir: './e2e/.results',
  use: { baseURL: 'http://localhost:5173', channel: 'chrome', viewport: { width: 1440, height: 900 }, trace: 'retain-on-failure' },
  webServer: { command: 'npm run dev -- --port 5173 --strictPort', url: 'http://localhost:5173', reuseExistingServer: true },
})
