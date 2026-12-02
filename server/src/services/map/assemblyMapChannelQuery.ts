import { createHash, createHmac, randomBytes, timingSafeEqual } from "node:crypto";

import type { AssemblyMapAsset, AssemblyMapLink } from "../frontier/assemblyMapProjection";
import { getAssemblyMapViewer, getAssemblyMapWorld } from "./assemblyMapContext";

const { buildDict, buildList, unwrapMarshalValue } = require("../_shared/serviceHelpers");
const explorationRuntime = require("../frontier/explorationRuntime");
const projection = require("../frontier/assemblyMapProjection");
const tribe = require("../frontier/assemblyMapTribe");
const discoveries = require("../frontier/assemblyMapDiscoveries");
const mapTelemetryState = require("./mapTelemetryState");

const PAGE_SIZE = 128;
const cursorKey = randomBytes(32);
const GALAXY_CHANNELS = new Set(["owned", "tribe", "discoveries"]);
const SYSTEM_CHANNELS = new Set(["ownedActive", "ownedInactive", "tribeActive", "tribeInactive", "discoveries"]);

type ChannelAsset = AssemblyMapAsset & { lastObservedAtMs?: number; ownerCategory?: string; tribeShared?: boolean };
type ChannelLink = AssemblyMapLink & { lastObservedAtMs?: number };
type ChannelProjection = { assets: ChannelAsset[]; links: ChannelLink[]; serverNowMs?: number; nextRefreshAtMs?: number | null };

function cursorSignature(scope: string, offset: number) {
  return createHmac("sha256", cursorKey).update(scope).update(`:${offset}`).digest();
}

function readCursor(token: unknown, scope: string) {
  if (token == null) return 0;
  if (typeof token !== "string" || !/^[1-9]\d{0,14}\.[\w-]{43}$/.test(token)) return null;
  const [offsetString, signature] = token.split(".");
  const offset = Number(offsetString);
  const supplied = Buffer.from(signature, "base64url");
  const expected = cursorSignature(scope, offset);
  return offset % PAGE_SIZE === 0 && supplied.length === expected.length && timingSafeEqual(supplied, expected)
    ? offset : null;
}

function toWire(value: any) {
  if (Array.isArray(value)) return buildList(value.map(toWire));
  if (value !== null && typeof value === "object") {
    return buildDict(Object.entries(value).map(([key, entry]) => [key, toWire(entry)]));
  }
  return value;
}

function isActiveAsset(asset: AssemblyMapAsset) {
  return asset.status === "online" || asset.status === "producing" || asset.status === "productionIdle";
}

function isTravelLink(link: AssemblyMapLink) {
  return link.kind === "gate" || link.kind === "catapult";
}

function galaxyRows({ assets, links }: ChannelProjection) {
  const emptyCounts = () => ({ online: 0, offline: 0, unknown: 0 });
  const systemCounts = (systemID: number) => ({ systemID, counts: { node: emptyCounts(), assembly: emptyCounts() } });
  const systems = new Map<number, ReturnType<typeof systemCounts> & { lastObservedAtMs?: number }>();
  for (const asset of assets) {
    if (asset.context || asset.status === "unanchored" || asset.status === "destroyed") continue;
    const system = systems.get(asset.systemID) || { ...systemCounts(asset.systemID), lastObservedAtMs: undefined };
    const status = isActiveAsset(asset) ? "online" : asset.status === "offline" ? "offline" : "unknown";
    system.counts[asset.category][status]++;
    if (asset.lastObservedAtMs > (system.lastObservedAtMs ?? 0)) system.lastObservedAtMs = asset.lastObservedAtMs;
    systems.set(asset.systemID, system);
  }
  return {
    systems: [...systems.values()].map(({ lastObservedAtMs, ...system }) => ({
      ...system, ...(lastObservedAtMs !== undefined ? { lastObservedAtMs } : {}),
    })).sort((left, right) => left.systemID - right.systemID),
    links: links.filter(isTravelLink).map(({ id, kind, sourceSystemID, destinationSystemID, status, lastObservedAtMs }) => ({
      id, kind, sourceSystemID, destinationSystemID, status, ...(lastObservedAtMs !== undefined ? { lastObservedAtMs } : {}),
    })),
  };
}

function systemRows({ assets, links }: ChannelProjection, systemID: number, active: boolean | null) {
  const localLinks = links.filter(link => (link.sourceSystemID === systemID || link.destinationSystemID === systemID) &&
    (active === null || (link.status === "active") === active));
  const isPrimary = (asset: ChannelAsset) => !asset.context && (active === null || isActiveAsset(asset) === active);
  const contextIDs = new Set<number>();
  for (const link of localLinks) {
    if (link.sourceSystemID === systemID) contextIDs.add(link.sourceItemID);
    if (link.destinationSystemID === systemID && link.destinationItemID !== null) contextIDs.add(link.destinationItemID);
  }
  return {
    assets: assets.filter(asset => asset.systemID === systemID && (isPrimary(asset) || contextIDs.has(asset.itemID)))
      .map(asset => ({ ...asset, itemID: String(asset.itemID), context: !isPrimary(asset) })),
    links: localLinks.map(link => ({
      ...link,
      sourceItemID: String(link.sourceItemID),
      destinationItemID: link.destinationItemID === null ? null : String(link.destinationItemID),
    })),
  };
}

export function queryAssemblyMapChannel(args: unknown[], session: any, currentSystemID: number) {
  if (!Array.isArray(args) || args.length < 2 || args.length > 4) return null;
  const [view, channel, requestedSystemID, token] = unwrapMarshalValue(args);
  const numericSystemID = typeof requestedSystemID === "number" || typeof requestedSystemID === "bigint"
    ? Number(requestedSystemID) : 0;
  const galaxy = view === "galaxy" && GALAXY_CHANNELS.has(channel) && requestedSystemID == null;
  const system = view === "system" && SYSTEM_CHANNELS.has(channel) &&
    Number.isSafeInteger(numericSystemID) && numericSystemID > 0;
  if (!galaxy && !system) return null;

  const viewer = getAssemblyMapViewer(session);
  if (!viewer) return null;
  const { characterID, userID } = viewer;
  const { key: worldKey, explorationRevision, canDisplaySystem } = getAssemblyMapWorld();
  const systemID = system ? numericSystemID : null;
  const personalSystem = system && (channel === "ownedActive" || channel === "ownedInactive");
  if (systemID !== null) {
    if (!canDisplaySystem(systemID) || (personalSystem && systemID !== currentSystemID)) return null;
    if (systemID !== currentSystemID) {
      const visited = explorationRevision
        ? explorationRuntime.getExplorationRuntime().hasVisitedSystem(viewer, systemID, explorationRevision)
        : mapTelemetryState.listSolarSystemVisitRows(characterID).some((row: any[]) => row[1] === systemID);
      if (!visited) return null;
    }
  }

  const tribeScope = galaxy && channel === "owned" ? null : tribe.getTribeAssemblyMapScope(characterID, worldKey);
  const systems = systemID === null ? null : [systemID];
  let result: ChannelProjection;
  if (channel === "discoveries") {
    result = discoveries.getAssemblyMapDiscoveryHistory(worldKey).project(viewer, systemID, canDisplaySystem,
      (itemID: number) => projection.isOwnedAssemblyMapAsset(characterID, itemID) || tribeScope?.canSeeAsTribeAsset(itemID));
  } else if (channel.startsWith("tribe")) {
    if (!tribeScope) return null;
    result = tribeScope.project(systems, canDisplaySystem);
  } else {
    result = projection.getOwnedAssemblyMapProjection(characterID, systems, canDisplaySystem, personalSystem);
    if (tribeScope) result = { ...result, assets: result.assets.map(asset => {
      if (asset.status === "destroyed") return asset;
      const tribeShared = tribeScope.isSharedOwnedAsset(asset.itemID);
      return tribeShared === undefined ? asset : { ...asset, tribeShared };
    }) };
  }
  const active = channel === "discoveries" ? null : channel === "ownedActive" || channel === "tribeActive";
  const rows = galaxy ? galaxyRows(result) : systemRows(result, systemID, active);
  const primaryRows = "systems" in rows ? rows.systems : rows.assets;
  const primarySize = primaryRows.length;
  const total = primarySize + rows.links.length;
  const revision = createHash("sha256").update(JSON.stringify(rows)).digest("base64url");
  const scope = JSON.stringify([worldKey, userID, characterID, view, channel, systemID, revision]);
  const offset = readCursor(token, scope);
  if (offset === null || (offset > 0 && offset >= total)) return null;

  const end = offset + PAGE_SIZE;
  return toWire({
    [galaxy ? "systems" : "assets"]: primaryRows.slice(offset, end),
    links: rows.links.slice(Math.max(0, offset - primarySize), Math.max(0, end - primarySize)),
    nextCursor: end < total ? `${end}.${cursorSignature(scope, end).toString("base64url")}` : null,
    ...(system ? { characterID, systemID, channel } : {}),
    ...(personalSystem && result.serverNowMs !== undefined
      ? { serverNowMs: result.serverNowMs, nextRefreshAtMs: result.nextRefreshAtMs } : {}),
  });
}

export function changeAssemblyMapTribeShare(args: unknown[], session: any) {
  const viewer = getAssemblyMapViewer(session);
  if (!viewer || !Array.isArray(args) || args.length !== 2) return null;
  const [itemIDText, shared] = unwrapMarshalValue(args);
  const itemID = Number(itemIDText);
  if (typeof itemIDText !== "string" || !/^[1-9]\d{0,15}$/.test(itemIDText) ||
      !Number.isSafeInteger(itemID) || typeof shared !== "boolean") return null;

  const { key: worldKey } = getAssemblyMapWorld();
  const result = tribe.setTribeAssemblyMapShare({ characterID: viewer.characterID, itemID, shared, worldKey });
  if (!result.success) return toWire(result);
  if (result.changed) notifyTribeMapChange(worldKey, result.corporationID);
  return toWire({ success: true, shared: result.shared });
}

function notifyTribeMapChange(worldKey: string, tribeID: number) {
  const { getSessions } = require("../chat/sessionRegistry");
  const log = require("../../utils/logger");
  for (const recipient of getSessions()) {
    try {
      const viewer = getAssemblyMapViewer(recipient);
      if (viewer && tribe.getTribeAssemblyMapScope(viewer.characterID, worldKey)?.corporationID === tribeID) {
        recipient.sendNotification("OnAssemblyMapTribeChanged", "charid", []);
      }
    } catch (error) {
      log.debug(`[AssemblyMap] Tribe map refresh failed: ${error.message}`);
    }
  }
}
