import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { resolveDonorPython } from "./import-frontier-donor.mjs";

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(SCRIPT_DIR, "../..");

export function usage() {
  return ["Export exact Stillness catalogs with their matching Windows native loaders.",
    "Usage: node tools/frontier-static/export-frontier-catalogs.mjs --client-root <path> [options]",
    "  --client-root <path>  Target Stillness installation or its parent",
    "  --build <number>      3693609 (default), 3712181 or 3767371",
    "  --out <path>          Default: _local/frontier-catalogs/<build>",
    "  --force               Replace an owned target catalog snapshot",
    "  -h, --help            Show help",
    "Exports catalogs and raw source inputs; does not enable gameplay or activate a runtime."].join("\n");
}

export function parseArgs(args: string[]) {
  const result = { clientRoot: "", build: "3693609", out: "", force: false, help: false };
  const seen = new Set<string>();
  for (let index = 0; index < args.length; index++) {
    const flag = args[index];
    if (seen.has(flag)) throw new Error(`Duplicate option: ${flag}`);
    seen.add(flag);
    if (["--client-root", "--out"].includes(flag)) {
      const value = args[++index];
      if (!value || value.startsWith("--")) throw new Error(`${flag} requires a path`);
      result[flag === "--client-root" ? "clientRoot" : "out"] = path.resolve(value);
    } else if (flag === "--build") {
      const build = args[++index];
      if (!["3693609", "3712181", "3767371"].includes(build)) throw new Error("--build requires 3693609, 3712181 or 3767371");
      result.build = build;
    } else if (flag === "--force") result.force = true;
    else if (["--help", "-h"].includes(flag)) result.help = true;
    else throw new Error(`Unknown catalog option: ${flag}`);
  }
  if (!result.help && !result.clientRoot) throw new Error("--client-root is required");
  if (!result.out) result.out = path.join(ROOT, "_local/frontier-catalogs", result.build);
  return result;
}

export function main(args = process.argv.slice(2)) {
  const options = parseArgs(args);
  if (options.help) { console.log(usage()); return; }
  const python = resolveDonorPython();
  const result = spawnSync(python.command, [...python.args, path.join(SCRIPT_DIR, "export_frontier_catalogs_3693609.py"),
    "--client-root", options.clientRoot, "--build", options.build, "--out", options.out, ...(options.force ? ["--force"] : [])],
    { env: python.env, stdio: "inherit" });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`Target catalog export failed (${result.signal || result.status}).`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { main(); } catch (error) { console.error(`[frontier-catalogs] ${error.message}`); process.exitCode = 1; }
}
