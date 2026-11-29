const SLINGSHOT_GATE_TYPE_IDS = new Set([95_627, 95_677]);

export function isSlingshotGateType(typeID: unknown): boolean {
  return SLINGSHOT_GATE_TYPE_IDS.has(Math.trunc(Number(typeID)));
}

export type SuiGateSyncRequest = { gateID: number; characterID: number };
export type SuiGateSyncStatus = SuiGateSyncRequest & {
  status: "disabled" | "pending" | "synced" | "error";
  synchronized?: boolean;
  routeAvailable?: boolean;
  gateObjectID?: string;
  linkedGateObjectID?: string | null;
  maxDistanceMeters?: string;
  message?: string;
};
export type SuiGateSyncBridge = {
  readStatus(request: SuiGateSyncRequest): Promise<SuiGateSyncStatus>;
  flush(request: SuiGateSyncRequest): Promise<SuiGateSyncStatus>;
};

export type SuiTravelRouteIdentity = {
  sourceItemID: number;
  sourceRevision: number;
  destinationItemID: number;
  destinationRevision: number;
  destinationSystemID: number;
};

const TRAVEL_OBSERVATION_MAX_AGE_MS = 15_000;
type SuiTravelRouteObservation = SuiTravelRouteIdentity & { observedAtMs: number };
let confirmedTravelRoutes = new Map<string, SuiTravelRouteObservation>();
let bridge: SuiGateSyncBridge | null = null;

function travelRouteKey(route: SuiTravelRouteIdentity): string {
  return JSON.stringify([route.sourceItemID, route.sourceRevision, route.destinationItemID,
    route.destinationRevision, route.destinationSystemID]);
}

/** Refresh native travel admission from successful anchored chain reads. */
export function replaceConfirmedSuiTravelRoutes(routes: SuiTravelRouteObservation[]): number[] {
  const now = Date.now();
  const next = new Map(routes.filter(route => now - route.observedAtMs < TRAVEL_OBSERVATION_MAX_AGE_MS)
    .map(route => [travelRouteKey(route), route]));
  const changed = new Set<number>();
  for (const [key, route] of confirmedTravelRoutes) {
    if (!next.has(key)) changed.add(route.sourceItemID);
  }
  for (const [key, route] of next) {
    const previous = confirmedTravelRoutes.get(key);
    if (!previous || now - previous.observedAtMs >= TRAVEL_OBSERVATION_MAX_AGE_MS) changed.add(route.sourceItemID);
  }
  confirmedTravelRoutes = next;
  return [...changed];
}

export function clearConfirmedSuiTravelRoutes(): number[] {
  return replaceConfirmedSuiTravelRoutes([]);
}

export function hasConfirmedSuiTravelRoute(route: SuiTravelRouteIdentity): boolean {
  const observation = confirmedTravelRoutes.get(travelRouteKey(route));
  return !!observation && Date.now() - observation.observedAtMs < TRAVEL_OBSERVATION_MAX_AGE_MS;
}

/** Gate reads and retries use the assembly worker's existing durable executor. */
export function registerSuiGateSyncBridge(value: SuiGateSyncBridge): () => void {
  clearConfirmedSuiTravelRoutes();
  bridge = value;
  return () => {
    if (bridge === value) {
      bridge = null;
      clearConfirmedSuiTravelRoutes();
    }
  };
}

async function callBridge(method: keyof SuiGateSyncBridge, request: SuiGateSyncRequest): Promise<SuiGateSyncStatus> {
  const identity = { gateID: request.gateID, characterID: request.characterID };
  try {
    if (![identity.gateID, identity.characterID].every(id => Number.isSafeInteger(id) && id > 0)) {
      throw new Error("Gate synchronization requires valid gate and character IDs");
    }
    const current = bridge;
    if (!current) return { ...identity, status: "disabled" };
    const result = await current[method](identity);
    if (bridge !== current) throw new Error("Gate synchronization worker changed; retry the current deployment");
    if (!result || result.gateID !== identity.gateID || result.characterID !== identity.characterID ||
        !["disabled", "pending", "synced", "error"].includes(result.status)) {
      throw new Error("Gate synchronization returned an invalid status");
    }
    if (result.maxDistanceMeters !== undefined &&
        (!/^\d+$/.test(result.maxDistanceMeters) || BigInt(result.maxDistanceMeters) > (1n << 64n) - 1n)) {
      throw new Error("Gate synchronization returned an invalid configured distance");
    }
    if (result.status === "synced" && (result.synchronized !== true ||
        !/^0x[0-9a-f]{1,64}$/i.test(result.gateObjectID || "") ||
        !(result.linkedGateObjectID === null || /^0x[0-9a-f]{1,64}$/i.test(result.linkedGateObjectID || "")))) {
      throw new Error("Gate synchronization did not confirm the reciprocal on-chain link");
    }
    return result;
  } catch (error) {
    return { ...identity, status: "error", message: error instanceof Error ? error.message : String(error) };
  }
}

export function readSuiGateSyncStatus(request: SuiGateSyncRequest) { return callBridge("readStatus", request); }
export function flushSuiGateSync(request: SuiGateSyncRequest) { return callBridge("flush", request); }
