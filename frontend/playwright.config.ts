import { defineConfig, devices } from "@playwright/test";
import os from "node:os";
import path from "node:path";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  workers: 1,
  reporter: "dot",
  outputDir:
    process.env.PLAYWRIGHT_OUTPUT_DIR ??
    path.join(os.tmpdir(), "vaganexo-security-validation-playwright-results"),
  timeout: 60_000,
  expect: { timeout: 10_000 },
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.E2E_WEB_URL ?? "http://127.0.0.1:18030",
    headless: true,
    screenshot: "off",
    video: "off",
    trace: "off",
  },
});
