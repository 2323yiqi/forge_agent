import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "tests",
  workers: 1,
  timeout: 30000,
  expect: { timeout: 9000 },
  use: {
    baseURL: "http://127.0.0.1:5180",
    channel: process.env.PW_CHANNEL || "chrome",
    viewport: { width: 1366, height: 870 },
  },
  webServer: {
    command: "npm run dev -- --port 5180 --strictPort",
    url: "http://127.0.0.1:5180/v1/agents",
    env: { FORGE_API_URL: "", FORGE_DEMO_TARGET: "", FORGE_DEMO_SECRET: "" },
    reuseExistingServer: false,
  },
});
