#!/usr/bin/env node
"use strict";

const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { spawn } = require("node:child_process");
const net = require("node:net");
const ROOT = path.resolve(__dirname, "../..");
const FORMAT = "evejs-3693609-runtime-v1";
const MARKER = ".evejs-3693609-runtime.json";
const PROFILE = "3551616-fsd-for-3693609-v1";

function digest(file) {
  const hash = crypto.createHash("sha256"), buffer = Buffer.allocUnsafe(1048576);
  const fd = fs.openSync(file, "r");
  try { let count; while ((count = fs.readSync(fd, buffer, 0, buffer.length, null))) hash.update(buffer.subarray(0, count)); }
  finally { fs.closeSync(fd); }
  return hash.digest("hex");
}
function json(file) { return JSON.parse(fs.readFileSync(file, "utf8")); }
function write(file, value) { fs.writeFileSync(file, JSON.stringify(value, null, 2) + "\n", { flag: "wx", mode: 0o600 }); }
function noRedirects(file) {
  for (let current = path.resolve(file);; current = path.dirname(current)) {
    if (fs.existsSync(current) && fs.lstatSync(current).isSymbolicLink()) throw new Error(`Redirected runtime path: ${current}`);
    if (current === path.dirname(current)) break;
  }
}
function physical(file) {
  noRedirects(file);
  let current = path.resolve(file); const tail = [];
  while (!fs.existsSync(current)) { tail.unshift(path.basename(current)); const parent = path.dirname(current); if (parent === current) break; current = parent; }
  return path.resolve(fs.realpathSync(current), ...tail);
}
function inside(file, parent) { const relative = path.relative(physical(parent), physical(file)); return relative === "" || (!relative.startsWith(".." + path.sep) && relative !== ".." && !path.isAbsolute(relative)); }
function overlaps(a, b) { return inside(a, b) || inside(b, a); }
function files(directory, prefix = "") {
  const result = [];
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const relative = path.join(prefix, entry.name), file = path.join(directory, entry.name);
    if (entry.isSymbolicLink()) throw new Error(`Redirected runtime input: ${file}`);
    if (entry.isDirectory()) result.push(...files(file, relative));
    else if (entry.isFile()) result.push(relative);
    else throw new Error(`Non-file runtime input: ${file}`);
  }
  return result.sort();
}

function selectCandidate(worldPath, generatedRoot, loadWorld = raw => require(path.join(ROOT, "server/src/services/frontier/explorationWorld")).createExplorationWorld(raw)) {
  worldPath = physical(worldPath); generatedRoot = physical(generatedRoot);
  const raw = json(worldPath), world = loadWorld(raw), generatedPath = path.join(generatedRoot, "manifest.json"), generated = json(generatedPath);
  if (raw.targetBuild !== 3693609 || world.sourceProfile !== PROFILE || !world.canonicalSource || world.contentProfile) throw new Error("Exact 3551616 FSD world for 3693609 without a landscape overlay required");
  const source = generated.canonicalWorld, catalog = generated.targetCatalog;
  if (generated.profile !== "frontier" || generated.build !== 3693609 || source?.sourceProfile !== PROFILE || source.sourceBuild !== 3551616 || source.targetBuild !== 3693609 ||
      source.baseRevision !== world.baseRevision || source.worldSHA256 !== digest(worldPath) || catalog?.build !== 3693609 || !/^[a-f0-9]{64}$/.test(catalog.manifestSHA256 || "") ||
      catalog.manifestSHA256 !== raw.source?.targetCatalogProof?.manifestSHA256 || catalog.archiveSHA256 !== raw.source?.targetCatalogProof?.archiveSHA256) throw new Error("Generated catalog/world identity mismatch");
  const inputData = path.join(generatedRoot, "data"), inputFiles = files(inputData), attested = generated.dataFiles || {};
  if (!inputFiles.length || inputFiles.length !== Object.keys(attested).length || fs.existsSync(path.join(generatedRoot, "gamestore.sqlite"))) throw new Error("Incomplete or mutable generated baseline");
  for (const relative of inputFiles) {
    const name = relative.split(path.sep).join("/"), file = path.join(inputData, relative), meta = attested[name];
    if (!name.endsWith(".json") || !meta || meta.bytes !== fs.statSync(file).size || meta.sha256 !== digest(file)) throw new Error(`Generated table receipt mismatch: ${name}`);
  }
  const asset = generated.assets?.collisionBundle;
  if (!asset || asset.path !== "assets/collision/bundle.collision") throw new Error("Missing target collision asset");
  const assetPath = physical(path.join(generatedRoot, asset.path));
  if (asset.bytes !== fs.statSync(assetPath).size || asset.sha256 !== digest(assetPath)) throw new Error("Target collision asset receipt mismatch");
  return { targetBuild: 3693609, sourceBuild: 3551616, sourceProfile: PROFILE, baseRevision: world.baseRevision, worldRevision: world.revision,
    worldPath, worldSHA256: digest(worldPath), generatedRoot, generatedManifestSHA256: digest(generatedPath), catalogManifestSHA256: catalog.manifestSHA256,
    counts: { regions: world.regions.size, constellations: world.constellations.size, systems: world.systems.size, stations: world.stations.size }, dataFiles: attested, assets: { collisionBundle: asset } };
}

function prepareRuntime(selection, runtimeRoot) {
  runtimeRoot = physical(runtimeRoot);
  const protectedRoots = [path.join(ROOT, "server/src/gameStore"), path.join(ROOT, "_local/gameStore"), path.join(ROOT, "_local/frontier-runtime"),
    path.join(ROOT, "clientbuilds"), path.join(ROOT, "_local/frontier-imports"), path.join(ROOT, "_local/frontier-catalogs"), path.join(ROOT, "_local/frontier-client-stage"),
    path.join(ROOT, "_local/frontier-runtime-data"), path.join(ROOT, "_local/frontier-contracts"), path.join(ROOT, "_local/frontier-evidence"), path.dirname(selection.worldPath), selection.generatedRoot,
    process.env.EVEJS_GAMESTORE_DATA_DIR && path.dirname(process.env.EVEJS_GAMESTORE_DATA_DIR)].filter(Boolean);
  if (protectedRoots.some(source => overlaps(runtimeRoot, source)) || inside(selection.worldPath, runtimeRoot)) throw new Error("Runtime overlaps protected inputs or an existing store");
  for (const key of ["worldRevision", "baseRevision", "worldSHA256", "generatedManifestSHA256", "catalogManifestSHA256"]) if (!/^[a-f0-9]{64}$/.test(selection[key] || "")) throw new Error(`Invalid candidate ${key}`);
  if (selection.targetBuild !== 3693609 || selection.sourceBuild !== 3551616 || selection.sourceProfile !== PROFILE) throw new Error("Invalid candidate identity");
  const binding = { format: FORMAT, ...selection, runtimeRoot, gameStoreRoot: path.join(runtimeRoot, "gameStore"), dataDir: path.join(runtimeRoot, "gameStore/data"), configDir: path.join(runtimeRoot, "config") };
  const marker = path.join(runtimeRoot, MARKER);
  if (fs.existsSync(runtimeRoot)) {
    files(runtimeRoot);
    if (!fs.existsSync(marker) || JSON.stringify(json(marker)) !== JSON.stringify(binding)) throw new Error("Existing runtime has a different owner or revision");
    for (const asset of Object.values<any>(binding.assets)) {
      const file = path.join(binding.gameStoreRoot, asset.path);
      if (asset.bytes !== fs.statSync(file).size || asset.sha256 !== digest(file)) throw new Error("Runtime collision asset changed");
    }
    return binding;
  }
  const work = `${runtimeRoot}.initializing-${crypto.randomUUID()}`;
  noRedirects(work);
  try {
    fs.mkdirSync(path.join(work, "gameStore/data"), { recursive: true });
    fs.mkdirSync(path.join(work, "config"));
    for (const relative of Object.keys(selection.dataFiles)) {
      const source = path.join(selection.generatedRoot, "data", relative), destination = path.join(work, "gameStore/data", relative);
      fs.mkdirSync(path.dirname(destination), { recursive: true }); fs.copyFileSync(source, destination, fs.constants.COPYFILE_EXCL);
      if (digest(destination) !== selection.dataFiles[relative].sha256) throw new Error(`Runtime copy differs: ${relative}`);
    }
    for (const asset of Object.values<any>(selection.assets)) {
      const source = physical(path.join(selection.generatedRoot, asset.path)), destination = path.join(work, "gameStore", asset.path);
      fs.mkdirSync(path.dirname(destination), { recursive: true }); fs.copyFileSync(source, destination, fs.constants.COPYFILE_EXCL);
      if (asset.bytes !== fs.statSync(destination).size || asset.sha256 !== digest(destination)) throw new Error("Runtime collision copy differs");
    }
    write(path.join(work, "config/evejs.config.json"), { clientBuildProfile: "frontier-3693609" });
    fs.copyFileSync(path.join(selection.generatedRoot, "manifest.json"), path.join(work, "gameStore/manifest.json"));
    if (digest(path.join(work, "gameStore/manifest.json")) !== selection.generatedManifestSHA256) throw new Error("Generated manifest changed during runtime preparation");
    write(path.join(work, MARKER), binding);
    fs.mkdirSync(path.dirname(runtimeRoot), { recursive: true }); fs.renameSync(work, runtimeRoot);
  } finally { if (fs.existsSync(work)) fs.rmSync(work, { recursive: true }); }
  return binding;
}

function environment(binding, port = 28600, inherited = process.env): NodeJS.ProcessEnv {
  if (!Number.isInteger(port) || port < 1024 || port > 65529) throw new Error("Port base must be 1024..65529");
  const clean = Object.fromEntries(Object.entries(inherited).filter(([key]) => !/^EVEJS_/i.test(key)));
  return { ...clean, EVEJS_GAMESTORE_DATA_DIR: binding.dataDir, EVEJS_CONFIG_DIR: binding.configDir,
    EVEJS_EXPLORATION_WORLD_PATH: binding.worldPath, EVEJS_LANDSCAPE_CONTENT_PATH: "", EVEJS_TEMPORARY_LANDSCAPE_PATH: "",
    EVEJS_3693609_RUNTIME_MARKER: path.join(binding.runtimeRoot, MARKER),
    EVEJS_RUNTIME_CERT_DIR: path.join(binding.runtimeRoot, "certs"), EVEJS_LOG_DIR: path.join(binding.runtimeRoot, "logs"), EVEJS_CHAT_DATA_ROOT: path.join(binding.runtimeRoot, "chat"),
    EVEJS_CLIENT_BUILD_PROFILE: "frontier-3693609", EVEJS_CLIENT_COMPATIBILITY_PROFILE: "frontier", EVEJS_CLIENT_BUILD: "3693609", EVEJS_CLIENT_VERSION: "20.04", EVEJS_EVE_BIRTHDAY: "170472", EVEJS_MACHO_VERSION: "489",
    EVEJS_FRONTIER_CONTRACT_INDEX: path.join(ROOT, "_local/frontier-contracts/3693609/frontier-contract-index.json"),
    EVEJS_COLLISION_BUNDLE_REQUIRED: "1",
    EVEJS_PROJECT_CODENAME: "cycle-7", EVEJS_PROJECT_REGION: "ccp", EVEJS_PROJECT_VERSION: "V20.04@ccp",
    EVEJS_GAME_SERVER_BIND_HOST: "127.0.0.1", EVEJS_GAME_SERVER_HOST: "127.0.0.1", EVEJS_SERVER_PORT: String(port),
    EVEJS_IMAGE_SERVER_BIND_HOST: "127.0.0.1", EVEJS_IMAGE_SERVER_URL: `http://127.0.0.1:${port + 1}/`,
    EVEJS_MICROSERVICES_BIND_HOST: "127.0.0.1", EVEJS_MICROSERVICES_REDIRECT_URL: `http://127.0.0.1:${port + 2}/`, EVEJS_MICROSERVICES_PUBLIC_BASE_URL: `http://127.0.0.1:${port + 2}/`,
    EVEJS_REDSHIFT_MONITOR_HOST: "127.0.0.1", EVEJS_REDSHIFT_MONITOR_PORT: String(port + 4),
    EVEJS_XMPP_SERVER_BIND_HOST: "127.0.0.1", EVEJS_XMPP_CONNECT_HOST: "127.0.0.1", EVEJS_XMPP_SERVER_PORT: String(port + 5), EVEJS_XMPP_DOMAIN: "3693609.frontier.localhost", EVEJS_XMPP_CONFERENCE_DOMAIN: "conference.3693609.frontier.localhost",
    EVEJS_PROXY_LOOPBACK_CDN_LISTEN_PORT: "0", EVEJS_PROXY_UNHANDLED_HOST_POLICY: "block", EVEJS_PROXY_GATEWAY_MODE: "local",
    EVEJS_SUI_ASSEMBLY_SYNC_ENABLED: "false", EVEJS_SUI_CHARACTER_PROVISIONING_ENABLED: "false", EVEJS_SUI_NPC_CHARACTER_PROVISIONING_ENABLED: "false", EVEJS_NPC_PILOT_IDENTITIES_ENABLED: "false",
    EVEJS_WORMHOLES_ENABLED: "false", EVEJS_MARKET_DAEMON_ENABLED: "false", EVEJS_SKIP_NPC_STARTUP: "1", EVEJS_MINING_NPC_STARTUP_ENABLED: "false", EVEJS_NPC_AUTHORED_STARTUP: "false", EVEJS_NPC_DEFAULT_CONCORD_STARTUP: "false",
    EVEJS_NEW_EDEN_SYSTEM_LOADING: "4", EVEJS_ASTEROID_BELT_STARTUP_RESET: "false", EVEJS_LOG_LEVEL: "0" };
}

async function unusedPorts(base) {
  const held = [];
  try { for (let port = base; port <= base + 5; port++) { const server = net.createServer(); await new Promise<void>((resolve, reject) => { server.once("error", reject); server.listen(port, "127.0.0.1", resolve); }); held.push(server); } }
  finally { await Promise.all(held.map(server => new Promise<void>(resolve => server.close(() => resolve())))); }
}

async function main(argv) {
  if (argv.length === 1 && ["--help", "-h"].includes(argv[0])) { console.log("Usage: npm run frontier:runtime-3693609 -- --mode prepare|validate|restart-check|smoke|serve [--world FILE] [--generated DIR] [--runtime-root DIR] [--port-base 28600] [--log-level 0|1|2]"); return; }
  const args = {} as Record<string, string>, allowed = new Set(["world", "generated", "runtime-root", "mode", "port-base", "log-level"]);
  for (let i = 0; i < argv.length; i += 2) { const name = argv[i].slice(2); if (!argv[i].startsWith("--") || !argv[i + 1] || !allowed.has(name) || Object.hasOwn(args, name)) throw new Error(`Invalid option ${argv[i]}`); args[name] = argv[i + 1]; }
  const candidate = path.join(ROOT, "_local/frontier-worlds/3551616-for-3693609/candidate"), mode = args.mode || "validate";
  if (!["prepare", "validate", "restart-check", "smoke", "serve"].includes(mode)) throw new Error("Invalid runtime mode");
  const selection = selectCandidate(args.world || path.join(candidate, "world.json"), args.generated || path.join(ROOT, "_local/frontier-runtime-data/3693609-3551616/generated"));
  // Short directory names stay within Windows path limits; the ownership
  // marker binds both complete hashes and rejects any prefix collision.
  const binding = prepareRuntime(selection, args["runtime-root"] || path.join(candidate, "../runtimes", `${selection.worldRevision.slice(0, 16)}-${selection.generatedManifestSHA256.slice(0, 16)}`));
  console.log(JSON.stringify({ mode, runtimeRoot: binding.runtimeRoot, worldRevision: binding.worldRevision, clientBuild: 3693609 }));
  if (mode === "prepare") return;
  const port = Number(args["port-base"] || 28600), env = environment(binding, port);
  if (args["log-level"] !== undefined) {
    if (!/^[012]$/.test(args["log-level"])) throw new Error("Log level must be 0, 1 or 2");
    env.EVEJS_LOG_LEVEL = args["log-level"];
  }
  env.EVEJS_3693609_RESTART_CHECK = mode === "restart-check" ? "1" : "";
  const lease = path.join(binding.runtimeRoot, ".process-lease.json"); write(lease, { pid: process.pid });
  let child = null, stopped = null;
  async function stop() { if (!child || child.exitCode !== null || child.signalCode !== null) return; if (["serve", "smoke"].includes(mode) && child.connected) child.send({ type: "evejs-3693609-stop" }); else child.kill("SIGTERM"); const timer = setTimeout(() => child.kill("SIGKILL"), 15000); timer.unref(); try { if (stopped) await stopped.catch(() => {}); } finally { clearTimeout(timer); } }
  const forward = () => { void stop(); };
  process.once("SIGINT", forward); process.once("SIGTERM", forward);
  try {
    if (["smoke", "serve"].includes(mode)) await unusedPorts(port);
    const worker = ["validate", "restart-check"].includes(mode) ? path.join(__dirname, "validate-3693609-runtime.js") : path.join(__dirname, "serve-3693609-runtime.js");
    const logPath = path.join(binding.runtimeRoot, `${mode}.log`), output = fs.openSync(logPath, "a", 0o600);
    child = spawn(process.execPath, ["--max-old-space-size=8192", "--enable-source-maps", worker], { cwd: ROOT, env, stdio: ["ignore", output, output, "ipc"], windowsHide: true }); fs.closeSync(output);
    stopped = new Promise<any>((resolve, reject) => { child.once("error", reject); child.once("exit", (code, signal) => resolve({ code, signal })); });
    if (mode === "smoke") {
      const report = await require("./validate-3693609-runtime").smokeRuntime({ binding, port, child });
      await stop(); const shutdown = await stopped;
      if (shutdown.code !== 0) throw new Error(`Runtime shutdown failed: ${shutdown.code ?? shutdown.signal}`);
      await unusedPorts(port);
      fs.writeFileSync(path.join(binding.runtimeRoot, "server-smoke-verification.json"), JSON.stringify({ ...report, shutdown, listenersClosed: true }, null, 2) + "\n");
    } else { const result = await stopped; if (result.code !== 0) throw new Error(`Candidate process exited ${result.code ?? result.signal}; see ${logPath}`); }
    console.log(`3693609 runtime ${mode} completed.`);
  } finally { await stop(); process.removeListener("SIGINT", forward); process.removeListener("SIGTERM", forward); fs.unlinkSync(lease); }
}

module.exports = { FORMAT, MARKER, PROFILE, digest, selectCandidate, prepareRuntime, environment, main };
if (require.main === module) main(process.argv.slice(2)).catch(error => { console.error(error.stack || error.message); process.exitCode = 1; });
