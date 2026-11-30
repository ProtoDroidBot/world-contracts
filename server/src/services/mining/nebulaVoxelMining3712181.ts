import { createHash } from "node:crypto";
import { readFileSync, realpathSync } from "node:fs";
import path from "node:path";
import { hasServerBuildFeature } from "../../config/clientBuildProfiles";

const BUILD = 3712181;
const DONOR = 2703993;
const ORE_TYPE_IDS = [78424, 78425];
const CANDIDATE_BASE = path.resolve(__dirname, "../../../../_local/nebula-content-conversion");
const OPT_IN = "EVEJS_NEBULA_3712181_VOXEL_MINING";

type NebulaVoxelStage = { worldRevision: string; mineralUnitVolumes: Readonly<Record<number, number>> };
let lastVerified: { key: string; stage: NebulaVoxelStage } | undefined;

function readJSON(file: string) {
  return JSON.parse(readFileSync(file, "utf8"));
}

function hash(file: string) {
  return createHash("sha256").update(readFileSync(file)).digest("hex");
}

function invalid(reason: string): never {
  throw new Error(`Invalid Nebula 3712181 voxel candidate (${reason})`);
}

export function getNebulaStage1VoxelMiningStage(config = require("../../config")): NebulaVoxelStage | null {
  if (Number(config.clientBuild) !== BUILD || process.env[OPT_IN] !== "1") return null;
  if (config.clientCompatibilityProfile !== "frontier") invalid("requires the Frontier 3712181 profile");

  const dataPath = process.env.EVEJS_GAMESTORE_DATA_DIR;
  const overlayPath = process.env.EVEJS_NEBULA_3712181_RECIPE_OVERLAY;
  const configPath = process.env.EVEJS_CONFIG_DIR;
  if (!dataPath || !overlayPath || !configPath) invalid("requires the isolated launcher paths");
  const key = JSON.stringify([dataPath, overlayPath, configPath]);
  if (key === lastVerified?.key) return lastVerified.stage;

  const data = realpathSync(dataPath);
  const store = path.dirname(data);
  const candidate = path.dirname(store);
  const relative = path.relative(realpathSync(CANDIDATE_BASE), candidate);
  const overlay = path.join(store, "nebula-recipe-overlay.json");
  if (!relative || relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative) ||
      path.basename(data) !== "data" || path.basename(store) !== "store" ||
      realpathSync(configPath) !== candidate || realpathSync(overlayPath) !== overlay) {
    invalid("store, config and overlay must belong to the isolated candidate");
  }

  const manifestPath = path.join(store, "manifest.json");
  const manifest = readJSON(manifestPath);
  const content = manifest.nebulaContent;
  const mining = content?.voxelMining;
  if (manifest.build !== BUILD || manifest.profile !== "frontier" || content?.candidate !== true ||
      content.sourceBuild !== DONOR || content.targetBuild !== BUILD || content.recipeOverlayVersion !== 3 ||
      typeof manifest.outputDataDir !== "string" || realpathSync(manifest.outputDataDir) !== data ||
      mining?.version !== 1 || JSON.stringify(mining.oreTypeIDs) !== JSON.stringify(ORE_TYPE_IDS)) {
    invalid("missing reviewed Stage 1 voxel store receipt");
  }

  const stage = path.join(candidate, "stage", String(BUILD));
  if (realpathSync(stage) !== stage) invalid("client stage must belong to the isolated candidate");
  const marker = readJSON(path.join(stage, ".evejs-frontier-stage.json"));
  if (marker.build !== BUILD || marker.resFiles?.mode !== "copy" ||
      marker.nebulaContent3712181?.sourceBuild !== DONOR ||
      marker.nebulaContent3712181.recipeOverlaySha256 !== hash(overlay) ||
      marker.nebulaContent3712181.itemEvidenceSha256 !== hash(path.join(store, "nebula-item-evidence.json")) ||
      marker.currentHashes?.["code.ccp"] !== hash(path.join(stage, "code.ccp"))) {
    invalid("client stage and isolated store receipts differ");
  }

  const itemTypes = path.join(data, "itemTypes", "data.json");
  const overlayReceipt = readJSON(overlay);
  const beltsHash = hash(path.join(data, "asteroidBelts", "data.json"));
  if (overlayReceipt.format !== "evejs-nebula-3712181-recipe-overlay-v3" || overlayReceipt.sourceBuild !== DONOR ||
      overlayReceipt.targetBuild !== BUILD || overlayReceipt.storeManifestSHA256 !== hash(manifestPath) ||
      overlayReceipt.itemTypesSHA256 !== hash(itemTypes) || mining.asteroidBeltsSHA256 !== beltsHash) {
    invalid("store, item or asteroid fingerprint differs");
  }

  const { types } = readJSON(itemTypes);
  const mineralUnitVolumes: Record<number, number> = {};
  for (const typeID of ORE_TYPE_IDS) {
    const matches = types.filter(item => item.typeID === typeID);
    const [item] = matches;
    if (matches.length !== 1 || item.categoryID !== 4 || item.groupID !== 18 || !item.published ||
        !Number.isFinite(item.volume) || item.volume <= 0) invalid(`missing published mineral ${typeID}`);
    mineralUnitVolumes[typeID] = item.volume;
  }
  const verified = Object.freeze({ worldRevision: `frontier-3712181/nebula-stage1/voxel-v1/${beltsHash}`,
    mineralUnitVolumes: Object.freeze(mineralUnitVolumes) });
  lastVerified = { key, stage: verified };
  return verified;
}

export function isNebulaStage1VoxelMiningEnabled(config = require("../../config")): boolean {
  return config.miningEnabled === true && config.voxelMiningEnabled === true && Boolean(getNebulaStage1VoxelMiningStage(config));
}

export function isVoxelMiningEnabled(config = require("../../config")): boolean {
  return (config.miningEnabled === true && config.voxelMiningEnabled === true &&
    hasServerBuildFeature(config.clientBuild, "voxelMining")) || isNebulaStage1VoxelMiningEnabled(config);
}
