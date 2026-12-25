import { defineConfig } from "@playwright/test";

/** Runs against the running stack. CHANNEL=chrome uses an installed Chrome instead of a download. */
export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  workers: 2,
  fullyParallel: true,
  reporter: "list",
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:8090",
    channel: process.env.CHANNEL,
    trace: "retain-on-failure",
  },
});
