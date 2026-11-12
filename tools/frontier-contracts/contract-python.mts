import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import type { PythonRunner } from "../frontier-static/lib/frontier-python.mjs";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const PROBE_MARKER = "evejs-frontier-contract-python312-ok";
const CONTRACT_PYTHON_PROBE = [
  "import sys",
  "assert sys.implementation.name == 'cpython' and sys.version_info[:2] == (3, 12), sys.version",
  "from google.protobuf import descriptor_pb2, descriptor_pool, json_format",
  "from google.protobuf.internal import api_implementation",
  "assert api_implementation.Type() == 'python', api_implementation.Type()",
  `print('${PROBE_MARKER}')`,
].join("; ");

interface ContractPythonCandidate {
  command: string;
  prefixArgs: string[];
  description: string;
}

interface ProbeResult {
  status: number | null;
  error?: Error;
  stdout?: string;
  stderr?: string;
}

interface ContractPythonOptions {
  repoRoot?: string;
  platform?: NodeJS.Platform;
  env?: NodeJS.ProcessEnv;
  probe?: (command: string, args: string[], options: {
    encoding: "utf8";
    env: NodeJS.ProcessEnv;
    maxBuffer: number;
  }) => ProbeResult;
}

// Contract extraction reads marshal constants. It needs neither the target's
// Python packages nor its native loaders, even when run beside a retail client.
export function contractPythonEnvironment(env: NodeJS.ProcessEnv = process.env): NodeJS.ProcessEnv {
  const clean = Object.fromEntries(Object.entries(env).filter(([key]) =>
    !/^PYTHON/i.test(key) && key.toUpperCase() !== "PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"));
  return { ...clean, PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION: "python" };
}

export function resolveContractPython({
  repoRoot = REPO_ROOT,
  platform = process.platform,
  env = process.env,
  probe = spawnSync,
}: ContractPythonOptions = {}): PythonRunner {
  const requested = String(env.EVEJS_FRONTIER_PYTHON312 || "").trim();
  const executable = platform === "win32" ? "Scripts/python.exe" : "bin/python";
  const candidates: ContractPythonCandidate[] = requested
    ? [{ command: requested, prefixArgs: [], description: "EVEJS_FRONTIER_PYTHON312" }]
    : [
      { command: path.join(repoRoot, "_local/frontier-contract-python312", executable), prefixArgs: [], description: "repository contract Python 3.12 environment" },
      { command: path.join(repoRoot, platform === "win32" ? "_local/frontier-python312" : "_local/frontier-python312-linux", executable), prefixArgs: [], description: "repository analysis Python 3.12 environment" },
      ...(platform === "win32"
        ? [
          { command: "py.exe", prefixArgs: ["-3.12"], description: "Python launcher" },
          { command: "python3.12.exe", prefixArgs: [], description: "python3.12.exe" },
          { command: "python312.exe", prefixArgs: [], description: "python312.exe" },
          { command: "python.exe", prefixArgs: [], description: "python.exe" },
        ]
        : [
          { command: "python3.12", prefixArgs: [], description: "python3.12" },
          { command: "python3", prefixArgs: [], description: "python3" },
        ]),
    ];
  const environment = contractPythonEnvironment(env);
  const failures: string[] = [];
  for (const candidate of candidates) {
    const isolationArgs = [...candidate.prefixArgs, "-I", "-B"];
    const result = probe(candidate.command, [...isolationArgs, "-c", CONTRACT_PYTHON_PROBE], {
      encoding: "utf8",
      env: environment,
      maxBuffer: 16 * 1024 * 1024,
    });
    if (!result.error && result.status === 0 && result.stdout?.trim() === PROBE_MARKER) {
      return {
        kind: "external-contract-python312",
        command: candidate.command,
        argsPrefix: isolationArgs,
        env: environment,
        description: candidate.description,
      };
    }
    const detail = result.error?.message || result.stderr?.trim() || result.stdout?.trim() || `exit ${result.status}`;
    failures.push(`${candidate.description}: ${detail}`);
  }
  throw new Error(
    "No usable isolated external CPython 3.12 with installed protobuf for contract export. " +
    "Install the contract analysis dependencies in _local/frontier-contract-python312 or set EVEJS_FRONTIER_PYTHON312. " +
    "Target client packages and native loaders are not used.\n" + failures.join("\n"),
  );
}
