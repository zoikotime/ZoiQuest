import { defineConfig } from "@playwright/test";

const port = Number(process.env.LIVE_PORT ?? 3200);

/**
 * Walks through Website Intelligence against a running ZoiQuest API, worker and the local journey
 * sites. It changes data, so it runs only when asked: `pnpm test:live`, with ZQ_API_URL and an admin
 * test identity in ZQ_DEV_IDENTITY. The README lists what to start first.
 */
export default defineConfig({
  testDir: "tests/live",
  outputDir: "test-results/live",
  workers: 1,
  timeout: 600_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: `http://localhost:${port}`,
    channel: process.env.E2E_BROWSER_CHANNEL ?? "msedge",
    viewport: { width: 1440, height: 900 },
  },
  webServer: {
    command: `node node_modules/next/dist/bin/next start -p ${port}`,
    url: `http://localhost:${port}/website`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
