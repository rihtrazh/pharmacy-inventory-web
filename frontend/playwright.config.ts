import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/browser",
  fullyParallel: false,
  workers: 1,
  timeout: 30000,
  use: {
    baseURL: "http://localhost:3100",
    locale: "ru-RU",
    trace: "retain-on-failure",
    actionTimeout: 10000,
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "webkit", use: { ...devices["iPhone 13"] } },
  ],
  webServer: [
    {
      command: "cd .. && uv run python frontend/scripts/serve_e2e.py",
      env: { PYTHONPATH: "." },
      url: "http://127.0.0.1:8100/openapi.json",
      timeout: 120000,
      reuseExistingServer: false,
    },
    {
      command: "npm run dev -- --port 3100",
      url: "http://localhost:3100",
      env: {
        API_INTERNAL_URL: "http://127.0.0.1:8100",
        NEXT_DIST_DIR: ".next-e2e",
      },
      timeout: 120000,
      reuseExistingServer: false,
    },
  ],
});
