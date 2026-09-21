import { defineConfig } from "@playwright/test";
import path from "node:path";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
const root = path.resolve(
  process.env.AMSAGENT_E2E_ROOT ||
    mkdtempSync(path.join(tmpdir(), "amsagent-browser-")),
);
process.env.AMSAGENT_E2E_ROOT = root;
const port = process.env.AMSAGENT_E2E_PORT || "8765";
export default defineConfig({
  testDir: "./e2e",
  testMatch: "management.spec.ts",
  timeout: 120000,
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    headless: true,
    launchOptions: process.env.AMSAGENT_BROWSER
      ? { executablePath: process.env.AMSAGENT_BROWSER }
      : undefined,
    screenshot: "only-on-failure",
  },
  webServer: {
    command: `${process.env.AMSAGENT_PYTHON || "../.venv/bin/python"} e2e/server.py`,
    url: `http://127.0.0.1:${port}/health`,
    timeout: 120000,
    reuseExistingServer: false,
    env: { AMSAGENT_E2E_ROOT: root, LITELLM_LOCAL_MODEL_COST_MAP: "True" },
  },
  reporter: "list",
});
