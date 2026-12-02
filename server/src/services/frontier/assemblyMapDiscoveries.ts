import { getAssemblyMapViewer, getAssemblyMapWorld, supportsAssemblyMapChannels } from "../map/assemblyMapContext";
import type { AssemblyMapViewer } from "../map/assemblyMapContext";
import type { AssemblyMapAsset, AssemblyMapLink } from "./assemblyMapProjection";
import { NETWORK_NODE_TYPE_ID } from "./networkNodeEnergyConfig";
import { isSlingshotGateType } from "./suiGateSync";

const path = require("node:path");
const log = require("../../utils/logger");
const characterState = require("../character/characterState");
const { resolveStoreRoot } = require("../../gameStore/storeRoot");
const { createFileKnowledgeStore } = require("./explorationRuntime");
const { isNpcCharacterID } = require("../_shared/npcIdentityConstants");

type ObservedAsset = AssemblyMapAsset & { lastObservedAtMs: number; ownerCategory: "player" | "npc" | "unknown" };
type ObservedLink = AssemblyMapLink & { lastObservedAtMs: number };
type Observation = { asset: ObservedAsset; catapult?: ObservedLink | null; reportedDestination?: number };
type DiscoveryState = { revision: number; rows: Record<string, Observation> };

type DiscoveryStore = {
  read(key: string): DiscoveryState | null;
  write(key: string, state: DiscoveryState): void;
};

const sessionEncounters = new WeakMap<object, { scope: string; systemID: number; encountered: Set<number> }>();

export function createAssemblyMapDiscoveryHistory(store: DiscoveryStore) {
  function key(viewer: AssemblyMapViewer) {
    return `${viewer.userID}-${viewer.characterID}`;
  }

  function record(viewer: AssemblyMapViewer, observations: readonly Observation[]) {
    if (observations.length === 0) return;
    const state = store.read(key(viewer)) || { revision: 0, rows: {} };
    const rows = { ...state.rows };
    let changed = false;
    for (const observation of observations) {
      const { asset, catapult, reportedDestination } = observation;
      const previous = rows[asset.itemID];
      if (previous && previous.asset.lastObservedAtMs >= asset.lastObservedAtMs) continue;
      const previousRoute = previous?.catapult;
      const retained = previousRoute && previous.asset.systemID === asset.systemID &&
        previous.asset.typeID === asset.typeID &&
        (reportedDestination === undefined || previousRoute.destinationSystemID === reportedDestination)
        ? previousRoute : null;
      rows[asset.itemID] = { asset, catapult: catapult === undefined ? retained : catapult };
      changed = true;
    }
    if (changed) store.write(key(viewer), { revision: state.revision + 1, rows });
  }

  function project(viewer: AssemblyMapViewer, systemID: number | null,
                   canDisplaySystem: (id: number) => boolean, hasLiveAccess: (itemID: number) => boolean) {
    const state = store.read(key(viewer));
    const assets: ObservedAsset[] = [];
    const links: ObservedLink[] = [];
    for (const { asset, catapult } of Object.values(state?.rows || {})) {
      if ((systemID !== null && asset.systemID !== systemID) || !canDisplaySystem(asset.systemID) || hasLiveAccess(asset.itemID)) continue;
      assets.push(asset);
      if (!catapult) continue;
      links.push(canDisplaySystem(catapult.destinationSystemID) ? catapult : {
        ...catapult, destinationSystemID: null, destinationItemID: null, status: "unknown",
      });
    }
    return { assets, links };
  }

  return { record, project };
}

export function getAssemblyMapDiscoveryHistory(worldKey: string) {
  const directory = path.join(resolveStoreRoot(), "assembly-map-discoveries", worldKey);
  return createAssemblyMapDiscoveryHistory(createFileKnowledgeStore(directory));
}

function presentedCrData(updates: readonly any[]) {
  const records = new Map<number, any>();
  for (const update of updates) {
    const [action, args] = update.payload || [];
    if (action === "AddBalls2") {
      for (const batch of args) {
        for (const [itemID, dictionary] of batch[1]?.items ?? []) records.set(Number(itemID), dictionary);
      }
    } else if (action === "SetState") {
      const crData = args[0]?.args?.entries?.find(([name]) => name === "crdata")?.[1];
      for (const [itemID, dictionary] of crData?.entries ?? []) records.set(Number(itemID), dictionary);
    }
  }
  return records;
}

function readPresentedAssembly(scene, session, entity, dictionary, nowMs: number): Observation | null {
  if (dictionary?.type !== "dict" || entity.systemID !== scene.systemID || scene.dynamicEntities.get(entity.itemID) !== entity ||
      !Number.isSafeInteger(entity.itemID) || entity.itemID <= 0) return null;
  const presentation = Object.fromEntries(dictionary.entries);
  if (![1, 2].includes(presentation.assembly_status)) return null;
  const typeID = presentation.typeID;
  const ownerID = presentation.ownerID;
  if (!Number.isSafeInteger(typeID) || typeID <= 0 || !Number.isSafeInteger(ownerID) || ownerID <= 0 ||
      ownerID === session.characterID || ownerID === session.charid) return null;

  const category = typeID === NETWORK_NODE_TYPE_ID ? "node" : "assembly";
  const name = typeof presentation.name === "string" && presentation.name ? presentation.name :
    category === "node" ? "Network Node" : "Smart Assembly";
  const ownerCategory = isNpcCharacterID(ownerID) ? "npc" :
    characterState.peekCharacterRecord(ownerID)?.accountId > 0 ? "player" : "unknown";
  const position = entity.position;
  const anchored = entity.assemblyRelocationSuspended !== true && entity.mode === "STOP";
  const asset: ObservedAsset = {
    itemID: entity.itemID, typeID, systemID: scene.systemID, category, name, ownerCategory,
    status: anchored && presentation.assembly_status === 1 ? "offline" :
      anchored && presentation.assembly_status === 2 && presentation.component_activate?.items?.[0] === true ? "online" : "unknown",
    position: anchored && position && [position.x, position.y, position.z].every(Number.isFinite)
      ? { x: position.x, y: position.y, z: position.z } : null,
    lastObservedAtMs: nowMs,
  };
  if (!isSlingshotGateType(typeID)) return { asset };
  const target = presentation.targetSolarsystemID;
  if (target === null) return { asset, catapult: null };
  if (!Number.isSafeInteger(target) || target <= 0) return { asset };
  if (!anchored || presentation.activationState !== 2) return { asset, reportedDestination: target };
  return { asset, catapult: {
    id: `catapult:${asset.itemID}`, kind: "catapult", sourceItemID: asset.itemID, sourceSystemID: asset.systemID,
    destinationItemID: null, destinationSystemID: target, status: "active", lastObservedAtMs: nowMs,
  } };
}

/** Prepare the fields from entities selected by Destiny, then persist only after acquisition is accepted. */
export function prepareAssemblyMapDiscoveryAcquisition(scene, session, entities: readonly any[], updates: readonly any[], initial = false) {
  if (!supportsAssemblyMapChannels(session) || !session?._space || !session.socket || session.socket.destroyed) return null;
  const generation = session._space;
  if (generation.observerKind === "structure" || generation.systemID !== scene.systemID ||
      scene.sessions.get(session.clientID) !== session) return null;
  try {
    const nowMs = Date.now();
    const candidates = entities.filter(entity => entity?.kind === "deployable" && entity.categoryID === 22 &&
      entity.persistSpaceState === true && entity.expiresAtMs == null);
    const presentations = candidates.length ? presentedCrData(updates) : null;
    const batch = candidates.flatMap(entity => {
      const snapshot = readPresentedAssembly(scene, session, entity, presentations.get(entity.itemID), nowMs);
      return snapshot ? [{ entity, snapshot }] : [];
    });
    if (!initial && batch.length === 0) return null;
    return () => {
      if (session._space !== generation || session.socket.destroyed || scene.sessions.get(session.clientID) !== session) return;
      try {
        const viewer = getAssemblyMapViewer(session);
        if (!viewer) return;
        const world = getAssemblyMapWorld();
        if (!world.canDisplaySystem(scene.systemID)) return;
        const scope = `${world.key}:${viewer.userID}:${viewer.characterID}`;
        const previous = sessionEncounters.get(session);
        const current = previous?.scope === scope && previous.systemID === scene.systemID ? previous :
          { scope, systemID: scene.systemID, encountered: new Set<number>() };
        const accepted = batch.filter(({ entity }) => generation.visibleDynamicEntityIDs?.has(entity.itemID) &&
          scene.dynamicEntities.get(entity.itemID) === entity && (!initial || !current.encountered.has(entity.itemID)));
        getAssemblyMapDiscoveryHistory(world.key).record(viewer, accepted.map(({ snapshot }) => snapshot));
        for (const { entity } of accepted) current.encountered.add(entity.itemID);
        sessionEncounters.set(session, current);
      } catch (error) {
        log.warn(`[AssemblyMap] Could not save accepted observations: ${error.message}`);
      }
    };
  } catch (error) {
    log.warn(`[AssemblyMap] Could not prepare observations: ${error.message}`);
    return null;
  }
}
