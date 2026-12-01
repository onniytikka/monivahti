import { defineConfig, devices } from '@playwright/test'

// End-to-end: the built dashboard in a real browser, against the real Python API and database,
// with only the internet faked (e2e/server.py). Build first: npm run build.
const PORT = 8765
const python = process.env.PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3')

export default defineConfig({
  testDir: 'e2e',
  fullyParallel: false, // one shared server and database; tests use their own watch names
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: `${python} e2e/server.py ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/watches`,
    reuseExistingServer: false, // a fresh database every run
    timeout: 30_000,
  },
})
