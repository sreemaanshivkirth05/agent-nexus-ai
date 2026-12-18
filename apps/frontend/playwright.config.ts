import { defineConfig, devices } from "@playwright/test";

const frontend = new URL(process.env.NEXUS_E2E_FRONTEND_URL ?? "http://127.0.0.1:3000");
const gateway = new URL(process.env.NEXUS_E2E_GATEWAY_URL ?? "http://127.0.0.1:8000");
if ([frontend, gateway].some((url) => url.hostname !== "127.0.0.1")) {
  throw new Error("Browser verification requires an isolated loopback deployment.");
}

export default defineConfig({
  testDir: "./tests/e2e",
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 12_000 },
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    viewport: { width: 1440, height: 900 },
    baseURL: frontend.origin,
    trace: "off",
    screenshot: "off",
    video: "off",
  },
});
