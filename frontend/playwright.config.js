import { defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const root = fileURLToPath(new URL("../", import.meta.url));
const windows = process.platform === "win32";
const venv = path.join(root, windows ? ".venv/Scripts/python.exe" : ".venv/bin/python");
const python = process.env.SOP_TEST_PYTHON || (existsSync(venv) ? venv : "python");
const apiServer = (port, env = {}) => ({
  command: `"${python}" -B -m uvicorn test_server:app --app-dir frontend/tests --port ${port} --host 127.0.0.1`,
  cwd: root,
  env: { ...process.env, ...env },
  url: `http://127.0.0.1:${port}/health`,
  timeout: 60000,
});

export default defineConfig({
  testDir: "./tests",
  timeout: 150000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:8079",
    channel: process.env.SOP_TEST_BROWSER || (windows ? "msedge" : undefined),
    launchOptions: { args: ["--no-first-run"] },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  // The second server runs the hybrid in shadow mode. The first keeps the legacy default.
  webServer: [apiServer(8079, { HYBRID_MODE: "legacy" }), apiServer(8078, { HYBRID_MODE: "shadow" })],
});
