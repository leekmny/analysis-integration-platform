import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  use: {
    baseURL: process.env.UI_BASE_URL || "http://127.0.0.1:5173",
    viewport: { width: 1360, height: 900 },
  },
});
