import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";
import { parseArgs, resolveDonorPython } from "../import-frontier-donor.mjs";

test("donor import requires an explicit source and preserves exact fixed-build scope", () => {
  assert.throws(() => parseArgs([]), /client-root is required/);
  assert.throws(() => parseArgs(["--client-root", "--force"]), /requires a path/);
  assert.throws(() => parseArgs(["--client-root", "fixture", "--build", "3693609"]), /Unknown argument/);
  const options = parseArgs(["--client-root", "fixture", "--out", "candidate", "--force"]);
  assert.equal(options.clientRoot, path.resolve("fixture"));
  assert.equal(options.out, path.resolve("candidate"));
  assert.equal(options.force, true);
  assert.equal(parseArgs(["--help"]).help, true);
});

test("donor Python probe uses isolated x64 CPython without donor code or injected Python paths", () => {
  const calls: any[] = [];
  const probe = ((command: string, args: string[], options: any) => {
    calls.push({ command, args, options });
    return { status: 0, stdout: "evejs-donor-python312-x64-ok\n", stderr: "" };
  }) as any;
  const runner = resolveDonorPython({ platform: "win32", env: {
    EVEJS_FRONTIER_PYTHON312: "explicit-python.exe", PYTHONPATH: "untrusted", PythonHome: "untrusted", PATH: "system",
  }, probe });
  assert.equal(runner.command, "explicit-python.exe");
  assert.deepEqual(runner.args, ["-I", "-B"]);
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].args.slice(0, 3), ["-I", "-B", "-c"]);
  assert.match(calls[0].args[3], /struct.calcsize/);
  assert.doesNotMatch(calls[0].args[3], /sys.path|code.ccp|Loader/);
  assert.equal(runner.env.PYTHONPATH, undefined);
  assert.equal(runner.env.PythonHome, undefined);
  assert.equal(runner.env.PATH, "system");
});

test("an explicitly selected incompatible interpreter never falls back to another runtime", () => {
  let calls = 0;
  const probe = (() => { calls++; return { status: 1, stderr: "wrong ABI" }; }) as any;
  assert.throws(() => resolveDonorPython({ platform: "win32", env: { EVEJS_FRONTIER_PYTHON312: "wrong.exe" }, probe }), /wrong ABI/);
  assert.equal(calls, 1);
  assert.throws(() => resolveDonorPython({ platform: "linux", probe }), /require Windows/);
});
