// End-to-end tests: Playwright starts the local API (scripts/dev_server.py, in memory, no
// AWS) and the Vite dev server pointed at it, then drives the UI in Chromium.
//
//   npx playwright install chromium   # once
//   npm run test:e2e
//
// The ports differ from the usual 8787 and 5173, so a dev server that is already running
// is left alone. Each test seeds its own event, so the tests do not depend on each other.
import { defineConfig, devices } from '@playwright/test';

export const API_PORT = 8799;
export const UI_PORT = 5174;
export const API_URL = `http://127.0.0.1:${API_PORT}`;

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 20_000 },
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${UI_PORT}`,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 1000 } } }],
  webServer: [
    {
      // The tests start many solves in a row: higher limits than the AWS-like defaults, still on.
      command: `../backend/.venv/bin/python ../scripts/dev_server.py --host 127.0.0.1 --port ${API_PORT} --write-limit 20/40`,
      url: `${API_URL}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      gracefulShutdown: { signal: 'SIGTERM', timeout: 10_000 },
    },
    {
      command: `npx vite --host 127.0.0.1 --port ${UI_PORT} --strictPort`,
      url: `http://127.0.0.1:${UI_PORT}`,
      env: { VITE_API_URL: API_URL },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
