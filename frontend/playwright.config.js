import { defineConfig } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const windows = process.platform === "win32";
const python = process.env.RECEIPT_PYTHON || (windows ? "venv\\Scripts\\python.exe" : "./venv/bin/python");
const npm = windows ? "npm.cmd" : "npm";
const apiUrl = "http://127.0.0.1:8011";
const baseURL = "http://127.0.0.1:5177";
const expenseCsvPath = resolve(root, ".pytest_cache", `receipt-browser-${randomUUID()}`, "expenses.csv");

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 15_000 },
  metadata: { expenseCsvPath },
  use: {
    baseURL,
    browserName: "chromium",
    channel: process.env.RECEIPT_BROWSER_CHANNEL || undefined,
  },
  webServer: [
    {
      cwd: root,
      command: `"${python}" -m uvicorn tests.receipt_browser_app:app --host 127.0.0.1 --port 8011 --no-access-log`,
      url: `${apiUrl}/openapi.json`,
      env: { EXPENSE_CSV_PATH: expenseCsvPath, RECEIPT_ENABLE_LIVE_RATES: "0", RECEIPT_TEST_REFERENCE_RATES: "1", PYTHON_DOTENV_DISABLED: "1" },
    },
    {
      command: `${npm} run dev -- --host 127.0.0.1 --port 5177 --strictPort`,
      url: baseURL,
      env: { RECEIPT_API_TARGET: apiUrl },
    },
  ],
});
