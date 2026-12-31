import { defineConfig } from "@playwright/test";

const port = Number(process.env.E2E_PORT ?? 3100);

const consoleOn = (at: number, env?: Record<string, string>) => ({
  command: `node node_modules/next/dist/bin/next start -p ${at}`,
  url: `http://localhost:${at}/overview`,
  reuseExistingServer: true,
  timeout: 60_000,
  env,
});

/** Runs against the production build, using the Edge browser already on Windows. */
export default defineConfig({
  testDir: "tests/e2e",
  outputDir: "test-results",
  fullyParallel: true,
  // More browsers at once compete for memory on a typical laptop and run slower.
  workers: 2,
  timeout: 30_000,
  use: {
    baseURL: `http://localhost:${port}`,
    channel: process.env.E2E_BROWSER_CHANNEL ?? "msedge",
    viewport: { width: 1440, height: 900 },
  },
  webServer: [
    consoleOn(port),
    // With a test identity, for the tests that answer the console's requests themselves (tests/e2e/answers.ts).
    // Port 9 is never an API, so a request no test answers cannot reach a real one.
    consoleOn(port + 1, { ZQ_DEV_IDENTITY: "person@example.test", ZQ_API_URL: "http://127.0.0.1:9" }),
  ],
});
