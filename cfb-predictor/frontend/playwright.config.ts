// End-to-end tests: a real browser drives the real frontend and the real orchestrator. Only the
// ETL and regression services are faked (e2e/fake-upstreams.mjs), so no API keys are needed.
// Playwright starts all three servers; locally, ones already running on these ports are reused.
// Run: npm run e2e   (needs uv for the orchestrator, and `npx playwright install chromium` once,
// or PW_CHANNEL=msedge to use Microsoft Edge instead)
import { defineConfig, devices } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ACCESS_CODE } from "./e2e/constants";

const FAKE_PORT = 8101;
const API_PORT = 8100;
const WEB_PORT = 3100;

// A fresh, empty plans folder every run, so a week can always be locked.
const plansDir = mkdtempSync(join(tmpdir(), "bettor-e2e-"));

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.e2e.ts",
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: `http://localhost:${WEB_PORT}`, trace: "retain-on-failure" },
  // PW_CHANNEL=msedge (or chrome) uses an installed browser instead of Playwright's own Chromium.
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], channel: process.env.PW_CHANNEL || undefined } }],
  webServer: [
    {
      command: `node e2e/fake-upstreams.mjs ${FAKE_PORT}`,
      url: `http://localhost:${FAKE_PORT}/health`,
      reuseExistingServer: !process.env.CI,
    },
    {
      // The orchestrator from src/, with the same Python and locked packages as its unit tests.
      command: `uv run --python 3.12 --frozen uvicorn app.main:app --port ${API_PORT}`,
      cwd: "../src/orchestrator",
      url: `http://localhost:${API_PORT}/health`,
      timeout: 240_000,             // the first run installs the orchestrator's packages
      reuseExistingServer: !process.env.CI,
      env: {
        ETL_URL: `http://localhost:${FAKE_PORT}`,
        REGRESSION_URL: `http://localhost:${FAKE_PORT}`,
        QDRANT_URL: "",                  // in-memory vector store; the weekly flow doesn't search it
        PLANS_DIR: plansDir,
        DATA_DIR: plansDir,
        ACCESS_CODE,
        ANTHROPIC_API_KEY: "unused",     // the weekly flow makes no LLM calls
      },
    },
    {
      command: `npm run dev -- --port ${WEB_PORT} --strictPort`,
      url: `http://localhost:${WEB_PORT}`,
      reuseExistingServer: !process.env.CI,
      env: { API_TARGET: `http://localhost:${API_PORT}` },
    },
  ],
});
