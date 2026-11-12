"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const root = path.resolve(__dirname, "../..");

async function main() {
  if (process.platform !== "win32") throw new Error("3693609 staging acceptance requires native Windows.");
  const { resolvePython312 } = await import("../../tools/frontier-host/preflight.mjs");
  const python = resolvePython312(process.env.EVEJS_FRONTIER_NATIVE_PYTHON312);
  const source = path.resolve(process.env.FRONTIER_3693609_CLIENT_ROOT ||
    path.join(root, "clientbuilds/E6C7mc-Stillness-3693609"));
  const stage = path.resolve(process.env.FRONTIER_3693609_STAGED_ROOT ||
    path.join(root, "_local/frontier-client-stage/3693609"));
  fs.accessSync(path.join(source, "stillness/code.ccp"));
  fs.accessSync(path.join(stage, ".evejs-frontier-stage.json"));
  const env = { ...process.env, EVEJS_FRONTIER_NATIVE_PYTHON312: python,
    EVEJS_FRONTIER_3693609_CLIENT_ROOT: path.join(source, "stillness"),
    FRONTIER_3693609_CLIENT_ARCHIVE: path.join(source, "stillness/code.ccp") };
  const invocations = [
    [process.execPath, ["--test", "--test-concurrency=1", "scripts/Tests/frontier-3693609-staging.test.js",
      "scripts/Tests/frontier-3693609-trust.test.js", "scripts/Tests/frontier-dapp-marker-cleanup.test.js"]],
    [python, ["-B", "-m", "unittest", "discover", "-s", "tools/frontier-client/test", "-p", "test_*3693609*.py"]],
    [python, ["-B", "tools/frontier-client/verify_3693609_stage.py", "--client-root", source,
      "--stage", stage, "--report", path.join(root, "_local/frontier-evidence/3693609/staging-receipt.json"),
      "--exercise-copy-patches"]],
  ];
  for (const [command, args] of invocations) {
    const result = spawnSync(command, args, { cwd: root, env, stdio: "inherit" });
    if (result.error) throw result.error;
    if (result.status !== 0) return result.status ?? 1;
  }
  return 0;
}

main().then(status => { process.exitCode = status; }, error => {
  console.error(`[frontier-3693609-stage-tests] ${error.message}`);
  process.exitCode = 1;
});
