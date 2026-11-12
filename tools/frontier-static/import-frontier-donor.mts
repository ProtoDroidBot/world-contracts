import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(SCRIPT_DIR, "../..");
const MARKER = "evejs-donor-python312-x64-ok";
const PROBE = [
  "import sys, struct",
  "assert sys.implementation.name == 'cpython' and sys.version_info[:2] == (3, 12), sys.version",
  "assert struct.calcsize('P') == 8, '64-bit CPython required'",
  `print('${MARKER}')`,
].join("; ");

export function usage(): string {
  return [
    "Import the exact 3551616 universe source for the 3693609 port on Windows.",
    "",
    "Usage: npm run frontier:import-donor -- --client-root <path> [options]",
    "  --client-root <path>  3551616 Stillness installation or its parent",
    "  --out <path>          Default: _local/frontier-imports/3551616-for-3693609",
    "  --force               Replace a previously owned donor import",
    "  -h, --help            Show this help",
    "",
    "Imports source data with explicit provenance; does not activate a server world.",
  ].join("\n");
}

export function parseArgs(argv: string[]) {
  const options = { clientRoot: "", out: path.join(REPO_ROOT, "_local/frontier-imports/3551616-for-3693609"), force: false, help: false };
  for (let index = 0; index < argv.length; index++) {
    const argument = argv[index];
    if (argument === "--client-root" || argument === "--out") {
      const value = argv[++index];
      if (!value || value.startsWith("--")) throw new Error(`${argument} requires a path`);
      options[argument === "--client-root" ? "clientRoot" : "out"] = path.resolve(value);
    } else if (argument === "--force") options.force = true;
    else if (argument === "--help" || argument === "-h") options.help = true;
    else throw new Error(`Unknown argument: ${argument}`);
  }
  if (!options.help && !options.clientRoot) throw new Error("--client-root is required");
  return options;
}

export function resolveDonorPython({
  platform = process.platform, env = process.env, probe = spawnSync,
}: { platform?: NodeJS.Platform; env?: NodeJS.ProcessEnv; probe?: typeof spawnSync } = {}) {
  if (platform !== "win32") throw new Error("The exact donor native loaders require Windows CPython 3.12 x64.");
  const environment = Object.fromEntries(Object.entries(env).filter(([key]) => !/^PYTHON/i.test(key)));
  const requested = String(env.EVEJS_FRONTIER_PYTHON312 || "").trim();
  const candidates = requested ? [{ command: requested, args: [] as string[] }] : [
    { command: path.join(REPO_ROOT, "_local/frontier-python312/Scripts/python.exe"), args: [] as string[] },
    { command: "py.exe", args: ["-3.12"] },
    { command: "python3.12.exe", args: [] as string[] },
    { command: "python.exe", args: [] as string[] },
  ];
  const failures: string[] = [];
  for (const candidate of candidates) {
    const args = [...candidate.args, "-I", "-B"];
    const result = probe(candidate.command, [...args, "-c", PROBE], { encoding: "utf8", env: environment });
    if (!result.error && result.status === 0 && String(result.stdout).trim() === MARKER) {
      return { command: candidate.command, args, env: environment };
    }
    failures.push(`${candidate.command}: ${result.error?.message || String(result.stderr || result.stdout || `exit ${result.status}`).trim()}`);
  }
  throw new Error(`No isolated Windows CPython 3.12 x64 found. Set EVEJS_FRONTIER_PYTHON312.\n${failures.join("\n")}`);
}

export function main(argv = process.argv.slice(2)): void {
  const options = parseArgs(argv);
  if (options.help) { console.log(usage()); return; }
  const python = resolveDonorPython();
  const args = [...python.args, path.join(SCRIPT_DIR, "import_frontier_donor_3551616.py"),
    "--client-root", options.clientRoot, "--out", options.out, ...(options.force ? ["--force"] : [])];
  const result = spawnSync(python.command, args, { env: python.env, stdio: "inherit" });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`Donor import failed (${result.signal || result.status}).`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { main(); } catch (error) { console.error(`[frontier-donor] ${error.message}`); process.exitCode = 1; }
}
