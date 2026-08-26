const { defineConfig } = require("@playwright/test");

const E2E_PORT = 18000;
const E2E_ORIGIN = `http://127.0.0.1:${E2E_PORT}`;

module.exports = defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  retries: 0,
  workers: 1,
  reporter: "line",
  use: {
    baseURL: E2E_ORIGIN,
    channel: "chrome",
    headless: true,
  },
  webServer: {
    command: `.venv\\Scripts\\python.exe -m uvicorn src.api.main:app --host 127.0.0.1 --port ${E2E_PORT}`,
    url: `${E2E_ORIGIN}/health`,
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
