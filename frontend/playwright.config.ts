import { defineConfig } from "@playwright/test";

// Browser tests against a running stack (docker compose up), freshly reset:
//   docker compose exec api python -m app.demo reset
//   npm run e2e
// Locally this uses the installed Edge (E2E_CHANNEL=msedge); CI installs Playwright's Chromium.
export default defineConfig({
  testDir: "e2e",
  workers: 1, // the run changes shared demo data, so steps must not race each other
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080",
    channel: process.env.E2E_CHANNEL || undefined,
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: process.env.E2E_VIDEO === "1" ? { mode: "on", size: { width: 1440, height: 900 } } : "off",
  },
});
