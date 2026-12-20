// The recorded Path A demonstration (docs/DEMO_CHECKLIST.md): the UI at http://localhost:5173
// against the SAM CLI's local API (sam local start-api, port 3000) backed by DynamoDB Local.
// Nothing here starts the API or the database: scripts/demo_run.sh checks they are up, resets
// the demo event, runs this and then checks the records in DynamoDB Local. It is not part of
// CI or scripts/test_all.sh, which use playwright.config.ts and the in-memory dev server.
//
//   npx playwright test -c playwright.demo.config.ts
//
// The page must be opened at http://localhost:5173: sam local answers the browser's CORS
// preflight itself, from the template's CorsConfiguration, which allows only that origin.
import { defineConfig, devices } from '@playwright/test';

export const DEMO_API_URL = process.env.SHAADI_API_URL ?? 'http://127.0.0.1:3000';
export const DEMO_UI_URL = 'http://localhost:5173';

export default defineConfig({
  testDir: './e2e-demo',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  // A cold sam local starts a container per function, and a solve runs inside its request.
  timeout: 300_000,
  expect: { timeout: 120_000 },
  reporter: [['list']],
  use: {
    baseURL: DEMO_UI_URL,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }],
  webServer: {
    command: 'npx vite --host localhost --port 5173 --strictPort',
    url: DEMO_UI_URL,
    env: { VITE_API_URL: DEMO_API_URL },
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
