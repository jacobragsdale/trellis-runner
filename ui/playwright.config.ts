/* The browser tests of the whole studio: the built frontend, the API and the solver, with nothing recorded or faked.
 * `npx playwright test` builds the frontend, starts the API on a state folder of its own and stops both at the end. */

import { defineConfig } from "@playwright/test";

const port = 18_820;
const address = `http://127.0.0.1:${String(port)}`;

export default defineConfig({
  expect: { timeout: 15_000 },
  forbidOnly: process.env["CI"] !== undefined,
  // One browser at a time: a page of Parallax and a book of a thousand solving beside it are enough for a machine.
  fullyParallel: false,
  outputDir: "test-results",
  reporter: [["list"]],
  retries: 0,
  testDir: "e2e",
  testMatch: "*.e2e.ts",
  timeout: 90_000,
  use: {
    baseURL: address,
    // PORT: at work, download it from an internal mirror, or add `channel: "msedge"` for the browser already there.
    browserName: "chromium",
    trace: "retain-on-failure",
    viewport: { height: 900, width: 1440 },
  },
  webServer: {
    command: `python3 e2e/serve.py ${String(port)}`,
    gracefulShutdown: { signal: "SIGTERM", timeout: 15_000 },
    reuseExistingServer: false,
    timeout: 240_000,
    url: `${address}/api/health`,
  },
  workers: 1,
});
