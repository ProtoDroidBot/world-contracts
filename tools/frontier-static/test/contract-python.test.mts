import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";

import { contractPythonEnvironment, resolveContractPython } from "../../frontier-contracts/contract-python.mjs";
import { buildPythonInvocation } from "../lib/frontier-python.mjs";

const SUCCESS = { status: 0, stdout: "evejs-frontier-contract-python312-ok\n" };

test("contract Python uses the dedicated workspace environment and isolated script invocation", () => {
  const repoRoot = path.resolve("contract analysis workspace");
  const calls: any[] = [];
  const runner = resolveContractPython({
    repoRoot,
    platform: "win32",
    env: { PATH: "system tools", PYTHONPATH: "retail/code.ccp", PythonHome: "retail/bin64" },
    probe(command, args, options) {
      calls.push({ command, args, options });
      return SUCCESS;
    },
  });
  assert.equal(calls.length, 1);
  assert.equal(runner.command, path.join(repoRoot, "_local/frontier-contract-python312/Scripts/python.exe"));
  assert.deepEqual(calls[0].args.slice(0, 3), ["-I", "-B", "-c"]);
  assert.match(calls[0].args[3], /sys\.version_info\[:2\] == \(3, 12\)/);
  assert.match(calls[0].args[3], /from google\.protobuf import descriptor_pb2, descriptor_pool, json_format/);
  assert.doesNotMatch(calls[0].args[3], /code\.ccp|bin64|sys\.path|ctypes|add_dll_directory/);
  assert.deepEqual(calls[0].options.env, { PATH: "system tools", PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION: "python" });
  const invocation = buildPythonInvocation(runner, path.resolve("dump_frontier_contracts.py"), ["--request", "request.json"]);
  assert.deepEqual(invocation.args, ["-I", "-B", path.resolve("dump_frontier_contracts.py"), "--request", "request.json"]);
  assert.equal(invocation.env, runner.env);
});

test("explicit contract interpreter selection fails closed without native or implicit fallbacks", () => {
  const calls: string[] = [];
  assert.throws(() => resolveContractPython({
    platform: "win32",
    env: { EVEJS_FRONTIER_PYTHON312: "selected-python.exe" },
    probe(command) {
      calls.push(command);
      return { status: 1, stderr: "ModuleNotFoundError: No module named 'google'" };
    },
  }), /No usable isolated external CPython 3\.12 with installed protobuf/);
  assert.deepEqual(calls, ["selected-python.exe"]);
});

test("contract Python falls back through external interpreters and retains Windows launcher isolation", () => {
  const calls: any[] = [];
  const runner = resolveContractPython({
    platform: "win32",
    env: {},
    probe(command, args) {
      calls.push({ command, args });
      return command === "py.exe" ? SUCCESS : { status: null, error: new Error("ENOENT") };
    },
  });
  assert.equal(calls.length, 3);
  assert.equal(runner.command, "py.exe");
  assert.deepEqual(runner.argsPrefix, ["-3.12", "-I", "-B"]);
});

test("portable contract Python never introduces client import paths", () => {
  const calls: any[] = [];
  const runner = resolveContractPython({
    platform: "linux",
    env: { PYTHONPATH: "/retail/code.ccp", PYTHONSTARTUP: "/retail/start.py", PYTHONUSERBASE: "/retail/bin64", KEEP: "value" },
    probe(command, args, options) {
      calls.push({ command, args, options });
      return command === "python3.12" ? SUCCESS : { status: 1, stderr: "not CPython 3.12" };
    },
  });
  assert.equal(runner.command, "python3.12");
  assert.deepEqual(runner.argsPrefix, ["-I", "-B"]);
  for (const call of calls) {
    assert.deepEqual(call.options.env, { KEEP: "value", PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION: "python" });
    assert.doesNotMatch(call.args.join(" "), /retail|code\.ccp|bin64/);
  }
});

test("contract interpreter environment removes inherited Python settings case-insensitively", () => {
  const supplied = { PATH: "tools", PYTHONPATH: "client", PythonHome: "client", PYTHONINSPECT: "1",
    protocol_buffers_python_implementation: "cpp" };
  assert.deepEqual(contractPythonEnvironment(supplied), { PATH: "tools", PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION: "python" });
  assert.equal(supplied.PYTHONPATH, "client");
});
