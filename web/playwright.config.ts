import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { defineConfig, devices } from "@playwright/test";

const windows = process.platform === "win32";
export const python = process.env.AFTERLIFE_PYTHON ?? resolve("../server/.venv", windows ? "Scripts/python.exe" : "bin/python");
// Workers read this file again, and must not each make a folder.
process.env.AFTERLIFE_E2E ??= mkdtempSync(join(tmpdir(), "afterlife-e2e-"));
const PORT = process.env.AFTERLIFE_E2E_PORT ?? "8500";
export const SESSION = join(process.env.AFTERLIFE_E2E, "session.json");

const browser = {
  ...devices["Desktop Chrome"],
  // Windows always has Edge, which saves downloading a browser.
  ...(windows && !process.env.CI ? { channel: "msedge" } : {}),
  storageState: SESSION,
  // No graphics card, as on GitHub, so that the tests see the same page everywhere.
  launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
};

/** Real screens against a real vault and five real storage nodes, started fresh for each run. */
export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  expect: { timeout: 10_000 },
  workers: 4,
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: `http://localhost:${PORT}`, trace: "retain-on-failure" },
  projects: [
    { name: "sign in", testMatch: "start.setup.ts", use: { ...browser, storageState: { cookies: [], origins: [] } } },
    { name: "screens", testIgnore: ["start.setup.ts", "outage.spec.ts"], use: browser, dependencies: ["sign in"] },
    // Takes nodes down, so it waits until nothing else needs them.
    { name: "outage", testMatch: "outage.spec.ts", use: browser, dependencies: ["screens"] },
  ],
  webServer: {
    command: `"${python}" -m afterlife.cli demo --no-open --port ${PORT} --data "${join(process.env.AFTERLIFE_E2E, "data")}"`,
    url: `http://localhost:${PORT}/healthz`,
    timeout: 60_000,
    stderr: "ignore",
    gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 },
  },
});
