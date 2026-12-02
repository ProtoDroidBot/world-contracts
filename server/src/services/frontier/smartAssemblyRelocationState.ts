export const ASSEMBLY_RELOCATION_KEY = "evejsFrontierAssemblyRelocation";

export type RelocationState = {
  phase: "anchored" | "unanchoring" | "unanchored" | "anchoring";
  revision: number;
  previousStatus?: number;
  lastAnchoredPosition?: { x: number; y: number; z: number };
  retainedPowerNodeID?: number;
  workDelayMs?: number;
  workPausedAtMs?: number;
  lastOperation?: string;
  lastExpectedRevision?: number;
  chainRevision?: number;
  chainDeploymentKey?: string;
  lastChainOperationID?: string;
  lastChainError?: string;
  pendingChain?: {
    operationID: string;
    action: "unanchor" | "anchor";
    expectedChainRevision: number;
    deploymentKey: string;
    /** Original call package. Rows written before package pinning may omit it. */
    callPackageID?: string;
    wasOnline?: boolean;
    previousPublication?: unknown;
  };
};

const DEFAULT_STATE: RelocationState = Object.freeze({ phase: "anchored", revision: 0 });

export function normalizeAssemblyRelocationCallPackageID(value: unknown): string | null {
  if (typeof value !== "string" || !/^0x[0-9a-f]{1,64}$/i.test(value) || /^0x0+$/i.test(value)) return null;
  return `0x${value.slice(2).toLowerCase().padStart(64, "0")}`;
}

export function getAssemblyRelocationState(item: { customInfo?: string } | null): RelocationState {
  if (typeof item?.customInfo !== "string" || !item.customInfo.includes(ASSEMBLY_RELOCATION_KEY)) {
    return DEFAULT_STATE;
  }
  try {
    const value = JSON.parse(item.customInfo)?.[ASSEMBLY_RELOCATION_KEY];
    if (["anchored", "unanchoring", "unanchored", "anchoring"].includes(value?.phase) &&
        Number.isSafeInteger(value.revision) && value.revision > 0) {
      return value;
    }
  } catch (_) {
    // Existing items may contain legacy non-JSON custom info.
  }
  return DEFAULT_STATE;
}

export function isAssemblyRelocationSuspended(item: { customInfo?: string } | null): boolean {
  return getAssemblyRelocationState(item).phase !== "anchored";
}

export function getAssemblyWorkClock(facility, nowMs = Date.now(), { readOnly = false } = {}) {
  const host = facility && facility.flagID === require("./creationRuntime").CREATION_FITTING_FLAG_ID
    ? require("../inventory/itemStore").findItemById(facility.locationID, { readOnly }) : facility;
  const relocation = getAssemblyRelocationState(host);
  return {
    suspended: relocation.phase !== "anchored",
    retainedPower: Number(relocation.retainedPowerNodeID) > 0,
    paused: relocation.workPausedAtMs !== undefined,
    delayMs: (relocation.workDelayMs ?? 0) +
      (relocation.workPausedAtMs === undefined ? 0 : Math.max(0, nowMs - relocation.workPausedAtMs)),
  };
}

export function resumeAnchoredAssemblyWork(info, nowMs = Date.now(), powerWasOff = false): void {
  const relocation: RelocationState | undefined = info[ASSEMBLY_RELOCATION_KEY];
  if (relocation && relocation.phase !== "anchored") return;
  if (powerWasOff || relocation?.workPausedAtMs !== undefined) {
    require("./digitalChemistry3712181EmSignature").recordCycleControllerHostPowerOn(info, nowMs);
  }
  if (!relocation) return;
  if (relocation.workPausedAtMs !== undefined) {
    relocation.workDelayMs = (relocation.workDelayMs ?? 0) + Math.max(0, nowMs - relocation.workPausedAtMs);
    delete relocation.workPausedAtMs;
  }
  delete relocation.retainedPowerNodeID;
}
