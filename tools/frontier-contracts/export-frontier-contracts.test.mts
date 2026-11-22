import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import test from "node:test";

import { publishSnapshot } from "./export-frontier-contracts.mjs";

function fixture(t: any) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-contract-publish-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const output = path.join(root, "snapshot");
  const work = path.join(root, "new-snapshot");
  fs.mkdirSync(output);
  fs.mkdirSync(work);
  for (const directory of [output, work]) {
    fs.writeFileSync(path.join(directory, "frontier-contract-manifest.json"),
      JSON.stringify({ format: "evejs-frontier-contracts-v1" }));
  }
  fs.writeFileSync(path.join(output, "contracts.pb"), "previous-verified-snapshot");
  fs.writeFileSync(path.join(work, "contracts.pb"), "new-verified-snapshot");
  return { root, output, work };
}

test("completed export replaces an owned snapshot and removes its backup", t => {
  const { root, output, work } = fixture(t);
  publishSnapshot(work, output, true);
  assert.equal(fs.readFileSync(path.join(output, "contracts.pb"), "utf8"), "new-verified-snapshot");
  assert.deepEqual(fs.readdirSync(root), ["snapshot"]);
});

test("completed export publishes to a new destination without force", t => {
  const { root, work } = fixture(t);
  const output = path.join(root, "first-snapshot");
  publishSnapshot(work, output, false);
  assert.equal(fs.readFileSync(path.join(output, "contracts.pb"), "utf8"), "new-verified-snapshot");
  assert.equal(fs.existsSync(work), false);
});

test("completed export replaces an empty destination without force", t => {
  const { root, work } = fixture(t);
  const output = path.join(root, "empty-snapshot");
  fs.mkdirSync(output);
  publishSnapshot(work, output, false);
  assert.equal(fs.readFileSync(path.join(output, "contracts.pb"), "utf8"), "new-verified-snapshot");
  assert.deepEqual(fs.readdirSync(root).sort(), ["empty-snapshot", "snapshot"]);
});

test("existing snapshot remains untouched when force is absent", t => {
  const { root, output, work } = fixture(t);
  assert.throws(() => publishSnapshot(work, output, false), /Re-run with --force/);
  assert.equal(fs.readFileSync(path.join(output, "contracts.pb"), "utf8"), "previous-verified-snapshot");
  assert.equal(fs.existsSync(work), true);
  assert.deepEqual(fs.readdirSync(root).sort(), ["new-snapshot", "snapshot"]);
});

test("failed publication restores the previous exporter-owned snapshot", t => {
  const { root, output, work } = fixture(t);
  const previous = fs.readFileSync(path.join(output, "contracts.pb"));
  const rename: typeof fs.renameSync = (source, destination) => {
    if (source === work) throw new Error("injected publication rename failure");
    fs.renameSync(source, destination);
  };
  assert.throws(() => publishSnapshot(work, output, true, rename), /injected publication rename failure/);
  assert.deepEqual(fs.readFileSync(path.join(output, "contracts.pb")), previous);
  assert.equal(fs.existsSync(work), true, "failed new snapshot remains available for diagnosis");
  assert.deepEqual(fs.readdirSync(root).sort(), ["new-snapshot", "snapshot"]);
});

test("failed rollback preserves the prior snapshot in an identified backup", t => {
  const { root, output, work } = fixture(t);
  const previous = fs.readFileSync(path.join(output, "contracts.pb"));
  let renames = 0;
  const rename: typeof fs.renameSync = (source, destination) => {
    if (++renames > 1) throw new Error("injected filesystem failure");
    fs.renameSync(source, destination);
  };
  assert.throws(() => publishSnapshot(work, output, true, rename), /previous snapshot is preserved at .*backup-/);
  const backups = fs.readdirSync(root).filter(name => name.startsWith("snapshot.backup-"));
  assert.equal(backups.length, 1);
  assert.deepEqual(fs.readFileSync(path.join(root, backups[0], "contracts.pb")), previous);
});

test("force does not replace an unowned destination", t => {
  const { output, work } = fixture(t);
  fs.unlinkSync(path.join(output, "frontier-contract-manifest.json"));
  assert.throws(() => publishSnapshot(work, output, true), /not owned by this exporter/);
  assert.equal(fs.readFileSync(path.join(output, "contracts.pb"), "utf8"), "previous-verified-snapshot");
});

test("CLI extraction failure leaves the previous owned snapshot available", t => {
  const { root, output } = fixture(t);
  const tools = path.join(root, "repo", "tools");
  const exporter = path.join(tools, "frontier-contracts", "export-frontier-contracts.mjs");
  const library = path.join(tools, "frontier-static", "lib");
  fs.mkdirSync(path.dirname(exporter), { recursive: true });
  fs.mkdirSync(library, { recursive: true });
  fs.copyFileSync(new URL("./export-frontier-contracts.mjs", import.meta.url), exporter);
  fs.writeFileSync(path.join(root, "code.ccp"), "fixture archive");
  // Isolate client discovery and the external interpreter while executing the
  // real exporter entry point, including destination validation and staging.
  fs.writeFileSync(path.join(library, "frontier-client-discovery.mjs"), `
    import path from 'node:path';
    export function discoverFrontierClients({ clientRoot }) {
      return [{ build: 3693609, channel: 'fixture', buildRoot: clientRoot,
        files: { codeArchive: path.join(clientRoot, 'code.ccp') } }];
    }
    export function selectBuild(candidates) { return candidates[0]; }
  `);
  fs.writeFileSync(path.join(path.dirname(exporter), "contract-python.mjs"),
    "export function resolveContractPython() { return {}; }\n");
  fs.writeFileSync(path.join(library, "frontier-python.mjs"), `
    export function buildPythonInvocation() {
      return { command: process.execPath, env: process.env,
        args: ['-e', 'console.error("injected extraction failure"); process.exit(1)'] };
    }
  `);
  const result = spawnSync(process.execPath, [exporter, "--client-root", root,
    "--out", output, "--force"], { encoding: "utf8" });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /injected extraction failure/);
  assert.deepEqual(fs.readdirSync(root).filter(name => name.startsWith("snapshot.tmp-")), []);
  assert.equal(fs.readFileSync(path.join(output, "contracts.pb"), "utf8"), "previous-verified-snapshot");
  assert.equal(JSON.parse(fs.readFileSync(path.join(output, "frontier-contract-manifest.json"), "utf8")).format,
    "evejs-frontier-contracts-v1");
});
