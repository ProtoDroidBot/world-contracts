export const STORAGE_NETWORK_BINDING_KEY = "evejsSuiStorageNetworkBinding";

export type NetworkBindingAssemblyKind = "storage_unit" | "turret";

export function isNetworkBindingAssemblyKind(kind: unknown): kind is NetworkBindingAssemblyKind {
  return kind === "storage_unit" || kind === "turret";
}

export function isDetachedNetworkBinding(assembly: { kind: unknown; networkBindingRevision?: number; networkNodeId: string | null }): boolean {
  return isNetworkBindingAssemblyKind(assembly.kind) && (assembly.networkBindingRevision ?? 0) > 0 && assembly.networkNodeId === null;
}

/** Local projection of a verified, finalized binding. Older projections are for Storage Units. */
export type StorageNetworkBindingState = {
  assemblyKind?: NetworkBindingAssemblyKind;
  deploymentKey: string;
  assemblyOwnerID: number;
  networkNodeID: number | null;
  networkNodeOwnerID: number | null;
  revision: number;
  operationID: string;
};

export type StorageNetworkBinding =
  | { kind: "absent" }
  | { kind: "invalid" }
  | { kind: "confirmed"; state: StorageNetworkBindingState };

function positiveInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

export function readStorageNetworkBinding(
  item: { ownerID?: number | string; customInfo?: unknown } | null | undefined,
  deploymentKey?: string | null,
  expectedKind?: NetworkBindingAssemblyKind,
): StorageNetworkBinding {
  let info = item?.customInfo;
  if (typeof info === "string") {
    const serialized = info;
    try { info = JSON.parse(serialized); }
    catch { return { kind: serialized.includes(STORAGE_NETWORK_BINDING_KEY) ? "invalid" : "absent" }; }
  }
  if (!info || typeof info !== "object" || !Object.hasOwn(info, STORAGE_NETWORK_BINDING_KEY)) {
    return { kind: "absent" };
  }
  const state = (info as Record<string, unknown>)[STORAGE_NETWORK_BINDING_KEY] as StorageNetworkBindingState | null;
  if (!state || typeof state !== "object" || typeof state.deploymentKey !== "string" || !state.deploymentKey ||
      (deploymentKey !== undefined && state.deploymentKey !== deploymentKey) ||
      (state.assemblyKind !== undefined && !isNetworkBindingAssemblyKind(state.assemblyKind)) ||
      (expectedKind !== undefined && (state.assemblyKind ?? "storage_unit") !== expectedKind) ||
      !positiveInteger(state.assemblyOwnerID) || state.assemblyOwnerID !== Number(item?.ownerID) ||
      !positiveInteger(state.revision) || typeof state.operationID !== "string" ||
      !/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(state.operationID) ||
      !(state.networkNodeID === null && state.networkNodeOwnerID === null ||
        positiveInteger(state.networkNodeID) && positiveInteger(state.networkNodeOwnerID))) {
    return { kind: "invalid" };
  }
  return { kind: "confirmed", state };
}
