import { supportsAssemblyMapChannels } from "../map/assemblyMapContext";
import { getAssemblyRelocationState } from "./smartAssemblyRelocationState";

const { createTableRepository } = require("../../gameStore/tableRepository");
const TABLE = "smartAssemblyMapDestructions";
const RETENTION_MS = 7 * 24 * 60 * 60 * 1000;
const MAX_PER_CHARACTER = 256;
let repository: ReturnType<typeof createTableRepository>;

type Position = { x: number; y: number; z: number };
type MapDestruction = {
  itemID: number;
  ownerID: number;
  typeID: number;
  solarSystemID: number;
  name: string;
  position?: Position;
  destroyedAtMs: number;
};

function getRepository() {
  return repository ??= createTableRepository("service:frontier", { strict: true });
}

function readRecent(characterID: number, nowMs: number): MapDestruction[] {
  const rows = getRepository().read(TABLE, `/${characterID}`).data;
  return Array.isArray(rows)
    ? rows.filter(row => row?.ownerID === characterID && Number.isFinite(row.destroyedAtMs) &&
      row.destroyedAtMs <= nowMs && row.destroyedAtMs > nowMs - RETENTION_MS)
    : [];
}

export function listPersonalAssemblyDestructions(characterID: number, systemID: number, nowMs: number): MapDestruction[] {
  return readRecent(characterID, nowMs).filter(row => row.solarSystemID === systemID);
}

export function isAssemblyMapDestructionCandidate(item): boolean {
  if (!supportsAssemblyMapChannels(undefined) || item?.categoryID !== 22 || item.flagID !== 0 ||
      item.spaceState?.systemID !== item.locationID ||
      ![item.itemID, item.ownerID, item.locationID, item.typeID].every(id => Number.isSafeInteger(id) && id > 0)) {
    return false;
  }
  const deployment = require("./deploymentRuntime");
  const state = deployment.readConstructionState(item);
  return Boolean(state && state.constructionKind !== "creation-ship" && state.assemblyTypeID === item.typeID &&
    state.ownerID === item.ownerID && state.solarSystemID === item.locationID &&
    (state.assemblyStatus === deployment.ASSEMBLY_STATUS_OFFLINE || state.assemblyStatus === deployment.ASSEMBLY_STATUS_ONLINE ||
      (state.assemblyStatus !== deployment.ASSEMBLY_STATUS_UNDER_CONSTRUCTION && state.completedAtMs > 0)) &&
    deployment.getBuildDefinition(item.typeID));
}

function copyPosition(position: Position | undefined): Position | undefined {
  if (position && [position.x, position.y, position.z].every(Number.isFinite)) {
    return { x: position.x, y: position.y, z: position.z };
  }
}

export function prepareAssemblyMapDestruction(item, scenePosition?: Position) {
  if (!isAssemblyMapDestructionCandidate(item)) return null;
  const nowMs = Date.now();
  const relocation = getAssemblyRelocationState(item);
  const position = relocation.phase === "unanchored" || relocation.phase === "anchoring"
    ? copyPosition(relocation.lastAnchoredPosition)
    : copyPosition(scenePosition) ?? copyPosition(item.spaceState?.position);
  const row: MapDestruction = {
    itemID: item.itemID,
    ownerID: item.ownerID,
    typeID: item.typeID,
    solarSystemID: item.locationID,
    name: typeof item.itemName === "string" ? item.itemName.slice(0, 128) : "",
    ...(position ? { position } : {}),
    destroyedAtMs: nowMs,
  };
  const previous = readRecent(item.ownerID, nowMs).filter(entry => entry.itemID !== item.itemID);
  return getRepository().prepareAtomicRowWrite(TABLE, item.ownerID, [row, ...previous].slice(0, MAX_PER_CHARACTER));
}
