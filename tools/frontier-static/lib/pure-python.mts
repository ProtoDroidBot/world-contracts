import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import type { PythonRunner } from "./frontier-python.mjs";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const PROBE = "import sys; assert sys.version_info >= (3, 11), sys.version; print('evejs-fsd-python-ok')";

// This runner deliberately has no client directory, ABI, DLL, or import probe.
function resolvePurePython({
  platform = process.platform,
  environment = process.env,
  repoRoot = REPO_ROOT,
  probe = (command, args, options) => spawnSync(command, args, options),
}: Record<string, any> = {}): PythonRunner {
  const env = { ...environment, PYTHONUTF8: "1" };
  for (const key of Object.keys(env)) {
    if (["PYTHONHOME", "PYTHONPATH"].includes(key.toUpperCase())) delete env[key];
  }
  const windows = platform === "win32";
  const candidates = [
    ...(environment.EVEJS_FSD_PYTHON ? [[environment.EVEJS_FSD_PYTHON, []]] : []),
    [path.join(repoRoot, "tools", ".elysian-suite", "venv", ...(windows ? ["Scripts", "python.exe"] : ["bin", "python"])), []],
    [path.join(repoRoot, "_local", "frontier-python312", ...(windows ? ["Scripts", "python.exe"] : ["bin", "python"])), []],
    ...(windows ? [["py.exe", ["-3"]], ["python.exe", []]] : [["python3", []], ["python", []]]),
  ];
  const failures: string[] = [];
  for (const [command, prefix] of candidates as [string, string[]][]) {
    const result = probe(command, [...prefix, "-I", "-c", PROBE], {
      env, encoding: "utf8", timeout: 15_000, windowsHide: true,
    });
    if (!result.error && result.status === 0 && result.stdout.trim() === "evejs-fsd-python-ok") {
      return {
        kind: "pure-python", command, argsPrefix: [...prefix, "-I"], env,
        description: "standalone Python 3.11+ (no client runtime)",
      };
    }
    failures.push(`${command}: ${result.error?.message || result.stderr?.trim() || `exit ${result.status}`}`);
  }
  throw new Error(`Pure FSD decoding requires Python 3.11+. Set EVEJS_FSD_PYTHON.\n${failures.join("\n")}`);
}

export { resolvePurePython };
