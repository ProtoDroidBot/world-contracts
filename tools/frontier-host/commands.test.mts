import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { nativeCommand } from "./commands.mjs";

test("Windows pnpm resolves standalone ESM and legacy CLIs before Corepack", { skip: process.platform !== "win32" }, t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier pnpm CLI "));
  const node = process.execPath;
  t.after(() => {
    process.execPath = node;
    fs.rmSync(root, { recursive: true, force: true });
  });
  // Isolate the directory beside Node as well as PATH from host installations.
  const nodeDirectory = path.join(root, "node");
  const pnpmDirectory = path.join(root, "pnpm");
  process.execPath = path.join(nodeDirectory, "node.exe");
  const bin = path.join(pnpmDirectory, "node_modules/pnpm/bin");
  fs.mkdirSync(bin, { recursive: true });
  const esm = path.join(bin, "pnpm.mjs");
  const legacy = path.join(bin, "pnpm.cjs");
  fs.writeFileSync(esm, "export {};\n");
  fs.writeFileSync(legacy, "module.exports = {};\n");
  const corepack = path.join(nodeDirectory, "node_modules/corepack/dist/pnpm.js");
  fs.mkdirSync(path.dirname(corepack), { recursive: true });
  fs.writeFileSync(corepack, "module.exports = {};\n");
  const args = ["--dir", "a project with spaces", "--version"];
  const env = { PATH: pnpmDirectory };
  assert.deepEqual(nativeCommand("pnpm", args, env), { command: process.execPath, args: [esm, ...args] });
  fs.unlinkSync(esm);
  assert.deepEqual(nativeCommand("pnpm", args, env), { command: process.execPath, args: [legacy, ...args] });
});
