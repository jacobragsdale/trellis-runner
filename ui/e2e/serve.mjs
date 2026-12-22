/* What Playwright tests: a fresh build of the frontend, served by the API as `python -m trellis_studio.api` serves it,
 * on a state folder of its own that is removed when the tests end. */

import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const ui = path.resolve(import.meta.dirname, "..");
const port = process.argv[2];

const built = spawnSync("npx", ["vp", "build"], { cwd: ui, encoding: "utf8" });
if (built.status !== 0) {
  process.stderr.write(`${built.stdout}${built.stderr}`);
  process.exit(built.status ?? 1);
}

const state = mkdtempSync(path.join(tmpdir(), "trellis-studio-e2e-"));
const server = spawn(
  "uv",
  ["run", "python", "-m", "trellis_studio.api", "--port", port, "--state-dir", state],
  {
    cwd: path.dirname(ui),
    // Its faults, without a line for every run it solves.
    env: { ...process.env, FI_LOG_LEVEL: "WARNING" },
    stdio: "inherit",
  },
);
// Playwright signals the whole group, the server included; this process outlives it only to clear up.
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    server.kill(signal);
  });
}
server.on("exit", (code) => {
  rmSync(state, { force: true, recursive: true });
  process.exit(code ?? 0);
});
