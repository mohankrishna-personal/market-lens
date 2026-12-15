import { defineConfig } from "@playwright/test";

/**
 * Browser smoke test of the main flows against the running app with real data.
 * Start the app first (./scripts/dev.sh) and pass its address and token:
 *   ML_E2E_URL=http://127.0.0.1:5173 ML_E2E_TOKEN=<token> npx playwright test
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.ML_E2E_URL ?? "http://127.0.0.1:5173",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
  },
});
