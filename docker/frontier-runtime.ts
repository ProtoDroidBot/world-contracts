import { createHash } from "node:crypto";
import fs = require("node:fs");
import path = require("node:path");
import { readSyncedSuiWorldConfig } from "../server/src/services/frontier/suiCharacterProvisioning";

async function prepareFrontierRuntime(): Promise<void> {
  const build = Number(process.env.EVEJS_CLIENT_BUILD);
  if (![3712181, 3767371].includes(build) || process.env.EVEJS_CLIENT_BUILD_PROFILE !== `frontier-${build}`) {
    throw new Error("Select a supported exact Frontier Docker build and its matching profile");
  }
  const world = readSyncedSuiWorldConfig();
  if (world?.build !== build) {
    throw new Error(`A synchronized Frontier ${build} Sui world is required`);
  }
  const { probeSuiRpcChainId } = await import("../tools/frontier-host/server.mjs");
  const chainId = await probeSuiRpcChainId(process.env.EVEJS_SUI_RPC_URL);
  if (chainId !== world.chainId) {
    throw new Error("The synchronized Frontier world does not match the running Sui chain");
  }

  const storeRoot = path.dirname(process.env.EVEJS_GAMESTORE_DATA_DIR);
  const initialized = fs.existsSync(storeRoot);
  const source = initialized ? storeRoot : process.env.EVEJS_FRONTIER_SEED_ROOT;
  const manifest = JSON.parse(fs.readFileSync(path.join(source, "manifest.json"), "utf8"));
  const composition = manifest.canonicalWorld;
  if (manifest.profile !== "frontier" || manifest.build !== build ||
      composition?.sourceProfile !== `3551616-fsd-for-${build}-v1` ||
      composition.sourceBuild !== 3551616 || composition.targetBuild !== build) {
    throw new Error(`Expected a Frontier ${build} game store generated from the 3551616 world composition`);
  }

  const hash = createHash("sha256");
  for await (const chunk of fs.createReadStream(process.env.EVEJS_EXPLORATION_WORLD_PATH)) {
    hash.update(chunk);
  }
  if (hash.digest("hex") !== composition.worldSHA256) {
    throw new Error("The Frontier game store and exploration world fingerprints do not match");
  }
  fs.accessSync(path.join(source, "data", "itemTypes", "data.json"), fs.constants.R_OK);
  fs.accessSync(path.join(process.env.EVEJS_STATIC_JSONL_ROOT, "_sde.jsonl"), fs.constants.R_OK);
  fs.accessSync(process.env.EVEJS_FRONTIER_CONTRACT_INDEX, fs.constants.R_OK);
  if (build === 3767371) {
    const contracts = JSON.parse(fs.readFileSync(process.env.EVEJS_FRONTIER_CONTRACT_INDEX, "utf8"));
    if (contracts.format !== "evejs-frontier-contract-index-v1" || contracts.build !== build) {
      throw new Error(`Expected a contract index for Frontier ${build}`);
    }
  }

  if (!initialized) {
    const staging = fs.mkdtempSync(path.join(path.dirname(storeRoot), ".frontier-seed-"));
    try {
      fs.copyFileSync(path.join(source, "manifest.json"), path.join(staging, "manifest.json"));
      for (const directory of ["data", "assets"]) {
        fs.cpSync(path.join(source, directory), path.join(staging, directory), { recursive: true });
      }
      fs.renameSync(staging, storeRoot);
    } finally {
      fs.rmSync(staging, { recursive: true, force: true });
    }
  }
  console.log(`[evejs-frontier-docker] Verified Frontier ${manifest.build} data and the synchronized Sui chain.`);
}

prepareFrontierRuntime().catch(error => {
  console.error(`[evejs-frontier-docker] ${error.message}`);
  process.exitCode = 1;
});
