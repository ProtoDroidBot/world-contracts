import { createHash, createHmac, randomBytes, timingSafeEqual } from "node:crypto";

import type { AssemblyMapAsset, AssemblyMapLink, AssemblyMapProjection } from "../frontier/assemblyMapProjection";

const config = require("../../config");
const worldData = require("../../space/worldData");
const { buildDict, buildList, unwrapMarshalValue } = require("../_shared/serviceHelpers");
const { resolveSessionCharacterID } = require("../_shared/sessionIdentity");
const characterState = require("../character/characterState");
const explorationRuntime = require("../frontier/explorationRuntime");
const explorationWorld = require("../frontier/explorationWorld");
const projection = require("../frontier/assemblyMapProjection");
const mapTelemetryState = require("./mapTelemetryState");

const SUPPORTED_BUILDS = new Set([3712181, 3767371]);
const PAGE_SIZE = 128;
const cursorKey = randomBytes(32);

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

function galaxyRows({ assets, links }: AssemblyMapProjection) {
  const emptyCounts = () => ({ online: 0, offline: 0, unknown: 0 });
  const systemCounts = (systemID: number) => ({ systemID, counts: { node: emptyCounts(), assembly: emptyCounts() } });
  const systems = new Map<number, ReturnType<typeof systemCounts>>();
  for (const asset of assets) {
    if (asset.status === "unanchored") continue;
    const system = systems.get(asset.systemID) || systemCounts(asset.systemID);
    const status = isActiveAsset(asset) ? "online" : asset.status === "offline" ? "offline" : "unknown";
    system.counts[asset.category][status]++;
    systems.set(asset.systemID, system);
  }
  return {
    systems: [...systems.values()].sort((left, right) => left.systemID - right.systemID),
    links: links.filter(isTravelLink).map(({ id, kind, sourceSystemID, destinationSystemID, status }) => ({
      id, kind, sourceSystemID, destinationSystemID, status,
    })),
  };
}

function systemRows({ assets, links }: AssemblyMapProjection, systemID: number, active: boolean) {
  const localLinks = links.filter(link => (link.status === "active") === active);
  const contextIDs = new Set<number>();
  for (const link of localLinks) {
    if (link.sourceSystemID === systemID) contextIDs.add(link.sourceItemID);
    if (link.destinationSystemID === systemID && link.destinationItemID !== null) contextIDs.add(link.destinationItemID);
  }
  return {
    assets: assets.filter(asset => asset.systemID === systemID && (isActiveAsset(asset) === active || contextIDs.has(asset.itemID)))
      .map(asset => ({ ...asset, itemID: String(asset.itemID), context: isActiveAsset(asset) !== active })),
    links: localLinks.map(link => ({
      ...link,
      sourceItemID: String(link.sourceItemID),
      destinationItemID: link.destinationItemID === null ? null : String(link.destinationItemID),
    })),
  };
}

export function queryAssemblyMapChannel(args: unknown[], session: any, currentSystemID: number) {
  const build = Number(config.clientBuild);
  if (config.clientCompatibilityProfile !== "frontier" || !SUPPORTED_BUILDS.has(build) ||
      (session?.compatibilityProfile ?? "frontier") !== "frontier" ||
      Number(session?.clientBuild ?? build) !== build || session?._characterControlDisconnected === true) return null;

  if (!Array.isArray(args) || args.length < 2 || args.length > 4) return null;
  const [view, channel, requestedSystemID, token] = unwrapMarshalValue(args);
  const numericSystemID = typeof requestedSystemID === "number" || typeof requestedSystemID === "bigint"
    ? Number(requestedSystemID) : 0;
  const galaxy = view === "galaxy" && channel === "owned" && requestedSystemID == null;
  const system = view === "system" && (channel === "ownedActive" || channel === "ownedInactive") &&
    Number.isSafeInteger(numericSystemID) && numericSystemID > 0;
  if (!galaxy && !system) return null;

  const characterID = resolveSessionCharacterID(session);
  const userID = Number(session?.userid);
  if (!characterID || !Number.isSafeInteger(userID) || userID <= 0 ||
      Number(characterState.peekCharacterRecord(characterID)?.accountId) !== userID) return null;

  const configuredWorld = process.env.EVEJS_EXPLORATION_WORLD_PATH ? explorationWorld.getConfiguredExplorationWorld() : null;
  const canDisplaySystem = (id: number) => configuredWorld ? configuredWorld.systems.has(id) : Boolean(worldData.getSolarSystemByID(id));
  const systemID = system ? numericSystemID : null;
  if (systemID !== null) {
    if (!canDisplaySystem(systemID)) return null;
    if (systemID !== currentSystemID) {
      const visited = configuredWorld
        ? explorationRuntime.getExplorationRuntime().hasVisitedSystem({ userID, characterID }, systemID, configuredWorld.revision)
        : mapTelemetryState.listSolarSystemVisitRows(characterID).some((row: any[]) => row[1] === systemID);
      if (!visited) return null;
    }
  }

  const result: AssemblyMapProjection = projection.getOwnedAssemblyMapProjection(characterID, systemID === null ? null : [systemID], canDisplaySystem);
  const rows = galaxy ? galaxyRows(result) : systemRows(result, systemID, channel === "ownedActive");
  const primaryRows = "systems" in rows ? rows.systems : rows.assets;
  const primarySize = primaryRows.length;
  const total = primarySize + rows.links.length;
  const revision = createHash("sha256").update(JSON.stringify(rows)).digest("base64url");
  const scope = JSON.stringify([build, configuredWorld?.revision, userID, characterID, view, channel, systemID, revision]);
  const offset = readCursor(token, scope);
  if (offset === null || (offset > 0 && offset >= total)) return null;

  const end = offset + PAGE_SIZE;
  return toWire({
    [galaxy ? "systems" : "assets"]: primaryRows.slice(offset, end),
    links: rows.links.slice(Math.max(0, offset - primarySize), Math.max(0, end - primarySize)),
    nextCursor: end < total ? `${end}.${cursorSignature(scope, end).toString("base64url")}` : null,
  });
}
