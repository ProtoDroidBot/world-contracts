"""Stage the imported-ship recharge contract without editing the running server."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

CAPACITOR_RECHARGE_FIELD = "capacitorRechargeModel"
CAPACITOR_RECHARGE_MODEL = "frontier-linear"
RUNTIME_PATHS = ("server/src/space/runtime.ts", "server/src/space/runtime.js")

_OLD_TS = """          const tauSeconds = entity.capacitorRechargeRate / 1000;
          const previousChargeAmount = Cmax * capRatio;
          const rechargedRatio = advancePassiveRechargeRatio(
            capRatio,
            deltaSeconds,
            tauSeconds,
          );"""
_OLD_JS = """                        const tauSeconds = entity.capacitorRechargeRate / 1000;
                        const previousChargeAmount = Cmax * capRatio;
                        const rechargedRatio = advancePassiveRechargeRatio(capRatio, deltaSeconds, tauSeconds);"""


def _replacement(extension: str) -> str:
    indent = " " * (10 if extension == ".ts" else 24)
    continuation = "  " if extension == ".ts" else "    "
    return "\n".join(indent + line for line in (
        "const tauSeconds = entity.capacitorRechargeRate / 1000;",
        "const previousChargeAmount = Cmax * capRatio;",
        "// Imported EVE recharge durations were converted to units per second.",
        f"const rechargeModel = (resolveItemByTypeID(entity.typeID) || {{}}).{CAPACITOR_RECHARGE_FIELD};",
        f'const rechargedRatio = rechargeModel === "{CAPACITOR_RECHARGE_MODEL}"',
        continuation + "? Math.min(1, capRatio + (entity.capacitorRechargeRate * Math.max(0, deltaSeconds) / Cmax))",
        continuation + ": advancePassiveRechargeRatio(capRatio, deltaSeconds, tauSeconds);",
    ))


def _patch_runtime(payload: bytes, extension: str) -> tuple[bytes, bool]:
    text = payload.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    normalized = text.replace("\r\n", "\n")
    original = _OLD_TS if extension == ".ts" else _OLD_JS
    replacement = _replacement(extension)
    if normalized.count(replacement) == 1 and original not in normalized:
        return payload, False
    if normalized.count(original) != 1 or "rechargeModel" in normalized:
        raise ValueError(f"Unknown {extension} capacitor recharge implementation; refusing to patch it")
    return normalized.replace(original, replacement, 1).replace("\n", newline).encode("utf-8"), True


_VM_CHECK = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const blocks = JSON.parse(process.argv[1]);
let checks = 0;
for (const block of blocks) {
  function run(model, ratio, elapsed, rate, capacity) {
    const calls = [];
    const context = {
      entity: {typeID: 2078, capacitorRechargeRate: rate},
      Cmax: capacity, capRatio: ratio, deltaSeconds: elapsed,
      resolveItemByTypeID: id => {
        assert.equal(id, 2078);
        return model === null ? null : {capacitorRechargeModel: model};
      },
      advancePassiveRechargeRatio: (...args) => {calls.push(args); return 0.4321;},
    };
    const value = vm.runInNewContext(`(() => {${block}\nreturn rechargedRatio;})()`, context);
    return {value, calls};
  }
  function near(value, expected) {assert.ok(Math.abs(value - expected) < 1e-12);}
  let result = run('frontier-linear', 0, 10, 250 / 375, 250);
  near(result.value, 10 / 375); assert.equal(result.calls.length, 0); checks++;
  near(run('frontier-linear', 0, 375, 250 / 375, 250).value, 1); checks++;
  near(run('frontier-linear', 0.99, 100, 2, 250).value, 1); checks++;
  near(run('frontier-linear', 0.25, 0, 2, 250).value, 0.25); checks++;
  near(run('frontier-linear', 0.25, -5, 2, 250).value, 0.25); checks++;
  near(run('frontier-linear', 1, 10, 2, 250).value, 1); checks++;
  for (const model of [null, 'legacy', undefined]) {
    result = run(model, 0.25, 10, 375000, 250);
    near(result.value, 0.4321);
    assert.deepEqual(result.calls, [[0.25, 10, 375]]); checks++;
  }
}
process.stdout.write(JSON.stringify({checks, passed: true}));
"""

_COMPILER_CHECK = r"""
const fs = require('node:fs');
const path = require('node:path');
const request = JSON.parse(process.argv[1]);
const ts = require(path.join(request.repository, 'node_modules/typescript'));
const config = ts.readConfigFile(path.join(request.repository, 'tsconfig.json'), ts.sys.readFile);
if (config.error) throw new Error('Cannot read the repository TypeScript configuration');
const parsed = ts.parseJsonConfigFileContent(config.config, ts.sys, request.repository);
if (parsed.errors.length) throw new Error('Invalid repository TypeScript configuration');
const emitted = ts.transpileModule(fs.readFileSync(request.typescript, 'utf8'), {
  compilerOptions: parsed.options,
  fileName: path.join(request.repository, 'server/src/space/runtime.ts'),
}).outputText;
if (emitted !== fs.readFileSync(request.javascript, 'utf8')) {
  throw new Error('Staged runtime.js differs from TypeScript output; a normal server build would invalidate the bundle');
}
process.stdout.write(JSON.stringify({typescriptEmission: true, typescriptVersion: ts.version}));
"""


def stage_runtime_adapter(repository: Path, destination: Path) -> dict:
    """Return checked runtime replacements; installation belongs to the bundle."""
    result = {"replacements": [], "proofs": [], "blockers": []}
    try:
        node = os.environ.get("ELYSIAN_NODE") or shutil.which("node")
        if not node:
            raise ValueError("Node.js is required to validate the server runtime adapter")
        repository = Path(repository).resolve()
        destination = Path(destination).resolve()
        destination.mkdir(parents=True, exist_ok=True)
        candidates = []
        for relative in RUNTIME_PATHS:
            target = (repository / relative).resolve()
            if not target.is_relative_to(repository):
                raise ValueError("Server runtime path escapes the repository")
            original = target.read_bytes()
            payload, changed = _patch_runtime(original, target.suffix)
            staged = destination / target.name
            if staged == target:
                raise ValueError("Runtime staging destination must differ from the server source")
            staged.write_bytes(payload)
            candidates.append((target, staged, original, payload, changed))
        javascript = next(staged for target, staged, *_rest in candidates if target.suffix == ".js")
        environment = os.environ.copy()
        environment.pop("NODE_OPTIONS", None)
        environment.pop("NODE_PATH", None)
        process_options = {"capture_output": True, "text": True, "timeout": 30,
                           "env": environment, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        syntax = subprocess.run([node, "--check", str(javascript)], **process_options)
        if syntax.returncode:
            raise ValueError("Staged server JavaScript failed parsing: " + syntax.stderr.strip())
        check = subprocess.run([node, "-e", _VM_CHECK, json.dumps([_replacement(".ts"), _replacement(".js")])],
                               **process_options)
        if check.returncode:
            raise ValueError("Server recharge contract failed VM checks: " + check.stderr.strip())
        proof = json.loads(check.stdout)
        if (repository / "tsconfig.json").is_file() and (repository / "node_modules/typescript").is_dir():
            typescript = next(staged for target, staged, *_rest in candidates if target.suffix == ".ts")
            request = {"repository": str(repository), "typescript": str(typescript), "javascript": str(javascript)}
            compilation = subprocess.run([node, "-e", _COMPILER_CHECK, json.dumps(request)], **process_options)
            if compilation.returncode:
                raise ValueError("Server runtime TypeScript validation failed: " + compilation.stderr.strip())
            proof.update(json.loads(compilation.stdout))
        result["proofs"].append({"kind": "imported-capacitor-runtime", **proof,
                                 "javascriptSyntax": True, "legacyBranchPreserved": True,
                                 "markerField": CAPACITOR_RECHARGE_FIELD,
                                 "markerValue": CAPACITOR_RECHARGE_MODEL})
        for target, staged, original, payload, changed in candidates:
            result["replacements"].append({"targetPath": str(target), "stagedPath": str(staged),
                                           "beforeSha256": hashlib.sha256(original).hexdigest(),
                                           "sha256": hashlib.sha256(payload).hexdigest()})
            result["proofs"].append({"targetPath": str(target), "changed": changed,
                                     "baselineSha256": hashlib.sha256(original).hexdigest(),
                                     "sha256": hashlib.sha256(payload).hexdigest()})
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        result["blockers"].append(str(exc))
        result["replacements"] = []
    return result
