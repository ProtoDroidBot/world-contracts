import assert from "node:assert/strict";
import test from "node:test";

import { parseArgs, resolveExtractionRunner } from "../extract-frontier-static.mjs";
import { resolvePurePython } from "../lib/pure-python.mjs";

test("pure extraction options are explicit and validate backend names", () => {
  assert.equal(parseArgs([]).backend, "native");
  const args = parseArgs(["--backend", "pure", "--layout-path", "layouts", "--dry-run"]);
  assert.equal(args.backend, "pure");
  assert.equal(args.layoutPaths.length, 1);
  assert.equal(args.dryRun, true);
  assert.throws(() => parseArgs(["--backend", "auto"]), /Invalid FSD backend/);
  assert.throws(() => parseArgs(["--backend"]), /Invalid FSD backend/);
  assert.throws(() => parseArgs(["--layout-path"]), /requires a directory/);
});

test("pure runner selection never enters the client ABI/import resolver", () => {
  const runner = { kind: "pure-python" };
  assert.equal(resolveExtractionRunner("pure", "missing-client", "missing-tools", {
    resolvePurePython: () => runner,
    resolveFrontierPython: () => { throw new Error("native resolver invoked"); },
  }), runner);
});

test("standalone Python probing ignores the client import path and uses isolated execution", () => {
  const calls: any[] = [];
  const runner = resolvePurePython({
    platform: "linux",
    environment: { EVEJS_FSD_PYTHON: "/standalone/python", PYTHONPATH: "/client/bin64", PYTHONHOME: "/client", PATH: "/bin" },
    probe: (command, args, options) => {
      calls.push({ command, args, options });
      return { status: 0, stdout: "evejs-fsd-python-ok\n" };
    },
  });
  assert.equal(calls.length, 1);
  assert.equal(runner.command, "/standalone/python");
  assert.deepEqual(runner.argsPrefix, ["-I"]);
  assert.equal(calls[0].options.env.PYTHONPATH, undefined);
  assert.equal(calls[0].options.env.PYTHONHOME, undefined);
  assert.equal(calls[0].args.join(" ").includes("typesLoader"), false);
  assert.equal(calls[0].args.join(" ").includes("bin64"), false);
});

test("standalone Python failures stay explicit without an embedded runtime fallback", () => {
  assert.throws(() => resolvePurePython({
    platform: "win32", environment: {}, repoRoot: "missing",
    probe: () => ({ status: 1, stdout: "", stderr: "missing interpreter" }),
  }), /Pure FSD decoding requires Python 3.11/);
});
