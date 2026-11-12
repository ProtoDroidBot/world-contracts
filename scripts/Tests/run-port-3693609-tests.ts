"use strict";

const path = require("node:path");
const { spawnSync } = require("node:child_process");
const root = path.resolve(__dirname, "../..");

// This initial milestone checks actual target receipts/contracts and profile
// isolation. It does not substitute historical gameplay suites for acceptance.
const files = [
  "scripts/Tests/frontier-3693609-evidence.test.js",
  "scripts/Tests/frontier-3693609-windows.test.js",
  "server/tests/frontierBuildProfiles.test.js",
  "server/tests/frontierBlockchainProfiles.test.js",
  "tools/frontier-host/config.test.mjs",
  "tools/frontier-host/build-switching.test.mjs",
  "tools/frontier-static/test/client-discovery.test.mjs",
  "tools/frontier-static/test/extractor-cli.test.mjs",
  "tools/frontier-static/test/contract-python.test.mjs",
  "tools/frontier-contracts/export-frontier-contracts.test.mjs",
];

async function main() {
  if (!process.env.EVEJS_FRONTIER_CONTRACT_INDEX) {
    throw new Error("Set EVEJS_FRONTIER_CONTRACT_INDEX to the actual exported 3693609 frontier-contract-index.json before running this suite.");
  }
  const result = spawnSync(process.execPath, ["--test", "--test-concurrency=1", ...files], {
    cwd: root, env: process.env, stdio: "inherit",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) return result.status ?? 1;
  const { resolveContractPython } = await import("../../tools/frontier-contracts/contract-python.mjs");
  const python = resolveContractPython();
  for (const args of [
    ["-m", "unittest", "discover", "-s", "tools/frontier-contracts/test", "-p", "test_source_evidence.py"],
    ["tools/frontier-contracts/test_dump_frontier_contracts.py"],
  ]) {
    const checked = spawnSync(python.command, [...python.argsPrefix, ...args], {
      cwd: root, env: python.env, stdio: "inherit",
    });
    if (checked.error) throw checked.error;
    if (checked.status !== 0) return checked.status ?? 1;
  }
  return 0;
}

main().then(status => { process.exitCode = status; }, error => {
  console.error(`[frontier-3693609-tests] ${error.message}`);
  process.exitCode = 1;
});
