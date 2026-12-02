import { createHash } from "node:crypto";

const config = require("../../config");
const worldData = require("../../space/worldData");
const { resolveSessionCharacterID } = require("../_shared/sessionIdentity");
const characterState = require("../character/characterState");
const explorationWorld = require("../frontier/explorationWorld");

const SUPPORTED_BUILDS = new Set([3712181, 3767371]);
const staticWorldRevisions = new WeakMap<object, string>();

export type AssemblyMapViewer = { userID: number; characterID: number };

export function supportsAssemblyMapChannels(session: any) {
  const build = Number(config.clientBuild);
  return config.clientCompatibilityProfile === "frontier" && SUPPORTED_BUILDS.has(build) &&
    (session?.compatibilityProfile ?? "frontier") === "frontier" &&
    Number(session?.clientBuild ?? build) === build;
}

export function getAssemblyMapViewer(session: any): AssemblyMapViewer | null {
  if (!supportsAssemblyMapChannels(session) || session?._characterControlDisconnected === true) return null;
  const characterID = resolveSessionCharacterID(session);
  const userID = Number(session?.userid);
  if (!characterID || !Number.isSafeInteger(userID) || userID <= 0 ||
      Number(characterState.peekCharacterRecord(characterID)?.accountId) !== userID) return null;
  return { userID, characterID };
}

export function getAssemblyMapWorld() {
  const build = Number(config.clientBuild);
  if (process.env.EVEJS_EXPLORATION_WORLD_PATH) {
    const world = explorationWorld.getConfiguredExplorationWorld();
    return {
      key: `${build}-${world.revision}`,
      explorationRevision: world.revision as string,
      canDisplaySystem: (id: number) => world.systems.has(id),
    };
  }

  const world = worldData.ensureLoaded();
  if (!staticWorldRevisions.has(world)) {
    const revision = createHash("sha256").update(JSON.stringify(world.solarSystems)).digest("hex");
    staticWorldRevisions.set(world, revision);
  }
  return {
    key: `${build}-${staticWorldRevisions.get(world)}`,
    explorationRevision: null,
    canDisplaySystem: (id: number) => world.solarSystemsById.has(id),
  };
}
