import { defineConfig, devices } from "@playwright/test";

/**
 * Browser tests of the main journeys. They start two servers:
 * - tests/e2e/server.py: a stand-in Supabase Auth (test signing key) plus the real API on a
 *   throwaway SQLite database with a scripted fake model. Never touches Supabase or Groq.
 * - a production build of this web app pointed at it.
 *
 * Run: npm run test:e2e
 */
export const E2E_API = "http://localhost:8765";
const WEB_PORT = 3100;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1, // one shared backend; each person may run one agent at a time
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: ".venv/bin/python -m tests.e2e.server",
      cwd: "..",
      url: `${E2E_API}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `npx next build && npx next start -p ${WEB_PORT}`,
      url: `http://localhost:${WEB_PORT}/login`,
      reuseExistingServer: false,
      timeout: 240_000,
      env: {
        NEXT_DIST_DIR: ".next-e2e",
        NEXT_PUBLIC_SUPABASE_URL: E2E_API,
        NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "e2e-publishable-key",
        API_URL: E2E_API,
        NEXT_PUBLIC_API_URL: E2E_API,
        NEXT_PUBLIC_CLASSIC_APP_URL: "",
      },
    },
  ],
});
