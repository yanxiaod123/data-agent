import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  fullyParallel: false,
  timeout: 30000,
  use: {
    baseURL: "http://127.0.0.1:15173",
    headless: true,
    ...(process.env.CHROME_EXECUTABLE
      ? { launchOptions: { executablePath: process.env.CHROME_EXECUTABLE } }
      : {}),
  },
  webServer: [
    {
      command: "uv run --extra dev python frontend/scripts/e2e_backend.py",
      cwd: "..",
      url: "http://127.0.0.1:18000/openapi.json",
      reuseExistingServer: false,
      timeout: 60000,
    },
    {
      command: "npm run dev -- --port 15173 --strictPort",
      url: "http://127.0.0.1:15173",
      env: { DATA_AGENT_API_TARGET: "http://127.0.0.1:18000" },
      reuseExistingServer: false,
    },
  ],
  reporter: "list",
});
