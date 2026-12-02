export const SUPPLEMENTAL_NETWORK_BINDING_KEY = "evejsSuiSupplementalNetworkBinding";

export type SupplementalNetworkBindingLink = {
  networkNodeID: number;
  networkNodeOwnerID: number;
  revision: number;
  operationID: string;
};

export type SupplementalNetworkBindingState = {
  deploymentKey: string;
  assemblyOwnerID: number;
  revision: number;
  links: SupplementalNetworkBindingLink[];
};

type SupplementalNetworkBinding =
  | { kind: "absent" }
  | { kind: "invalid" }
  | { kind: "confirmed"; state: SupplementalNetworkBindingState };

function positiveInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

export function readSupplementalNetworkBinding(
  item: { ownerID?: number | string; customInfo?: unknown } | null | undefined,
  deploymentKey?: string | null,
): SupplementalNetworkBinding {
  let info = item?.customInfo;
  if (typeof info === "string") {
    const serialized = info;
    try { info = JSON.parse(serialized); }
    catch { return { kind: serialized.includes(SUPPLEMENTAL_NETWORK_BINDING_KEY) ? "invalid" : "absent" }; }
  }
  if (!info || typeof info !== "object" || !Object.hasOwn(info, SUPPLEMENTAL_NETWORK_BINDING_KEY)) {
    return { kind: "absent" };
  }
  const state = (info as Record<string, unknown>)[SUPPLEMENTAL_NETWORK_BINDING_KEY] as SupplementalNetworkBindingState | null;
  if (!state || typeof state !== "object" || typeof state.deploymentKey !== "string" || !state.deploymentKey ||
      (deploymentKey !== undefined && state.deploymentKey !== deploymentKey) ||
      !positiveInteger(state.assemblyOwnerID) || state.assemblyOwnerID !== Number(item?.ownerID) ||
      !positiveInteger(state.revision) || !Array.isArray(state.links)) return { kind: "invalid" };

  const nodes = new Set<number>(), revisions = new Set<number>(), operations = new Set<string>();
  for (const link of state.links) {
    if (!link || typeof link !== "object" || !positiveInteger(link.networkNodeID) ||
        !positiveInteger(link.networkNodeOwnerID) || !positiveInteger(link.revision) || link.revision > state.revision ||
        typeof link.operationID !== "string" || !/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(link.operationID) ||
        nodes.has(link.networkNodeID) || revisions.has(link.revision) || operations.has(link.operationID.toLowerCase())) {
      return { kind: "invalid" };
    }
    nodes.add(link.networkNodeID);
    revisions.add(link.revision);
    operations.add(link.operationID.toLowerCase());
  }
  return { kind: "confirmed", state };
}
