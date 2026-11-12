import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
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
