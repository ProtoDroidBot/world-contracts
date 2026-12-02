import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { validateSmartAssemblyRelocationFootprint } from "../../space/smartAssemblyRelocationGeometry";
import { readAssemblyMoveObject } from "./suiAssemblyGrpc";
import { SUI_GRPC_BASE_URL } from "./suiGrpcClient";
import { Ed25519Keypair } from "@mysten/sui/keypairs/ed25519";
import { normalizeStructTag, normalizeSuiAddress } from "@mysten/sui/utils";
import { buildSuiAssemblySnapshot, type AssemblySnapshot, type SuiAssemblySnapshotInput } from "./suiAssemblySnapshot";
import { createSuiAssemblyChain, suiAssemblyFields, suiAssemblyOption, type SuiAssemblyChainObject } from "./suiAssemblyChain";
import { getAssemblyRelocationState, isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { acknowledgeReleasedAssemblyRetirement, getDestroyedReleasedAssembly,
  listDestroyedReleasedAssemblies } from "./smartAssemblyRetirementStore";
import { createSuiAssemblyContents } from "./suiAssemblyContents";
import { createSuiStorageSingletons, readSuiStorageSingletonDeployment } from "./suiStorageSingletons";
import { registerSuiStorageSingletonAvailability } from "./suiStorageSingletonState";
import { createSuiStorageNetworkBinding, type SuiStorageNetworkBindingIntent } from "./suiStorageNetworkBinding";
import { isDetachedNetworkBinding, NETWORK_BINDING_ASSEMBLY_KINDS, networkBindingKindForAssembly, readStorageNetworkBinding,
  STORAGE_NETWORK_BINDING_KEY, type NetworkBindingAssemblyKind } from "./storageNetworkBindingState";
import { readSupplementalNetworkBinding, SUPPLEMENTAL_NETWORK_BINDING_KEY,
  type SupplementalNetworkBindingState } from "./supplementalNetworkBindingState";
import { bindingActorSystemID, bindingError, createStorageNetworkBindingRuntime, listStorageBindingCandidates,
  registerStorageNetworkBindingRuntime, storageBindingDistance,
  STORAGE_BINDING_TRANSACTION, type StorageNetworkBindingRequest } from "./storageNetworkBindingRuntime";
import { buildSuiIndustrySnapshot, industryFingerprint } from "./suiIndustrySnapshot";
import { createSuiIndustryChain } from "./suiIndustryChain";
import { readSuiIndustryDeployment, assertSuiIndustryDeploymentCurrent } from "./suiIndustryDeployment";
import { createSuiIndustrySyncWorkerBridge, registerSuiIndustrySyncBridge, reconcileSuiIndustryFacilities } from "./suiIndustrySync";
import { registerSuiIndustryStorageSnapshotReader } from "./suiIndustryStorageSync";
import { createAssemblyTransactionExecutor } from "./suiAssemblyTransactions";
import { createSuiAssemblySupervisor } from "./suiAssemblySupervisor";
import { registerSuiStorageSyncBridge, type SuiStorageSyncRequest } from "./suiStorageSync";
import { clearConfirmedSuiTravelRoutes, registerSuiGateSyncBridge, type SuiGateSyncBridge } from "./suiGateSync";
import { createSponsoredAssemblyAdmin, registerSuiAssemblyAdminBridge } from "./suiAssemblyAdmin";
import {
  assertAssemblyEnergyConfigMatches,
  clearAssemblyEnergyConfig,
  NETWORK_NODE_RADIUS_METERS,
  NETWORK_NODE_TYPE_ID,
  setAssemblyEnergyConfig,
} from "./networkNodeEnergyConfig";
import { registerSuiAssemblyStatesRunner, readSuiAssemblyStatusIntent, type SuiAssemblyStateOptions } from "./suiAssemblyState";
import {
  createSuiAssemblyRequestLinkBridge,
  registerSuiAssemblyRequestLinkBridge,
} from "./suiAssemblyRequestLink";
import {
  createSuiAssemblyActionQueueBridge,
  ensureSuiAssemblyActionQueues,
  registerSuiAssemblyActionQueueBridge,
} from "./suiAssemblyActionQueue";
import {
  readSyncedSuiWorldConfig, prepareSuiCharacterIdentity, createSuiCharacterTransaction, readLiveSuiChainIdentifier,
  type SuiWorldSyncConfig,
} from "./suiCharacterProvisioning";
import {
  prepareSuiNpcCharacterIdentity,
  resolveLocalNpcFactionSuiSigner,
} from "./suiNpcCharacterProvisioning";
import {
  readSuiNpcWorldConfig,
  assertSuiNpcWorldConfigCurrent,
} from "./suiNpcWorldConfig";
import {
  createSuiAssemblyAccessGrantVerifier,
  verifySuiAssemblyCustodyProof,
} from "./suiAssemblyAccess";
const { registerAssemblyAccessChainVerifier } = require("./assemblyAccessRuntime");
const { registerAssemblyCustodyChainVerifier } = require("./assemblyCrossOwnerInventoryRuntime");

let trackedNetworkNodeBinding: ((itemId: string) => string | null) | null = null;
let storageNetworkBindingDeployment: ((kind: NetworkBindingAssemblyKind) => string | null) | null = null;
let supplementalNetworkBindingSupported: ((kind: NetworkBindingAssemblyKind) => boolean) | null = null;
export function getSuiStorageNetworkBindingDeploymentKey(kind: NetworkBindingAssemblyKind = "storage_unit"): string | null {
  return storageNetworkBindingDeployment?.(kind) ?? null;
}
export function getSuiSupplementalNetworkBindingDeploymentKey(kind: NetworkBindingAssemblyKind = "storage_unit"): string | null {
  return supplementalNetworkBindingSupported?.(kind) ? getSuiStorageNetworkBindingDeploymentKey(kind) : null;
}
type EnergyMutationRunner = <T>(operation: () => T | Promise<T>) => Promise<T>;
let energyMutationRunner: EnergyMutationRunner | null = null;
type RelocationDestinationResult = { success: true } | { success: false; errorMsg: string };
type RelocationPosition = AssemblySnapshot["position"];
type RelocationSupport = {
  deploymentKey: (typeID?: number) => string | null;
  callPackageID: (typeID?: number) => string | null;
  supports: (typeID: number) => boolean;
  validateDestination: (itemID: number, position: RelocationPosition) => RelocationDestinationResult;
  requestSync: () => void;
};
let relocationSupport: RelocationSupport | null = null;

export function getSuiAssemblyRelocationDeploymentKey(typeID?: number): string | null {
  return relocationSupport?.deploymentKey(typeID) ?? null;
}

export function getSuiAssemblyRelocationCallPackageID(typeID?: number): string | null {
  return relocationSupport?.callPackageID(typeID) ?? null;
}

export function isSuiAssemblyRelocationSupported(typeID: number): boolean {
  return relocationSupport?.supports(typeID) === true;
}

export function validateSuiAssemblyRelocationDestination(itemID: number, position: RelocationPosition): RelocationDestinationResult {
  return relocationSupport?.validateDestination(itemID, position) ?? { success: false, errorMsg: "ASSEMBLY_RELOCATION_CHAIN_UNAVAILABLE" };
}

export function requestSuiAssemblyRelocationSync(): void {
  relocationSupport?.requestSync();
}

function readLocalTravelRelocationTypes(synced: SuiWorldSyncConfig): number[] {
  if (!synced.travelRelocation) return [];
  const file = path.join(path.dirname(synced.path), `travel-relocation.${synced.chainId}.json`);
  try {
    const optIn = JSON.parse(fs.readFileSync(file, "utf8"));
    if (optIn?.worldPackageId !== synced.packageId || optIn?.objectRegistryId !== synced.objectRegistryId ||
        !Array.isArray(optIn.typeIDs)) return [];
    return optIn.typeIDs.filter(id => Number.isSafeInteger(id) && id > 0);
  } catch (error: any) {
    if (error.code === "ENOENT") return [];
    throw error;
  }
}

function readRelocationDeployment(env: NodeJS.ProcessEnv, synced: SuiWorldSyncConfig) {
  if (![3712181, 3767371].includes(synced.build)) return null;
  const published = synced.travelRelocation;
  function address(variable: string, expected?: string) {
    const configured = env[variable]?.trim();
    if (!configured) return expected;
    if (!/^0x[0-9a-f]{1,64}$/i.test(configured) || BigInt(configured) === 0n) {
      throw new Error(`${variable} must be a nonzero Sui package address`);
    }
    const normalized = normalizeSuiAddress(configured);
    if (expected && normalized !== expected) {
      throw new Error(`${variable} does not match the synchronized travel deployment`);
    }
    return normalized;
  }
  const packageId = address("EVEJS_SUI_ASSEMBLY_RELOCATION_PACKAGE_ID", published?.packageId);
  const typeOrigin = address("EVEJS_SUI_ASSEMBLY_RELOCATION_TYPE_ORIGIN", published?.typeOrigin);
  if (!packageId || !typeOrigin) return null;
  const typeIDs = new Set((env.EVEJS_SUI_ASSEMBLY_RELOCATION_TYPES || "").split(",")
    .map(value => value.trim()).filter(value => /^[1-9]\d*$/.test(value))
    .map(Number).filter(Number.isSafeInteger));
  return { packageId, typeOrigin, typeIDs, localTravelTypeIDs: new Set(readLocalTravelRelocationTypes(synced)),
    gatePackageId: published?.gatePackageId ?? synced.gate?.packageId,
    retirementPackageId: address("EVEJS_SUI_ASSEMBLY_RETIREMENT_PACKAGE_ID"),
    travelTypeOrigin: address("EVEJS_SUI_TRAVEL_RELOCATION_TYPE_ORIGIN", published?.travelTypeOrigin),
    gateRouteTypeOrigin: address("EVEJS_SUI_GATE_ROUTE_TYPE_ORIGIN", published?.gateRouteTypeOrigin),
    catapultTravelTypeOrigin: address("EVEJS_SUI_CATAPULT_ROUTE_TYPE_ORIGIN", published?.catapultTravelTypeOrigin) };
}

function sameSuiAssemblyDeployment(current: SuiWorldSyncConfig, captured: SuiWorldSyncConfig) {
  return current.chainId === captured.chainId && current.packageId === captured.packageId &&
    current.objectRegistryId === captured.objectRegistryId && current.adminAclId === captured.adminAclId &&
    current.deploymentSha256 === captured.deploymentSha256 && current.publicationSha256 === captured.publicationSha256 &&
    current.modularManifestSha256 === captured.modularManifestSha256;
}

function industryItems(input: SuiAssemblySnapshotInput) {
  return Object.fromEntries(Object.entries(input.items).filter(([, item]) => !isAssemblyRelocationSuspended(item)));
}
/** Last binding recorded by the serialized assembly worker. */
export function getTrackedSuiAssemblyNetworkNodeID(itemId: string | number): string | null {
  return trackedNetworkNodeBinding?.(String(itemId)) ?? null;
}

export async function runSuiAssemblyEnergyMutation<T>(operation: () => T | Promise<T>): Promise<T> {
  if (!energyMutationRunner) throw Object.assign(new Error("Assembly synchronization is unavailable"), { code: "DEPLOYMENT_UNAVAILABLE" });
  return energyMutationRunner(operation);
}

/** Connection writes share the queue with captured snapshots and anchor journals. */
export function createSuiAssemblyEnergyMutationRunner(options: {
  runExclusive: <T>(operation: () => Promise<T>) => Promise<T>;
  getContext: () => any;
  hasPrepared: () => boolean;
}): EnergyMutationRunner {
  return operation => options.runExclusive(async () => {
    const context = options.getContext();
    if (!context || context.synced?.network !== "localnet") {
      throw Object.assign(new Error("Assembly deployment is unavailable"), { code: "DEPLOYMENT_UNAVAILABLE" });
    }
    if (options.hasPrepared() || context.executor?.hasPending()) {
      throw Object.assign(new Error("An assembly transaction is awaiting completion"), { code: "SPONSOR_BUSY" });
    }
    try { await context.assertCurrent(); }
    catch (error) { throw Object.assign(new Error("Assembly deployment changed", { cause: error }), { code: "DEPLOYMENT_UNAVAILABLE" }); }
    return operation();
  });
}

function gateFingerprint(assembly: any) {
  return JSON.stringify(assembly && {
    itemId: assembly.itemId, typeId: assembly.typeId, ownerId: assembly.ownerId,
    status: assembly.status, solarSystemId: assembly.solarSystemId, position: assembly.position,
    networkNodeId: assembly.networkNodeId, destinationGateId: assembly.destinationGateId,
    destinationSolarSystemId: assembly.destinationSolarSystemId, isCatapult: assembly.isCatapult,
    gateDistanceMeters: assembly.gateDistanceMeters, gateMaxDistanceMeters: assembly.gateMaxDistanceMeters,
    chainRelocationRevision: assembly.chainRelocationRevision, travelRouteSuspended: assembly.travelRouteSuspended,
  });
}

async function probeBindingFamilies(binding: ReturnType<typeof createSuiStorageNetworkBinding>, supported: Set<NetworkBindingAssemblyKind>,
  additional: Set<NetworkBindingAssemblyKind>) {
  await Promise.all(NETWORK_BINDING_ASSEMBLY_KINDS.filter(kind => !additional.has(kind)).map(async kind => {
    if (!supported.has(kind) && await binding.supported(kind)) supported.add(kind);
    if (supported.has(kind) && await binding.additionalSupported(kind)) additional.add(kind);
  }));
}

/** Gate reads and flushes share the existing journal and serialized worker. */
export function createSuiGateSyncWorkerBridge(options: {
  runExclusive: <T>(operation: () => Promise<T>) => Promise<T>;
  runOnce: () => Promise<unknown>;
  getContext: () => any;
  getSnapshot: () => ReturnType<typeof buildSuiAssemblySnapshot>;
  getLastError: () => string;
  hasPrepared: () => boolean;
}): SuiGateSyncBridge {
  const readStatus: SuiGateSyncBridge["readStatus"] = request => options.runExclusive(async () => {
    const context = options.getContext();
    if (!context) throw new Error(options.getLastError() || "Sui assembly synchronization is starting");
    if (options.hasPrepared()) throw new Error("An assembly owner is signing a sponsored transaction; retry shortly");
    await context.assertCurrent();
    const snapshot = options.getSnapshot();
    const assembly = snapshot.assemblies.find(a => a.itemId === String(request.gateID) && a.kind === "gate");
    if (!assembly || assembly.ownerId !== request.characterID) throw new Error("Owned Smart Gate is not available for chain synchronization");
    const destination = snapshot.assemblies.find(a => a.itemId === assembly.destinationGateId && a.kind === "gate");
    const chain = await context.contents.getGateStatus(assembly, destination);
    await context.assertCurrent();
    const latest = options.getSnapshot();
    const current = [assembly, ...(destination ? [destination] : [])].every(expected =>
      gateFingerprint(latest.assemblies.find(a => a.itemId === expected.itemId)) === gateFingerprint(expected));
    const synchronized = current && chain.synchronized && !context.executor.hasPending();
    return { ...request, ...chain, synchronized, routeAvailable: synchronized && chain.routeAvailable === true,
      status: synchronized ? "synced" : "pending",
      ...(synchronized ? {} : { message: options.getLastError() || "Gate link is awaiting blockchain confirmation" }) };
  });
  return {
    readStatus,
    async flush(request) {
      // Join an in-flight scan, then capture the caller's latest local pair.
      await options.runOnce();
      await options.runOnce();
      return readStatus(request);
    },
  };
}

function atomicJson(file: string, value: unknown) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const temporary = `${file}.${process.pid}.tmp`;
  const fd = fs.openSync(temporary, "w", 0o600);
  try { fs.writeFileSync(fd, JSON.stringify(value, null, 2)); fs.fsyncSync(fd); }
  finally { fs.closeSync(fd); }
  fs.renameSync(temporary, file);
}

/** Serialized, retrying loop; deliberately has no dependency on the live store. */
export function createAssemblySyncWorker(options: {
  reconcile: () => Promise<unknown>;
  report: (message: string) => void;
  intervalMs?: number;
  maxPending?: number;
  admission?: { runExclusive: <T>(label: string, action: () => Promise<T>) => Promise<T> };
}) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = true;
  let closing = false;
  let generation = 0;
  let running: Promise<void> | null = null;
  let exclusiveTail: Promise<void> | null = null;
  const activeOperations = new Set<Promise<unknown>>();
  let pendingOperations = 0;
  let lastError = "";
  function runExclusive<T>(action: () => Promise<T>): Promise<T> {
    if (closing) return Promise.reject(new Error("Assembly synchronization worker is stopped"));
    const maxPending = options.maxPending ?? 64;
    if (pendingOperations >= maxPending) {
      return Promise.reject(Object.assign(new Error(`Assembly synchronization queue is full (${maxPending})`), {
        code: "ASSEMBLY_SYNC_BUSY",
      }));
    }
    pendingOperations += 1;
    // Inventory status reads can resolve Character capabilities. Keep them on
    // the same queue as reconciliation and its single durable transaction log.
    // Invoke immediately when idle, but convert synchronous throws to rejected
    // promises just like errors from actions already waiting in the queue.
    const invoke = async () => action();
    const admitted = options.admission
      ? Promise.resolve().then(() => options.admission!.runExclusive("assembly-operation", invoke))
      : (exclusiveTail ? exclusiveTail.then(invoke, invoke) : invoke());
    const next = admitted.finally(() => { pendingOperations -= 1; });
    const settled = next.then(() => {}, () => {});
    activeOperations.add(settled);
    void settled.then(() => activeOperations.delete(settled));
    if (!options.admission) {
      exclusiveTail = settled;
      void settled.then(() => { if (exclusiveTail === settled) exclusiveTail = null; });
    }
    return next;
  }
  async function runOnce() {
    if (running) return running;
    running = runExclusive(async () => {
      try {
        await options.reconcile();
        if (lastError) options.report("Smart Assembly synchronization recovered");
        lastError = "";
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        if (message !== lastError) options.report(message);
        lastError = message;
      }
    });
    try { await running; } finally { running = null; }
  }
  async function tick(token: number) {
    await runOnce();
    if (!stopped && token === generation) {
      timer = setTimeout(() => void tick(token), options.intervalMs ?? 5000);
      timer.unref?.();
    }
  }
  return {
    start() { if (stopped) { closing = false; stopped = false; void tick(++generation); } },
    stop() {
      closing = true; stopped = true; generation++;
      if (timer) clearTimeout(timer);
      return options.admission
        ? Promise.allSettled([...activeOperations]).then(() => {})
        : exclusiveTail ?? Promise.resolve();
    },
    runOnce,
    runExclusive,
    getLastError() { return lastError; },
  };
}

export function assemblySyncEnabled(env: NodeJS.ProcessEnv, profile: string) {
  return profile === "frontier" && !["false", "0", "off", "no"].includes(String(env.EVEJS_SUI_ASSEMBLY_SYNC_ENABLED).trim().toLowerCase()) &&
    !env.NODE_TEST_CONTEXT && !env.EVEJS_TEST_STORE_ISOLATED &&
    !env.EVEJS_TEST_STORE_BASELINE_ROOT && !env.EVEJS_TEST_FRONTIER_FIXTURES;
}

/** Resolve exhaustion against the same persisted binding/nearest-node rules as anchoring. */
export function findFuelDepletedAssemblyIds(input: SuiAssemblySnapshotInput): string[] {
  const online = new Set<string>();
  let hasEmptyOfflineNode = false;
  const items = Object.fromEntries(Object.entries(input.items).map(([key, item]) => {
    if (!item || typeof item !== "object") return [key, item];
    let info;
    try { info = typeof item.customInfo === "string" ? JSON.parse(item.customInfo) : item.customInfo; }
    catch { return [key, item]; }
    const construction = info?.evejsFrontierConstruction;
    if (!construction) return [key, item];
    if (Number(item.typeID) === 88092) {
      if (Number(construction.assemblyStatus) === 1 && Number(info.evejsFrontierNetworkNodeFuel?.quantity ?? 0) === 0) {
        hasEmptyOfflineNode = true;
      }
      return [key, item];
    }
    if (Number(construction.assemblyStatus) !== 2) return [key, item];
    online.add(String(item.itemID ?? key));
    // Only the provisional binding lookup uses an offline copy. Persist changes
    // later through deploymentRuntime so the client receives normal notices.
    return [key, { ...item, customInfo: { ...info, evejsFrontierConstruction: { ...construction, assemblyStatus: 1 } } }];
  }));
  if (!hasEmptyOfflineNode || !online.size) return [];
  const provisional = buildSuiAssemblySnapshot({ ...input, items });
  const exhausted = new Set(provisional.assemblies.filter(a =>
    a.kind === "network_node" && a.status === 1 && a.fuel.quantity === 0).map(a => a.itemId));
  return provisional.assemblies.filter(a => online.has(a.itemId) &&
    a.networkNodeId !== null && exhausted.has(a.networkNodeId)).map(a => a.itemId);
}

/** Check assembly identity independently of cached status and storage contents. */
export function buildSuiAssemblyIdentitySnapshot(input: SuiAssemblySnapshotInput) {
  const items = Object.fromEntries(Object.entries(input.items).map(([key, item]) => {
    let info = item?.customInfo;
    try { if (typeof info === "string") info = JSON.parse(info); } catch { return [key, item]; }
    const state = info?.evejsFrontierConstruction;
    if (!state || ![1, 2].includes(Number(state.assemblyStatus))) return [key, item];
    return [key, { ...item, customInfo: { ...info, evejsFrontierConstruction: { ...state, assemblyStatus: 1 } } }];
  }));
  return buildSuiAssemblySnapshot({ ...input, items }, { includeStorageInventory: false });
}

export async function restoreSuiAssemblyTemporaryStatuses(
  context: any,
  input: SuiAssemblySnapshotInput,
  findItem: (itemID: number) => any,
  requestedIDs?: readonly number[],
): Promise<void> {
  const temporary = context.state.temporaryStatuses;
  const entries = Object.entries<number>(temporary || {});
  if (!entries.length) return;
  const identities = new Map(buildSuiAssemblyIdentitySnapshot(input).assemblies.map(assembly => [assembly.itemId, assembly]));
  const findAssembly = (id: string): AssemblySnapshot | undefined => identities.get(id) ?? context.state.assemblies[id];
  const relevant = requestedIDs && new Set(requestedIDs.flatMap(itemID => {
    const id = String(itemID);
    const nodeID = findAssembly(id)?.networkNodeId;
    return nodeID ? [id, nodeID] : [id];
  }));
  const restores = entries.filter(([id]) => !relevant || relevant.has(id)).map(([id, status]) => {
    const assembly = findAssembly(id);
    if (!assembly) throw new Error(`Cannot recover temporary assembly status ${id}`);
    const intent = context.getStatusIntent(assembly);
    return { assembly: { ...assembly, status: intent?.targetStatus ?? status }, intent };
  });
  if (!restores.length) return;

  context.setSnapshotItemIds(new Set(Object.values<any>(input.items).map(item => String(item.itemID))),
    buildSuiAssemblySnapshot(input).assemblies);
  // Restore producing nodes before consumers, then handle node shutdowns that can cascade.
  const priority = ({ assembly }) => assembly.kind === "network_node" ? (assembly.status === 2 ? 0 : 2) : 1;
  for (const restoration of restores.sort((a, b) => priority(a) - priority(b))) {
    const { intent } = restoration;
    let assembly = restoration.assembly;
    const { itemId, networkNodeId } = assembly;
    const item = findItem(Number(itemId));
    const node = networkNodeId ? findItem(Number(networkNodeId)) : null;
    if ((!item && context.state.relocationReleased?.[itemId]) ||
        (!node && networkNodeId && context.state.relocationReleased?.[networkNodeId])) continue;
    const phase = getAssemblyRelocationState(item).phase;
    const nodePhase = getAssemblyRelocationState(node).phase;
    if (phase !== "anchored" || nodePhase !== "anchored") {
      // Pending release settles any temporary draw atomically. A confirmed
      // release has already settled it, including a released Node's children.
      if (phase === "unanchored" || nodePhase === "unanchored") {
        delete temporary[itemId];
        context.save();
      }
      continue;
    }
    if (assembly.kind === "network_node" && !item) {
      const state = await context.chain.readAssembly(assembly);
      if (!state) {
        delete temporary[itemId];
        context.save();
        continue;
      }
      const fuel = await context.chain.readFuelState(assembly, state);
      assembly = { ...assembly, fuel: { quantity: fuel.quantity, typeId: fuel.typeID, unitVolume: fuel.unitVolume } };
    }
    const assertIntentCurrent = () => {
      if ((context.getStatusIntent(assembly)?.id ?? null) !== (intent?.id ?? null)) {
        throw new Error("Assembly status request changed during recovery");
      }
    };
    const confirmedBefore = assembly.status === 2 ? await context.chain.readAssembly(assembly) : null;
    if (confirmedBefore?.online === false) {
      let outOfPower = false;
      if (assembly.kind === "network_node") {
        outOfPower = (await context.chain.readFuelState(assembly, confirmedBefore)).quantity === 0;
      } else if (networkNodeId) {
        const source = findAssembly(networkNodeId);
        const sourceState = source?.kind === "network_node" ? await context.chain.readAssembly(source) : null;
        outOfPower = !!sourceState && (await context.chain.readEnergyState(source, sourceState)).currentEnergyProduction === 0;
      }
      if (outOfPower) {
        // Nothing is drawing temporary power once chain state confirms the
        // target offline. Leave a newer player intent to normal reconciliation.
        await context.assertCurrent();
        assertIntentCurrent();
        if (!intent && item && !context.projectStatus(assembly, 1, null)) {
          throw new Error("Assembly status request changed before recovery was saved");
        }
        delete temporary[itemId];
        context.save();
        continue;
      }
    }
    await context.chain.syncStatus(assembly, assertIntentCurrent);
    const confirmed = await context.chain.readAssembly(assembly);
    if (!confirmed || confirmed.online !== (assembly.status === 2)) throw new Error("Temporary assembly status recovery was not confirmed");
    await context.assertCurrent();
    if (findItem(Number(itemId)) && !context.projectStatus(assembly, assembly.status, intent?.id ?? null)) {
      throw new Error("Assembly status request changed before recovery was saved");
    }
    delete temporary[itemId];
    context.save();
  }
}

/** Import confirmed counters with status, using the same verified node object. */
export async function refreshSuiAssemblyChainStates(
  context: any, currentSnapshotInput: () => SuiAssemblySnapshotInput, assemblyID?: number,
  options: SuiAssemblyStateOptions & { settleFuel?: boolean } = {},
) {
  await context.assertCurrent();
  const identities = buildSuiAssemblyIdentitySnapshot(currentSnapshotInput());
  let assemblies = identities.assemblies;
  const requested = assemblyID === undefined ? null : assemblies.find(a => a.itemId === String(assemblyID));
  if (assemblyID !== undefined) {
    if (!requested) throw new Error("Assembly is not available for chain state verification");
    // This runner also serves fuel reads/transfers. Unrelated child requests
    // must not block the node; the full worker scan refreshes those children.
    assemblies = assemblies.filter(a => a.itemId === requested.itemId || a.itemId === requested.networkNodeId);
  }
  for (const assembly of assemblies) {
    context.clearCreationResourceObservation?.(assembly);
    if (assembly.kind === "network_node") context.clearEnergy(assembly);
    const intent = context.getStatusIntent(assembly);
    let state = await context.chain.readAssembly(assembly);
    if (!state) {
      if (assemblyID !== undefined) {
        throw new Error("Assembly is not anchored on the current chain");
      }
      continue;
    }
    function assertIdentityCurrent() {
      const latest = buildSuiAssemblyIdentitySnapshot(currentSnapshotInput()).assemblies.find(a => a.itemId === assembly.itemId);
      if (JSON.stringify(latest) !== JSON.stringify(assembly)) throw new Error("Assembly changed during chain state verification");
    }
    if (options.settleFuel && context.fuelAuthority && assembly.kind === "network_node" && !assembly.fuelIntent) {
      // Only the serialized background worker settles elapsed burn cycles.
      // Ordinary status reads stay read-only. Use the durable executor so a
      // lost response recovers the same transaction before another burn update.
      // A committed native transfer must reach the chain first: burning its
      // reserved withdrawal here could make that saved intent impossible to apply.
      const updated = await context.chain.updateFuel(assembly, () => {
        assertIdentityCurrent();
        if ((context.getStatusIntent(assembly)?.id ?? null) !== (intent?.id ?? null)) {
          throw new Error("Assembly state request changed during fuel settlement");
        }
      });
      if (updated) {
        state = await context.chain.readAssembly(assembly);
        if (!state) throw new Error("Network node disappeared after fuel settlement");
      }
    }
    const fuel = assembly.kind === "network_node" ? await context.chain.readFuelState(assembly, state) : null;
    const energy = assembly.kind === "network_node" ? await context.chain.readEnergyState(assembly, state) : null;
    await context.assertCurrent();
    assertIdentityCurrent();
    if (fuel) context.projectFuel(assembly, fuel);
    if (energy) context.projectEnergy(assembly, energy);
    const status = state.online ? 2 : 1;
    let cancelUnfuelledOnlineIntent = false;
    if (intent && intent.targetStatus !== status) {
      const emptyOfflineNode = context.fuelAuthority === true && assembly.kind === "network_node" &&
        state.online === false && !state.released && intent.targetStatus === 2 && fuel?.quantity === 0;
      // A re-anchored or depleted node cannot fulfill an online request with
      // an empty tank. Let a fuel transfer already in progress settle first.
      cancelUnfuelledOnlineIntent = emptyOfflineNode && options.settleFuel === true &&
        assemblyID === undefined && !assembly.fuelIntent;
      if (emptyOfflineNode && options.allowEmptyNetworkNodeRefuel === true && assembly.itemId === String(assemblyID)) {
        const current = context.getStatusIntent(assembly);
        // Fuel is necessary for this Online request. Keep the intent until
        // the worker has synchronized the deposit and confirmed the status.
        if (current?.id === intent.id && current.targetStatus === intent.targetStatus) continue;
      }
      if (!cancelUnfuelledOnlineIntent) {
        if (assemblyID !== undefined) throw Object.assign(new Error("Assembly state transition is pending"), { code: "ASSEMBLY_STATE_PENDING" });
        continue;
      }
    }
    if (!context.projectStatus(assembly, status, intent?.id ?? null, cancelUnfuelledOnlineIntent)) {
      throw Object.assign(new Error("Assembly state transition changed during verification"), { code: "ASSEMBLY_STATE_PENDING" });
    }
    context.projectCreationResourceObservation?.(assembly, state);
  }
}

export function createReleasedAssemblyRetirementRunner(options: {
  packageID?: string;
  currentRelocationDeploymentKey(typeID: number): string | null;
  storageSingletons?: Pick<ReturnType<typeof createSuiStorageSingletons>, "assertRetirementCustodyClear"> | null;
  industry?: { assertRetirementCustodyClear(assembly: AssemblySnapshot): Promise<void> };
}) {
  return {
    list: listDestroyedReleasedAssemblies,
    async retire(assembly: AssemblySnapshot, context) {
      const itemID = Number(assembly.itemId);
      const proof = getDestroyedReleasedAssembly(itemID);
      if (!proof || proof.ownerID !== assembly.ownerId || proof.typeID !== assembly.typeId ||
          proof.solarSystemID !== assembly.solarSystemId ||
          proof.deploymentKey !== options.currentRelocationDeploymentKey(assembly.typeId)) {
        throw new Error("Released destruction receipt does not match the tracked World assembly");
      }
      const inventory = require("../inventory/itemStore");
      function assertStillDestroyed() {
        const current = getDestroyedReleasedAssembly(itemID);
        if (inventory.findItemById(itemID) || current?.destroyedAtMs !== proof.destroyedAtMs ||
            current?.ownerID !== proof.ownerID || current?.typeID !== proof.typeID || current?.solarSystemID !== proof.solarSystemID ||
            current?.relocationRevision !== proof.relocationRevision || current?.chainRevision !== proof.chainRevision ||
            current?.deploymentKey !== proof.deploymentKey ||
            options.currentRelocationDeploymentKey(assembly.typeId) !== proof.deploymentKey) {
          throw new Error("Released destruction receipt changed before retirement");
        }
      }
      assertStillDestroyed();
      if (!proof.outcome) {
        if (!options.packageID) throw new Error("The relocation retirement package is unavailable");
        await context.assertCurrent();
        if (assembly.kind === "storage_unit") {
          if (!options.storageSingletons) throw new Error("Cannot verify modular storage custody");
          await options.storageSingletons.assertRetirementCustodyClear({ ...assembly, status: 1, singletons: [] });
        }
        if (assembly.kind === "assembly" && require("./industryBlueprints").isIndustryFacilityType(assembly.typeId)) {
          if (!options.industry) throw new Error("Cannot verify Smart Industry escrow");
          await options.industry.assertRetirementCustodyClear(assembly);
        }
        const outcome = await context.chain.retireReleasedAssembly(assembly, proof.chainRevision, options.packageID,
          assertStillDestroyed);
        await context.assertCurrent();
        assertStillDestroyed();
        if ((outcome !== "retired" && !(outcome === "never-created" && proof.chainRevision === 0)) ||
            !acknowledgeReleasedAssemblyRetirement(itemID, outcome)) {
          throw new Error("Released assembly retirement could not be acknowledged");
        }
      }
      const { state } = context;
      const marker = state.relocationReleased?.[assembly.itemId];
      const temporary = state.temporaryStatuses?.[assembly.itemId];
      if (state.relocationReleased) delete state.relocationReleased[assembly.itemId];
      if (state.temporaryStatuses) delete state.temporaryStatuses[assembly.itemId];
      delete state.assemblies[assembly.itemId];
      try { context.save(); }
      catch (error) {
        state.assemblies[assembly.itemId] = assembly;
        if (marker !== undefined) state.relocationReleased[assembly.itemId] = marker;
        if (temporary !== undefined) state.temporaryStatuses[assembly.itemId] = temporary;
        throw error;
      }
    },
  };
}

/** Mirror game contents while changing chain status only for explicit lifecycle requests. */
export async function reconcileSuiAssemblies(snapshot: any, context: any, localItemIds: Set<string>) {
  await context.assertCurrent();
  await context.executor.recover();
  const failures = snapshot.errors.map((error: any) => error.message);
  const destructionReceipts = new Map<string, { outcome?: string }>(
    (context.relocationRetirements?.list() ?? []).map(receipt => [String(receipt.itemID), receipt]));
  for (const [itemId, receipt] of destructionReceipts) {
    if (!receipt.outcome && !context.state.assemblies[itemId]) {
      failures.push(`Assembly ${itemId} has no tracked identity for relocation retirement`);
    }
  }
  const ready: any[] = [];
  const statusRequests = new Map<string, string | null>();
  const temporary = context.state.temporaryStatuses ??= {};
  const syncFuel = (assembly: any) => context.syncFuel
    ? context.syncFuel(assembly) : context.chain.syncFuel(assembly);
  async function syncDesiredStatus(assembly: any) {
    if (context.statusAuthority && !statusRequests.has(assembly.itemId) && temporary[assembly.itemId] === undefined) return;
    if (context.statusAuthority && !statusRequests.has(assembly.itemId) && temporary[assembly.itemId] !== undefined) {
      assembly = { ...assembly, status: temporary[assembly.itemId] };
    }
    const intentID = statusRequests.get(assembly.itemId) ?? null;
    const assertCurrent = () => {
      if (context.statusAuthority && (context.getStatusIntent(assembly)?.id ?? null) !== intentID) {
        throw new Error(`Assembly ${assembly.itemId} status request changed during synchronization`);
      }
    };
    assertCurrent();
    await context.chain.syncStatus(assembly, assertCurrent);
    if (context.statusAuthority) {
      const confirmed = await context.chain.readAssembly(assembly);
      if (!confirmed || confirmed.online !== (assembly.status === 2)) throw new Error(`Assembly ${assembly.itemId} status was not confirmed`);
      await context.assertCurrent();
      if (localItemIds.has(assembly.itemId) && !context.projectStatus(assembly, assembly.status, intentID)) {
        throw new Error(`Assembly ${assembly.itemId} status request changed before confirmation was saved`);
      }
      statusRequests.delete(assembly.itemId);
      delete temporary[assembly.itemId];
      context.save();
    }
  }
  const attempt = async (label: string, action: () => Promise<unknown>) => {
    try { await action(); return true; }
    catch (error: any) {
      if (context.executor.hasPending()) throw error;
      failures.push(`${label}: ${error.message}`); return false;
    }
  };
  for (const assembly of snapshot.assemblies) {
    if (await attempt(assembly.itemId, async () => {
      if (destructionReceipts.has(assembly.itemId)) throw new Error("Assembly identity has a destruction receipt");
      if (assembly.kind !== "network_node" && !isDetachedNetworkBinding(assembly) &&
          !ready.some(a => a.itemId === assembly.networkNodeId && a.kind === "network_node")) {
        throw new Error("Parent Network Node has not synchronized successfully");
      }
      if (isDetachedNetworkBinding(assembly) && !await context.chain.readAssembly(assembly)) {
        throw new Error(`Detached assembly ${assembly.itemId} is missing from its World`);
      }
      await context.getCharacter(assembly.ownerId);
      // Persist the intended binding before an anchor can commit. This closes the
      // restart gap between an on-chain commit and saving its local identity.
      if (JSON.stringify(context.state.assemblies[assembly.itemId]) !== JSON.stringify(assembly)) {
        context.state.assemblies[assembly.itemId] = assembly;
        context.save();
      }
      if (context.statusAuthority) {
        let intent = context.getStatusIntent(assembly);
        const existing = await context.chain.readAssembly(assembly);
        if (!existing && !intent) intent = context.requestInitialStatus?.(assembly) ?? null;
        if (!existing && assembly.kind === "network_node") context.initializeFuel?.(assembly);
        if (intent || !existing) statusRequests.set(assembly.itemId, intent?.id ?? null);
      }
      await context.chain.ensureAssembly(assembly);
    })) ready.push(assembly);
  }
  const removed: any[] = [];
  const retirementNodes: any[] = [];
  for (const assembly of Object.values<AssemblySnapshot>(context.state.assemblies).filter(a => !localItemIds.has(a.itemId))
    .sort((a, b) => Number(a.kind === "network_node") - Number(b.kind === "network_node"))) {
    if (destructionReceipts.has(assembly.itemId)) {
      await attempt(`retire released ${assembly.itemId}`, () => context.relocationRetirements.retire(assembly, context));
      continue;
    }
    if (assembly.networkNodeId && context.state.relocationReleased?.[assembly.networkNodeId]) continue;
    if (context.state.relocationReleased?.[assembly.itemId]) {
      failures.push(`Assembly ${assembly.itemId} disappeared while released and requires relocation-aware retirement`);
      continue;
    }
    await attempt(`inspect removed ${assembly.itemId}`, async () => {
      let current;
      try { current = await context.chain.readAssembly(assembly); }
      catch (error: any) { if (error.code !== "CHAIN_ASSEMBLY_TOMBSTONE") throw error; }
      if (!current) {
        delete context.state.assemblies[assembly.itemId];
        context.save();
        return;
      }
      removed.push(assembly);
      if (context.statusAuthority) statusRequests.set(assembly.itemId, null);
      if (assembly.kind === "network_node") {
        const fuel = suiAssemblyFields(current.fields.fuel);
        const quantity = Number(fuel.quantity);
        if (!Number.isSafeInteger(quantity) || quantity < 0) throw new Error("Retired node fuel quantity is outside the local range");
        retirementNodes.push({ ...assembly, fuel: {
          quantity, typeId: Number(suiAssemblyOption(fuel.type_id) ?? 0),
          unitVolume: String(suiAssemblyOption(fuel.unit_volume) ?? 0),
        } });
      }
    });
  }
  const nodes = ready.filter(a => a.kind === "network_node");
  const fuelReady = new Set<string>();
  for (const node of [...nodes, ...retirementNodes]) {
    if (await attempt(node.itemId, async () => {
      if (node.fuel.quantity > 0) {
        const efficiency = context.fuelEfficiencies.get(node.fuel.typeId);
        if (efficiency === undefined) throw new Error(`No local fuel efficiency for type ${node.fuel.typeId}`);
        await context.chain.configureFuelEfficiency(node.fuel.typeId, efficiency);
      }
      // Stop the node and its connected assemblies atomically before mirroring
      // an exhausted tank. The chain adapter neutralizes the legacy burn clock.
      if (node.status === 1 && !context.fuelAuthority) await syncDesiredStatus(node);
      await syncFuel(node);
      if (node.status === 1 && context.fuelAuthority) await syncDesiredStatus(node);
    })) {
      fuelReady.add(node.itemId);
      if (node.status === 2 && nodes.includes(node)) await attempt(node.itemId, () => syncDesiredStatus(node));
    }
  }
  await attempt("gate links", () => context.contents.syncGateLinks([
    ...ready, ...removed.map(a => ({
      ...a,
      destinationGateId: null,
      destinationSolarSystemId: null,
      gateDistanceMeters: a.isCatapult ? null : a.gateDistanceMeters,
    })),
  ]));
  async function syncStorage(assembly: any) {
    if (assembly.kind !== "storage_unit" || isDetachedNetworkBinding(assembly) || !await context.contents.hasInventoryChanges(assembly)) return;
    const node = [...nodes, ...retirementNodes].find(n => n.itemId === assembly.networkNodeId);
    if (!node) throw new Error("Storage Network Node is not synchronized");
    if (!fuelReady.has(node.itemId)) throw new Error("Storage Network Node fuel is not synchronized");
    const needOnline = new Set<string>([node.itemId, assembly.itemId]);
    if (context.statusAuthority) {
      // Save restoration before a temporary online transaction can commit.
      // Restart recovery restores these states before importing chain observations.
      // Read again immediately before this operation: an external owner action
      // may have changed status since the beginning of the mirror pass.
      for (const target of [node, assembly]) {
        const current = await context.chain.readAssembly(target);
        if (!current) throw new Error(`Assembly ${target.itemId} disappeared before inventory synchronization`);
        if (current.online) needOnline.delete(target.itemId);
        if (!current.online) temporary[target.itemId] ??= statusRequests.has(target.itemId) ? target.status : 1;
      }
      await context.assertCurrent();
      context.save();
    }
    if (needOnline.has(node.itemId)) await context.chain.syncStatus({ ...node, status: 2 });
    if (needOnline.has(assembly.itemId)) await context.chain.syncStatus({ ...assembly, status: 2 });
    await context.contents.syncInventory(assembly);
  }
  for (const assembly of ready.filter(a => a.kind !== "network_node")) {
    await attempt(assembly.itemId, async () => {
      try {
        await syncStorage(assembly);
        if (assembly.kind === "storage_unit" && !isDetachedNetworkBinding(assembly) && await context.storageSingletons?.hasChanges(assembly)) {
          await context.storageSingletons.sync(assembly);
        }
      }
      finally { if (!context.executor.hasPending()) await syncDesiredStatus(assembly); }
    });
  }
  // Only remove verified identities this runtime tracked, never unrelated chain objects.
  for (const assembly of removed.sort((a, b) => Number(a.kind === "network_node") - Number(b.kind === "network_node"))) {
    await attempt(`remove ${assembly.itemId}`, async () => {
      if (assembly.kind === "network_node" && Object.values<any>(context.state.assemblies).some(a => a.networkNodeId === assembly.itemId)) {
        throw new Error("Dependent assemblies must finish removal before retiring their Network Node");
      }
      try {
        if (assembly.kind === "storage_unit") {
          const empty = { ...assembly, status: 1, inventory: [], singletons: [] };
          await syncStorage(empty);
          if (await context.storageSingletons?.hasChanges(empty)) await context.storageSingletons.sync(empty);
        }
      }
      finally { if (!context.executor.hasPending()) await context.chain.syncStatus({ ...assembly, status: 1 }); }
      if (assembly.kind === "network_node") {
        await syncFuel({ ...assembly, fuel: { typeId: 0, quantity: 0, unitVolume: "0" } });
      }
      await context.chain.removeAssembly(assembly);
      delete context.state.assemblies[assembly.itemId];
      delete temporary[assembly.itemId];
      context.save();
    });
  }
  for (const node of nodes) {
    if (fuelReady.has(node.itemId)) {
      await attempt(node.itemId, () => syncDesiredStatus(node));
      await attempt(node.itemId, () => syncFuel(node));
    }
  }
  context.state.updatedAt = new Date().toISOString();
  context.state.errors = failures;
  context.save();
  if (failures.length) throw new Error(failures.join("; "));
}

/** Called once by the native Frontier server after its persistent store is loaded. */
export async function reconcileSuiAssemblyRelocations(
  input: SuiAssemblySnapshotInput, context: {
    state: { assemblies?: Record<string, AssemblySnapshot>; relocationReleased?: Record<string, string>;
      temporaryStatuses?: Record<string, number> };
    save: () => void;
    chain: Pick<ReturnType<typeof createSuiAssemblyChain>, "relocateAssembly" | "deriveId">;
    executor: Pick<ReturnType<typeof createAssemblyTransactionExecutor>, "hasPending" | "getLastTransaction">;
  }, controls: {
    currentRelocationDeploymentKey: (typeID: number) => string | null;
    validDestination: (itemID: number, position: RelocationPosition) => RelocationDestinationResult;
    trackedNodeDependents: (itemID: number) => AssemblySnapshot[];
  },
) {
  const itemStore = require("../inventory/itemStore");
  const deploymentRuntime = require("./deploymentRuntime");
  const space = require("../../space/runtime");
  const { currentRelocationDeploymentKey, validDestination, trackedNodeDependents } = controls;
  const failures: string[] = [];
  for (const itemId of Object.keys(context.state.relocationReleased || {})) {
    const item = itemStore.findItemById(Number(itemId));
    if (item && getAssemblyRelocationState(item).phase === "anchored") {
      const retired = context.state.relocationReleased[itemId];
      delete context.state.relocationReleased[itemId];
      try { context.save(); }
      catch (error) { context.state.relocationReleased[itemId] = retired; throw error; }
    }
  }
  for (const item of Object.values<any>(input.items)) {
    const relocation = getAssemblyRelocationState(item);
    const intent = relocation.pendingChain;
    if (!intent || (relocation.phase !== "unanchoring" && relocation.phase !== "anchoring")) continue;
    const itemID = Number(item.itemID);
    const itemId = String(itemID);
    const label = `assembly:${itemId}:relocation:${intent.action}:${intent.operationID}`;
    let confirmed = false;
    try {
      if (intent.deploymentKey !== currentRelocationDeploymentKey(Number(item.typeID))) {
        throw new Error("Relocation deployment changed");
      }
      if (intent.action !== (relocation.phase === "unanchoring" ? "unanchor" : "anchor") ||
          !/^[0-9a-f-]{36}$/i.test(intent.operationID) ||
          intent.expectedChainRevision !== (relocation.chainRevision ?? 0)) {
        throw new Error("Invalid saved relocation intent");
      }
      const snapshot = buildSuiAssemblySnapshot(input, { includeStorageInventory: false, relocationItemId: itemId });
      const assembly = snapshot.assemblies[0];
      if (!assembly) throw new Error(snapshot.errors[0]?.message || "Assembly identity is unavailable");
      let submitting = false;
      function transactionFailed() {
        const receipt = context.executor.getLastTransaction();
        return receipt?.label === label && receipt.status === "failure";
      }
      const position = assembly.position;
      function assertIntentCurrent() {
        const latest = itemStore.findItemById(itemID);
        const latestState = getAssemblyRelocationState(latest);
        if (intent.deploymentKey !== currentRelocationDeploymentKey(Number(item.typeID)) ||
            !latest || latest.ownerID !== item.ownerID || latest.typeID !== item.typeID || latest.locationID !== item.locationID ||
            latestState.phase !== relocation.phase || latestState.revision !== relocation.revision ||
            latestState.pendingChain?.operationID !== intent.operationID ||
            latestState.pendingChain.deploymentKey !== intent.deploymentKey ||
            latestState.pendingChain.callPackageID !== intent.callPackageID ||
            latestState.pendingChain.expectedChainRevision !== intent.expectedChainRevision ||
            latestState.pendingChain.wasOnline !== intent.wasOnline ||
            latest.spaceState?.position?.x !== position.x || latest.spaceState?.position?.y !== position.y ||
            latest.spaceState?.position?.z !== position.z) throw new Error("Assembly relocation changed before confirmation");
      }
      function assertCanSubmit(connectedAssemblyIDs: readonly string[]) {
        if (transactionFailed()) throw Object.assign(new Error("Chain relocation was rejected"), { code: "ASSEMBLY_RELOCATION_CHAIN_REJECTED" });
        const clearance = validDestination(itemID, assembly.position);
        if (clearance.success === false) throw Object.assign(new Error(clearance.errorMsg), { code: clearance.errorMsg });
        if (intent.action === "anchor") {
          const definition = deploymentRuntime.getBuildDefinition(item.typeID);
          if (!definition) throw new Error("Assembly placement definition is unavailable");
          const scene = space.scenes.get(item.locationID);
          const entity = scene?.getEntityByID(itemID);
          let radius = deploymentRuntime.getFrontierAssemblyFootprintRadius(definition);
          if (entity?.kind === "deployable") {
            const footprint = validateSmartAssemblyRelocationFootprint(scene, entity, position, position, radius);
            if (footprint.success === false) throw Object.assign(new Error(footprint.errorMsg), { code: footprint.errorMsg });
            radius = footprint.footprintRadius;
          }
          // Deployed footprints are authoritative even when the scene is unloaded.
          const placement = deploymentRuntime.validateFrontierAssemblyClearance(item.locationID, definition, position, {
            ignoredItemID: itemID, footprintRadius: radius,
          });
          if (placement.success === false) throw Object.assign(new Error(placement.errorMsg), { code: placement.errorMsg });
        }
        if (deploymentRuntime.hasAssemblyOccupants(itemStore.findItemById(itemID), { preserveProduction: true }) ||
            require("./smartAssemblyRequestRuntime").hasClaimedRequestForAssembly(itemID) ||
            (assembly.kind === "network_node" && (
              require("./networkNodeEnergyHoldRuntime").getNetworkNodeHeldEnergy(itemID) > 0 ||
              require("./remoteSystemScanRuntime").hasActiveNetworkNodeScan(itemID)
            ))) {
          throw Object.assign(new Error("Assembly has an active commitment"), { code: "ASSEMBLY_OCCUPIED" });
        }
        if (assembly.kind === "network_node") {
          const tracked = new Set(trackedNodeDependents(itemID).map(child => normalizeSuiAddress(context.chain.deriveId(child.itemId))));
          if (connectedAssemblyIDs.some(id => !tracked.has(id))) {
            throw Object.assign(new Error("Network Node has an attachment with no verified game binding"), { code: "ASSEMBLY_OCCUPIED" });
          }
        }
        submitting = true;
      }
      function complete(chainRevision: number, errorMsg?: string) {
        const result = require("./smartAssemblyRelocationRuntime").completeSuiAssemblyRelocation(itemID, intent.operationID, { chainRevision, errorMsg });
        if (!result?.success) throw new Error(result?.errorMsg || "Relocation outcome could not be saved");
        if (!errorMsg && context.state.temporaryStatuses?.[itemId] !== undefined) {
          delete context.state.temporaryStatuses[itemId];
          context.save();
        }
        if ((intent.action === "anchor" && !errorMsg) || (intent.action === "unanchor" && errorMsg)) {
          delete context.state.relocationReleased[itemId];
          context.save();
        }
      }

      // Mark the row before submission so combat destruction during an
      // uncertain or confirmed release cannot trigger destructive retirement.
      context.state.relocationReleased ??= {};
      if (!context.state.relocationReleased[itemId]) {
        // An assembly can be released before the ordinary mirror has tracked it.
        // Keep the verified snapshot available if destruction removes the item row.
        const assemblies = context.state.assemblies;
        const addedAssembly = assemblies && !Object.hasOwn(assemblies, itemId);
        if (addedAssembly) assemblies[itemId] = assembly;
        context.state.relocationReleased[itemId] = intent.operationID;
        try { context.save(); }
        catch (error) {
          delete context.state.relocationReleased[itemId];
          if (addedAssembly) delete assemblies[itemId];
          throw error;
        }
      }
      try {
        const settlesTemporaryOnline = intent.action === "unanchor" && context.state.temporaryStatuses?.[itemId] !== undefined;
        const chainIntent = settlesTemporaryOnline ? { ...intent, wasOnline: true } : intent;
        const chainRevision = await context.chain.relocateAssembly(assembly, chainIntent, assertIntentCurrent, assertCanSubmit);
        confirmed = true;
        complete(chainRevision);
      } catch (error: any) {
        const confirmedSubmissionFailure = (submitting || error?.code === "ASSEMBLY_RELOCATION_CALL_PACKAGE_UNKNOWN") &&
          transactionFailed();
        if (!context.executor.hasPending() && (confirmedSubmissionFailure || ["ASSEMBLY_MUST_BE_OFFLINE", "ASSEMBLY_OCCUPIED",
          "NETWORK_NODE_CONNECTION_REQUIRED", "NETWORK_NODE_OUT_OF_RANGE", "ASSEMBLY_RELOCATION_CHAIN_REJECTED",
          "ASSEMBLY_RELOCATION_EXTENSION_ACTIVE", "ASSEMBLY_PLACEMENT_OCCUPIED"].includes(error?.code))) {
          complete(intent.expectedChainRevision, confirmedSubmissionFailure ? "ASSEMBLY_RELOCATION_CHAIN_REJECTED" : error.code);
        } else throw error;
      }
    } catch (error: any) {
      const receipt = context.executor.getLastTransaction();
      // A confirmed release may have freed the physical draw while its local
      // power reservation still has the pre-release accounting phase.
      if (context.executor.hasPending() || confirmed ||
          (receipt?.label === label && receipt.status === "success")) throw error;
      failures.push(`${itemId}: ${error?.message || error}`);
    }
  }
  return failures;
}

export function startSuiAssemblySync() {
  const config = require("../../config");
  if (!assemblySyncEnabled(process.env, config.clientCompatibilityProfile)) return null;
  const database = require("../../gameStore");
  const itemStore = require("../inventory/itemStore");
  const networkNodeFuelRuntime = require("./networkNodeFuelRuntime");
  const deploymentRuntime = require("./deploymentRuntime");
  const energyRuntime = require("./networkNodeEnergyRuntime");
  const characterState = require("../character/characterState");
  const npcPilotIdentityStore = require("../../space/npc/npcPilotIdentityStore")
    .getNpcPilotIdentityStore();
  const { TABLE, readStaticRows } = require("../_shared/referenceData");
  const log = require("../../utils/logger");
  const env = {
    ...process.env,
    EVEJS_CLIENT_BUILD: String(config.clientBuild),
    EVEJS_SUI_WORLD_CONFIG_PATH: process.env.EVEJS_SUI_WORLD_CONFIG_PATH ||
      path.resolve(__dirname, "../../../../_local/frontier-world", String(config.clientBuild), "world.private.json"),
  };
  const root = path.join(path.dirname(database._sqliteDbPath), "sui-assembly-sync");
  // O_EXCL prevents two servers from submitting different deltas to this runtime.
  const lockPath = path.join(root, "worker.lock");
  fs.mkdirSync(root, { recursive: true });
  if (fs.existsSync(lockPath)) {
    const pid = Number(fs.readFileSync(lockPath, "utf8"));
    if (!Number.isSafeInteger(pid) || pid <= 0) throw new Error("Invalid assembly sync worker lock");
    let active = true;
    try { process.kill(pid, 0); } catch (error: any) { if (error.code === "ESRCH") active = false; }
    if (active) throw new Error(`Assembly synchronization is already owned by process ${pid}`);
    fs.unlinkSync(lockPath);
  }
  fs.writeFileSync(lockPath, String(process.pid), { flag: "wx", mode: 0o600 });
  const supervisor = createSuiAssemblySupervisor({ log });
  let context: any = null;
  let lastSummary = "";
  trackedNetworkNodeBinding = itemId => {
    const current = readSyncedSuiWorldConfig(env);
    if (!context || context.supervisorGeneration !== supervisor.getGeneration() ||
        !current || !sameSuiAssemblyDeployment(current, context.synced)) return null;
    return context.state.assemblies[itemId]?.networkNodeId ?? null;
  };
  storageNetworkBindingDeployment = kind => {
    if (!context?.storageBindingDeploymentKey || context.supervisorGeneration !== supervisor.getGeneration()) return null;
    if (!context.supportedBindingFamilies.has(kind)) return null;
    const current = readSyncedSuiWorldConfig(env);
    return current && sameSuiAssemblyDeployment(current, context.synced) ? context.storageBindingDeploymentKey : null;
  };
  supplementalNetworkBindingSupported = kind => context?.additionalBindingFamilies.has(kind) === true;
  const industryEnv = () => ({ ...process.env, EVEJS_SUI_WORLD_CONFIG_PATH: env.EVEJS_SUI_WORLD_CONFIG_PATH });

  function currentRelocationDeploymentKey(typeID?: number) {
    if (!context?.relocationDeploymentKey || context.supervisorGeneration !== supervisor.getGeneration()) return null;
    const synced = readSyncedSuiWorldConfig(env);
    if (!synced || !sameSuiAssemblyDeployment(synced, context.synced)) return null;
    return context.travelTypeIDs.has(typeID) ? context.travelRelocationDeploymentKey as string | null
      : context.relocationDeploymentKey as string;
  }

  function trackedNodeDependents(nodeID: number) {
    return Object.values<AssemblySnapshot>(context.state.assemblies).filter(child => child.networkNodeId === String(nodeID));
  }

  function validDestination(itemID: number, position: RelocationPosition): RelocationDestinationResult {
    if (!position || ![position.x, position.y, position.z].every(Number.isFinite)) {
      return { success: false, errorMsg: "ASSEMBLY_RELOCATION_INVALID_POSE" };
    }
    const item = itemStore.findItemById(itemID);
    if (!item) return { success: false, errorMsg: "ASSEMBLY_NOT_FOUND" };
    if (!currentRelocationDeploymentKey(Number(item.typeID))) {
      return { success: false, errorMsg: "ASSEMBLY_RELOCATION_CHAIN_UNAVAILABLE" };
    }
    if (item.typeID === NETWORK_NODE_TYPE_ID) {
      const childIDs = new Set(trackedNodeDependents(itemID).map(child => Number(child.itemId)));
      for (const child of itemStore.listSystemSpaceItems(item.locationID)) {
        if (child.ownerID !== item.ownerID) continue;
        let info;
        try { info = JSON.parse(child.customInfo || "null"); }
        catch { continue; }
        if (Number(info?.evejsFrontierEnergy?.networkNodeID) === itemID) childIDs.add(child.itemID);
      }
      for (const childID of childIDs) {
        const child = itemStore.findItemById(childID);
        const p = child?.spaceState?.position;
        if (!child || !p || child.ownerID !== item.ownerID || child.locationID !== item.locationID ||
            isAssemblyRelocationSuspended(child) || ![p.x, p.y, p.z].every(Number.isFinite) ||
            deploymentRuntime.readConstructionState(child)?.assemblyStatus !== deploymentRuntime.ASSEMBLY_STATUS_OFFLINE) {
          return { success: false, errorMsg: "ASSEMBLY_OCCUPIED" };
        }
        if (Math.hypot(p.x - position.x, p.y - position.y, p.z - position.z) > NETWORK_NODE_RADIUS_METERS) {
          return { success: false, errorMsg: "NETWORK_NODE_OUT_OF_RANGE" };
        }
      }
    }
    const dock = context.state.assemblies[String(itemID)]?.networkNodeId;
    if (!dock) return { success: true };
    const node = itemStore.findItemById(Number(dock));
    const p = node?.spaceState?.position;
    if (!item || !node || isAssemblyRelocationSuspended(node) || node.ownerID !== item.ownerID ||
        node.locationID !== item.locationID || node.typeID !== NETWORK_NODE_TYPE_ID || !p ||
        ![p.x, p.y, p.z].every(Number.isFinite)) {
      return { success: false, errorMsg: "NETWORK_NODE_CONNECTION_REQUIRED" };
    }
    if (Math.hypot(p.x - position.x, p.y - position.y, p.z - position.z) > NETWORK_NODE_RADIUS_METERS) {
      return { success: false, errorMsg: "NETWORK_NODE_OUT_OF_RANGE" };
    }
    return { success: true };
  }

  function currentSnapshotInput(selected?: { items: any[]; tracked: AssemblySnapshot[] }): SuiAssemblySnapshotInput {
    const ownerIDs = selected ? [...new Set(selected.items.map(item => item.ownerID))] : characterState.listCharacterIDs();
    const pilots = selected ? ownerIDs.map(id => npcPilotIdentityStore.get(id)).filter(Boolean) : npcPilotIdentityStore.list();
    const npcCharacters = pilots.map((pilot: any) => ({
      // Snapshot normalization requires an account ID, but NPC signer
      // selection below is keyed by the pilot ledger and never derives a
      // player account key from this compatibility value.
      accountId: pilot.characterID,
      gameCharacterId: pilot.characterID,
      characterName: pilot.characterName,
    }));
    return {
      items: selected?.items ?? itemStore.getAllItems(),
      characters: [
        ...ownerIDs.flatMap((id: number) => {
          const character = characterState.getCharacterRecord(id);
          return character ? [{ ...character, characterID: id }] : [];
        }),
        ...npcCharacters,
      ],
      components: readStaticRows(TABLE.SPACE_COMPONENTS_BY_TYPE),
      itemTypes: readStaticRows(TABLE.ITEM_TYPES), solarSystems: readStaticRows(TABLE.SOLAR_SYSTEMS),
      getStorageSingletonUnitVolume: [3712181, 3767371].includes(Number(config.clientBuild))
        ? itemStore.getInventoryItemUnitVolume : undefined,
      networkNodeBindings: Object.fromEntries((selected?.tracked ?? Object.values<AssemblySnapshot>(context?.state.assemblies || {}))
        .filter(a => a.networkNodeId).map(a => [a.itemId, a.networkNodeId])),
      storageNetworkBindingDeploymentKey: getSuiStorageNetworkBindingDeploymentKey(),
      turretNetworkBindingDeploymentKey: getSuiStorageNetworkBindingDeploymentKey("turret"),
      gateNetworkBindingDeploymentKey: getSuiStorageNetworkBindingDeploymentKey("gate"),
      industryNetworkBindingDeploymentKey: getSuiStorageNetworkBindingDeploymentKey("industry"),
    };
  }

  function inventoryFingerprint(assembly: any) {
    return JSON.stringify(assembly && {
      itemId: assembly.itemId, typeId: assembly.typeId, ownerId: assembly.ownerId,
      status: assembly.status, networkNodeId: assembly.networkNodeId,
      networkBindingRevision: assembly.networkBindingRevision,
      chainRelocationRevision: assembly.chainRelocationRevision,
      inventory: assembly.inventory, singletons: assembly.singletons, singletonCapacity: assembly.singletonCapacity,
    });
  }

  async function makeContext(synced: SuiWorldSyncConfig, snapshot: any) {
    const relocationDeployment = readRelocationDeployment(env, synced);
    const industryDeployment = readSuiIndustryDeployment(synced, industryEnv());
    const accessDeployment = readSuiNpcWorldConfig(synced, industryEnv());
    const singletonDeployment = readSuiStorageSingletonDeployment(synced);
    if (!synced.sourceWorkspace) throw new Error("Assembly synchronization requires FrontierWorld.ps1 sync deployment artifacts");
    const contracts = path.join(synced.sourceWorkspace, "world-contracts");
    const deployment = JSON.parse(fs.readFileSync(path.join(contracts, "deployments/localnet/extracted-object-ids.json"), "utf8"));
    const publication = JSON.parse(fs.readFileSync(path.join(contracts, "deployments/localnet/world_package.json"), "utf8"));
    const changes = publication.objectChanges || publication.object_changes || [];
    const locationRegistryId = deployment.world.locationRegistry || changes.find((change: any) =>
      change.type === "created" && change.objectType === `${synced.packageId}::location::LocationRegistry`)?.objectId;
    if (!locationRegistryId) throw new Error("Deployed LocationRegistry was not found");
    const world = {
      packageId: synced.packageId, objectRegistryId: synced.objectRegistryId, adminAclId: synced.adminAclId,
      gate: synced.gate, turret: synced.turret,
      energyConfigId: deployment.world.energyConfig, fuelConfigId: deployment.world.fuelConfig,
      gateConfigId: deployment.world.gateConfig, serverAddressRegistryId: deployment.world.serverAddressRegistry,
      locationRegistryId,
      catapultPackageId: accessDeployment.catapultPackageId,
      catapultTypeOrigin: accessDeployment.catapultTypeOrigin,
      catapultRegistryId: accessDeployment.catapultRegistryId,
      relocation: relocationDeployment ? { packageId: relocationDeployment.packageId, typeOrigin: relocationDeployment.typeOrigin,
        gatePackageId: relocationDeployment.gatePackageId,
        travelTypeOrigin: relocationDeployment.travelTypeOrigin,
        gateRouteTypeOrigin: relocationDeployment.gateRouteTypeOrigin,
        catapultTravelTypeOrigin: relocationDeployment.catapultTravelTypeOrigin } : undefined,
    };
    const rpcUrl = SUI_GRPC_BASE_URL;
    const rpcDeadlineMs = Math.max(1_000, Number(process.env.EVEJS_SUI_ASSEMBLY_RPC_TIMEOUT_MS) || 10_000);
    const client = supervisor.createSuiGrpcClient(rpcUrl, rpcDeadlineMs);
    const locationRegistry = await client.getObject({ objectId: locationRegistryId });
    if (normalizeStructTag(locationRegistry.object.type) !== normalizeStructTag(`${synced.packageId}::location::LocationRegistry`)) {
      throw new Error("The deployed LocationRegistry does not exist on the current chain");
    }
    const travel = world.relocation?.travelTypeOrigin && world.relocation;
    let travelSponsorship: { gatePackageId: string; catapultPackageId: string } | null = null;
    if (travel) {
      const gatePackageId = travel.gatePackageId ?? travel.packageId;
      if (!world.catapultPackageId || !world.catapultTypeOrigin || !world.catapultRegistryId) {
        throw new Error("Travel relocation requires the upgraded Catapult deployment on the current world");
      }
      if (synced.travelRelocation && (world.catapultPackageId !== synced.travelRelocation.catapultPackageId ||
          world.catapultRegistryId !== normalizeSuiAddress(deployment.features.catapult.registryId))) {
        throw new Error("Catapult call package and registry must match the synchronized travel deployment");
      }
      const keyFunctions = [["travel_status_key", "TravelStatusKey"], ["travel_relocation_key", "TravelRelocationKey"]];
      await Promise.all([
        ...keyFunctions.map(async ([name, key]) => {
          const { function: { returns } } = await client.getMoveFunction({ packageId: gatePackageId, moduleName: "gate", name });
          const [result] = returns;
          const type = result?.body.$kind === "datatype" ? result.body.datatype.typeName : null;
          if (returns.length !== 1 || result.reference !== null || !type ||
              normalizeStructTag(type) !== `${travel.travelTypeOrigin}::gate::${key}`) {
            throw new Error(`The deployed Gate ${name} does not match the configured travel relocation type origin`);
          }
        }),
        client.getMoveFunction({ packageId: gatePackageId, moduleName: "gate", name: "release_for_travel_relocation" }),
        client.getMoveFunction({ packageId: world.catapultPackageId, moduleName: "catapult", name: "jump_at_travel_revisions" }),
      ]);
      travelSponsorship = { gatePackageId, catapultPackageId: world.catapultPackageId };
    }
    const adminSigner = Ed25519Keypair.fromSecretKey(synced.adminPrivateKey);
    let characters = new Map<number, any>(snapshot.characters.map((character: any) => [character.gameCharacterId, character]));
    const statePath = path.join(root, `${synced.chainId}-${synced.packageId}.state.json`);
    const state: any = fs.existsSync(statePath) ? JSON.parse(fs.readFileSync(statePath, "utf8")) : { assemblies: {} };
    async function assertCurrent() {
      const current = readSyncedSuiWorldConfig(env);
      if (!current || !sameSuiAssemblyDeployment(current, synced) ||
          (await readLiveSuiChainIdentifier(client)).toLowerCase() !== synced.chainId) {
        throw new Error("Sui deployment changed; run FrontierWorld.ps1 sync before retrying assemblies");
      }
      assertSuiIndustryDeploymentCurrent(industryDeployment, current, industryEnv());
      assertSuiNpcWorldConfigCurrent(accessDeployment, current, industryEnv());
    }
    function localCharacter(ownerId: number) {
      const current = characterState.getCharacterRecord(ownerId);
      if (current) return characters.get(ownerId) || {
        accountId: current.accountId ?? current.accountID,
        gameCharacterId: ownerId, characterName: current.characterName ?? current.name,
      };
      const pilot = npcPilotIdentityStore.get(ownerId);
      if (!pilot) return null;
      return characters.get(ownerId) || {
        accountId: ownerId,
        gameCharacterId: ownerId,
        characterName: pilot.characterName,
        npcPilot: pilot,
      };
    }
    function getSigner(ownerId: number) {
      const pilot = npcPilotIdentityStore.get(ownerId);
      if (pilot) {
        if (pilot.sui?.status !== "confirmed") {
          throw new Error(`NPC Character ${ownerId} Sui profile is not confirmed`);
        }
        const signer = resolveLocalNpcFactionSuiSigner(pilot.factionKey, "dev");
        const expected = pilot.sui?.walletAddress || pilot.sui?.identity?.walletAddress;
        if (!expected || normalizeSuiAddress(expected) !== normalizeSuiAddress(signer.toSuiAddress())) {
          throw new Error(`NPC Character ${ownerId} faction wallet binding changed`);
        }
        return signer;
      }
      const character = localCharacter(ownerId);
      if (!character) throw new Error(`Local Character ${ownerId} is missing`);
      if (!Number.isSafeInteger(Number(character.accountId)) || Number(character.accountId) <= 0) throw new Error(`Local Character ${ownerId} account is invalid`);
      const seed = createHash("sha512").update(`dev:${character.accountId}`, "utf8").digest("hex");
      return Ed25519Keypair.deriveKeypairFromSeed(seed);
    }
    const journalPath = path.join(root, `${synced.chainId}-${synced.packageId}.transactions.json`);
    const journalStore = await supervisor.openJournal(journalPath, synced.chainId, synced.packageId);
    const executor = createAssemblyTransactionExecutor({
      client, chainId: synced.chainId, packageId: synced.packageId, adminSigner, getSigner,
      getFactionGasSigner: ownerId => {
        const pilot = npcPilotIdentityStore.get(ownerId);
        if (!pilot) return null;
        if (pilot.sui?.status !== "confirmed" || !pilot.sui?.npcProfileObjectId ||
            pilot.sui?.chainId !== synced.chainId) {
          throw new Error(`NPC Character ${ownerId} has no confirmed faction wallet on this chain`);
        }
        return getSigner(ownerId);
      },
      assertCurrent,
      travelSponsorship: () => travelSponsorship,
      journalPath, journalStore,
      onCommitted: (digest, label) => log.info(`[SuiAssemblySync] ${label}: ${digest}`),
      reconcileSponsored: async (metadata, digest) => {
        if (metadata.kind === STORAGE_BINDING_TRANSACTION) await storageBindingRuntime.reconcileSponsored(context, metadata, digest);
        else deploymentRuntime.reconcileSponsoredAssemblyState(metadata);
      },
      reconcileSponsoredFailure: (metadata, digest) => {
        if (metadata.kind === STORAGE_BINDING_TRANSACTION) storageBindingRuntime.reconcileSponsoredFailure(context, metadata, digest);
      },
      reconcileCommitted: async label => {
        // A confirmed lifecycle transaction may have reserved or released energy.
        // Until it is reread, the previous observation cannot authorize new use.
        energyRuntime.clearSuiNetworkNodeEnergy();
        const match = /^assembly:(\d+):fuel:([^:]+)$/.exec(label);
        if (match) networkNodeFuelRuntime.acknowledgeSuiNetworkNodeFuel(Number(match[1]), match[2]);
      },
    });
    let snapshotItemIds = new Set<string>();
    let snapshotNodeStatuses = new Map<string, number>();
    const deploymentKey = `${synced.chainId}:${synced.packageId}:${synced.objectRegistryId}`;
    const relocationDeploymentKey = relocationDeployment
      ? `${deploymentKey}:${synced.adminAclId}:${relocationDeployment.typeOrigin}` : null;
    const travelRelocationDeploymentKey = relocationDeploymentKey && travelSponsorship
      ? `${relocationDeploymentKey}:travel:${travel!.travelTypeOrigin}` : null;
    const relocationTypeIDs = new Set<number>();
    const travelTypeIDs = new Set<number>();
    const turretTypeIDs = new Set<number>();
    for (const row of readStaticRows(TABLE.SPACE_COMPONENTS_BY_TYPE)) {
      if (Number(row.smartDeployable?.createOnChain) !== 1) continue;
      const typeID = Number(row.typeID ?? row._key);
      if (row.smartGate) travelTypeIDs.add(typeID);
      if (row.smartTurret) turretTypeIDs.add(typeID);
      const optedIn = relocationDeployment?.typeIDs.has(typeID) ||
        (row.smartGate && relocationDeployment?.localTravelTypeIDs.has(typeID));
      if (optedIn && (!row.smartGate || travelRelocationDeploymentKey)) {
        relocationTypeIDs.add(typeID);
      }
    }

    function assertAssemblyAnchored(assembly: Pick<AssemblySnapshot, "itemId" | "networkNodeId">, allowMissing = false) {
      const item = itemStore.findItemById(Number(assembly.itemId));
      const node = assembly.networkNodeId ? itemStore.findItemById(Number(assembly.networkNodeId)) : null;
      if ((!item && (!allowMissing || state.relocationReleased?.[assembly.itemId])) ||
          isAssemblyRelocationSuspended(item) || isAssemblyRelocationSuspended(node) ||
          (!node && assembly.networkNodeId && state.relocationReleased?.[assembly.networkNodeId])) {
        throw Object.assign(new Error("Assembly and its Network Node must be anchored"), {
          code: "ASSEMBLY_RELOCATION_NOT_ANCHORED",
        });
      }
    }

    const chain = createSuiAssemblyChain({ client, world, execute: executor.execute, tenant: "dev", fuelAuthority: true,
      assertAssemblyAnchored,
      getRelocationPowerBudget(assembly, observed) {
        const nodeID = Number(assembly.networkNodeId);
        const reserved = energyRuntime.getNetworkNodeRelocationReservedEnergy(nodeID, Number(assembly.itemId), observed);
        return { reserved, required: assembly.energyRequired ?? 0 };
      },
      assertFuelSnapshotCurrent(assembly) {
        assertAssemblyAnchored(assembly, true);
        // Retiring nodes intentionally have no local item. Live snapshot nodes
        // must retain their quantity throughout asynchronous transaction builds.
        if (!snapshotItemIds.has(assembly.itemId)) return;
        const item = itemStore.findItemById(Number(assembly.itemId));
        if (!item) throw new Error(`Network node ${assembly.itemId} was removed during synchronization; retry the current snapshot`);
        if (Number(item.ownerID) !== assembly.ownerId ||
            deploymentRuntime.readConstructionState(item)?.assemblyStatus !== snapshotNodeStatuses.get(assembly.itemId)) {
          throw new Error(`Network node ${assembly.itemId} state changed during synchronization; retry the current snapshot`);
        }
        const fuel = networkNodeFuelRuntime.readNetworkNodeFuelState(item);
        if ((networkNodeFuelRuntime.readSuiNetworkNodeFuelIntent(item)?.id ?? null) !== (assembly.fuelIntent?.id ?? null)) {
          throw new Error(`Network node ${assembly.itemId} fuel transfer changed during synchronization`);
        }
        if (fuel.quantity !== assembly.fuel.quantity ||
            (fuel.quantity > 0 && fuel.typeID !== assembly.fuel.typeId)) {
          throw new Error(`Network node ${assembly.itemId} fuel changed during synchronization; retry the current snapshot`);
        }
      },
    });
    async function getCharacter(ownerId: number, allowCreate = true) {
      const local = localCharacter(ownerId);
      if (!local) throw new Error(`Local Character ${ownerId} is missing`);
      const pilot = npcPilotIdentityStore.get(ownerId);
      if (pilot) {
        if (pilot.sui?.status !== "confirmed" || !pilot.sui?.npcProfileObjectId) {
          throw new Error(`NPC Character ${ownerId} Sui profile is not confirmed`);
        }
        const identity = prepareSuiNpcCharacterIdentity({
          gameCharacterId: pilot.characterID,
          characterName: pilot.characterName,
          factionKey: pilot.factionKey,
        }, { world: { ...world, tenant: "dev", tribeId: 100 } });
        const confirmedCharacterID = pilot.sui.characterObjectId || pilot.sui.identity?.characterObjectId;
        const confirmedWallet = pilot.sui.walletAddress || pilot.sui.identity?.walletAddress;
        if (!confirmedCharacterID || !confirmedWallet ||
            normalizeSuiAddress(identity.characterObjectId) !== normalizeSuiAddress(confirmedCharacterID) ||
            normalizeSuiAddress(identity.walletAddress) !== normalizeSuiAddress(confirmedWallet)) {
          throw new Error(`NPC Character ${ownerId} identity differs from its confirmed profile`);
        }
        const object = await readAssemblyMoveObject(client, identity.characterObjectId);
        const fields = object!.json;
        if (normalizeStructTag(object!.type) !== normalizeStructTag(`${world.packageId}::character::Character`) ||
            normalizeSuiAddress(fields?.character_address) !== normalizeSuiAddress(identity.walletAddress) ||
            String(suiAssemblyFields(fields?.key)?.id ?? suiAssemblyFields(fields?.key)?.item_id) !== String(ownerId) ||
            suiAssemblyFields(fields?.key)?.tenant !== "dev") {
          throw new Error(`On-chain NPC Character ${ownerId} does not match its confirmed profile`);
        }
        return { id: identity.characterObjectId, address: identity.walletAddress, ownerCapId: fields.owner_cap_id };
      }
      const identity = prepareSuiCharacterIdentity(local, { world: { ...world, tenant: "dev", tribeId: 100 } });
      let object = await readAssemblyMoveObject(client, identity.characterObjectId, true);
      if (allowCreate && !object) {
        await executor.execute(`create Character ${ownerId}`, createSuiCharacterTransaction(identity));
        object = await readAssemblyMoveObject(client, identity.characterObjectId);
      }
      const fields = object?.json;
      if (!object || normalizeStructTag(object.type) !== normalizeStructTag(`${world.packageId}::character::Character`) ||
          normalizeSuiAddress(fields?.character_address) !== normalizeSuiAddress(identity.walletAddress) ||
          String(suiAssemblyFields(fields?.key)?.id ?? suiAssemblyFields(fields?.key)?.item_id) !== String(ownerId) || suiAssemblyFields(fields?.key)?.tenant !== "dev") {
        throw new Error(`On-chain Character ${ownerId} does not match its local account`);
      }
      return { id: identity.characterObjectId, address: identity.walletAddress, ownerCapId: fields.owner_cap_id };
    }
    function assertInventorySnapshotCurrent(assembly) {
      const latest = buildSuiAssemblySnapshot(currentSnapshotInput()).assemblies.find(a => a.itemId === assembly.itemId);
      // Retirement deliberately empties the inventories of locally removed units.
      if (!latest && !itemStore.findItemById(Number(assembly.itemId)) &&
          !assembly.inventory?.length && !assembly.singletons?.length) return;
      if (inventoryFingerprint(latest) !== inventoryFingerprint(assembly)) {
        throw new Error(`Storage ${assembly.itemId} inventory changed during synchronization; retry the current snapshot`);
      }
    }
    const storageBinding = [3712181, 3767371].includes(Number(config.clientBuild)) &&
      world.serverAddressRegistryId && world.energyConfigId
      ? createSuiStorageNetworkBinding({ client, world, deriveId: chain.deriveId, tenant: "dev", serverSigner: adminSigner }) : null;
    const supportedBindingFamilies = new Set<NetworkBindingAssemblyKind>();
    const additionalBindingFamilies = new Set<NetworkBindingAssemblyKind>();
    if (storageBinding) await probeBindingFamilies(storageBinding, supportedBindingFamilies, additionalBindingFamilies);
    const storageBindingDeploymentKey = supportedBindingFamilies.size ? deploymentKey : null;
    const contents = createSuiAssemblyContents({ client, world, chain, execute: executor.execute, serverSigner: adminSigner, getCharacter,
      assertGateSnapshotCurrent(assembly) {
        const latest = buildSuiAssemblySnapshot(currentSnapshotInput()).assemblies.find(a => a.itemId === assembly.itemId);
        // Retirement deliberately unlinks an item removed from the local store.
        if (!latest && !itemStore.findItemById(Number(assembly.itemId)) && !assembly.destinationGateId) return;
        if (gateFingerprint(latest) !== gateFingerprint(assembly)) {
          throw new Error(`Gate ${assembly.itemId} changed during synchronization; retry the current snapshot`);
        }
      },
      assertInventorySnapshotCurrent,
    });
    const storageSingletons = singletonDeployment && createSuiStorageSingletons({
      client, deployment: singletonDeployment, adminAddress: adminSigner.toSuiAddress(),
      execute: executor.execute, assertSnapshotCurrent: assertInventorySnapshotCurrent,
    });
    const industry = createSuiIndustryChain({ client, world, chain, tenant: "dev", execute: executor.execute,
      industryPackageId: industryDeployment.industryPackageId,
      industryTypeOrigin: industryDeployment.industryTypeOrigin,
      industryRegistryId: industryDeployment.industryRegistryId,
      assertSnapshotCurrent(facility) {
        assertAssemblyAnchored({ itemId: facility.itemId, networkNodeId: state.assemblies[facility.itemId]?.networkNodeId ?? null });
        const latest = buildSuiIndustrySnapshot(itemStore.getAllItems()).facilities.find(f => f.itemId === facility.itemId);
        if (industryFingerprint(latest) !== industryFingerprint(facility)) {
          throw new Error(`Industry ${facility.itemId} changed during synchronization; retry the current snapshot`);
        }
      },
    });
    const accessVerifier = createSuiAssemblyAccessGrantVerifier({
      client,
      world: {
        packageId: accessDeployment.accessPackageId,
        typeOrigin: accessDeployment.accessTypeOrigin,
        worldPackageId: synced.packageId,
        objectRegistryId: synced.objectRegistryId,
        accessRegistryId: accessDeployment.accessRegistryId,
        tenant: "dev",
      },
    });
    await assertCurrent();
    return {
      synced, world, client, adminSigner, chain, contents, storageSingletons, industry, industryDeployment, accessDeployment,
      accessVerifier, executor, state, assertCurrent, getCharacter, storageBinding, storageBindingDeploymentKey, additionalBindingFamilies,
      getLocalPlayerSigner: Number(config.clientBuild) === 3767371 ? (ownerId: number, session: any) => {
        if (npcPilotIdentityStore.get(ownerId)) return null;
        const accountID = Number(session?.userid);
        const isCurrent = () => {
          const current = characterState.peekCharacterRecord(ownerId);
          return Number(session?.characterID || session?.charid) === ownerId &&
            Number.isSafeInteger(accountID) && accountID > 0 && Number(session?.userid) === accountID &&
            Number(current?.accountId ?? current?.accountID) === accountID &&
            Number(localCharacter(ownerId)?.accountId) === accountID;
        };
        return isCurrent() ? { signer: getSigner(ownerId), isCurrent } : null;
      } : undefined,
      relocationRetirements: createReleasedAssemblyRetirementRunner({
        packageID: relocationDeployment?.retirementPackageId, currentRelocationDeploymentKey, storageSingletons, industry,
      }),
      supportedBindingFamilies,
      relocationDeploymentKey, relocationTypeIDs, travelRelocationDeploymentKey, travelTypeIDs, turretTypeIDs,
      storageBindingProbeAt: Date.now() + 30_000,
      storageBindingKey: deploymentKey,
      supervisorGeneration: journalStore.generation,
      statusAuthority: true,
      fuelAuthority: true,
      initializeFuel(assembly: any) {
        assembly.fuelIntent = networkNodeFuelRuntime.initializeSuiNetworkNodeFuel(Number(assembly.itemId), deploymentKey) ?? undefined;
      },
      projectFuel(assembly: any, fuel: any) {
        return networkNodeFuelRuntime.projectSuiNetworkNodeFuel(Number(assembly.itemId), fuel, deploymentKey);
      },
      projectEnergy(assembly: any, energy: any) {
        energyRuntime.projectSuiNetworkNodeEnergy(Number(assembly.itemId), energy);
      },
      clearEnergy(assembly: any) {
        energyRuntime.clearSuiNetworkNodeEnergy(Number(assembly.itemId));
      },
      clearCreationResourceObservation(assembly: AssemblySnapshot) {
        energyRuntime.clearSuiCreationResourceObservation(Number(assembly.itemId));
      },
      projectCreationResourceObservation(assembly: AssemblySnapshot, state: SuiAssemblyChainObject) {
        if (require("./smartAssemblyResourcePilot3712181").isSmartNetworkResourcePilotEnabled()) {
          energyRuntime.projectSuiCreationResourceObservation(assembly, state, deploymentKey);
        }
      },
      async syncFuel(assembly: any) {
        const item = itemStore.findItemById(Number(assembly.itemId));
        if (!item) {
          // Retirement is an explicit removal, so drain the current chain reserve.
          if (assembly.fuel.quantity !== 0) return;
          const fuel = await chain.readFuelState(assembly);
          if (fuel.quantity > 0) await chain.syncFuel({ ...assembly, fuelIntent: {
            id: "retire", typeID: fuel.typeID, quantityDelta: -fuel.quantity,
          } });
          return;
        }
        assembly.fuelIntent = networkNodeFuelRuntime.readSuiNetworkNodeFuelIntent(item) ?? undefined;
        await chain.syncFuel(assembly);
        delete assembly.fuelIntent;
        const fuel = await chain.readFuelState(assembly);
        await assertCurrent();
        const current = itemStore.findItemById(Number(assembly.itemId));
        if (!current || Number(current.ownerID) !== assembly.ownerId || Number(current.typeID) !== assembly.typeId ||
            Number(current.locationID) !== assembly.solarSystemId || networkNodeFuelRuntime.readSuiNetworkNodeFuelIntent(current)) {
          throw new Error(`Network node ${assembly.itemId} changed before its confirmed fuel could be saved`);
        }
        const updated = networkNodeFuelRuntime.projectSuiNetworkNodeFuel(Number(assembly.itemId), fuel, deploymentKey);
        const local = networkNodeFuelRuntime.readNetworkNodeFuelState(updated);
        assembly.fuel = { typeId: local.typeID, quantity: local.quantity, unitVolume: local.quantity > 0 ? fuel.unitVolume : "0" };
      },
      requestInitialStatus(assembly: any) { return deploymentRuntime.recordInitialSuiAssemblyState(assembly); },
      getStatusIntent(assembly: any) { return readSuiAssemblyStatusIntent(itemStore.findItemById(Number(assembly.itemId))); },
      projectStatus(assembly: any, status: number, intentID: string | null = null, cancelUnfuelledOnlineIntent = false) {
        const applied = deploymentRuntime.reconcileSuiAssemblyState(assembly, status, intentID, cancelUnfuelledOnlineIntent);
        if (applied && assembly.kind === "network_node") snapshotNodeStatuses.set(assembly.itemId, status);
        return applied;
      },
      async simulateSponsored(bytes: string) {
        const result = await client.simulateTransaction({ transaction: Buffer.from(bytes, "base64") });
        if (result.$kind !== "Transaction" || !result.Transaction.status.success) {
          throw Object.assign(new Error("Assembly state changed or the sponsored transaction cannot execute"), { code: "ASSEMBLY_STATE_CHANGED" });
        }
      },
      fuelEfficiencies: new Map(require("./networkNodeFuelRuntime").getNetworkNodeFuelConfig().map((entry: any) => [entry.typeID, entry.efficiency])),
      setCharacters(rows: any[]) { characters = new Map(rows.map(character => [character.gameCharacterId, character])); },
      setSnapshotItemIds(ids: Set<string>, assemblies: any[]) {
        snapshotItemIds = ids;
        snapshotNodeStatuses = new Map(assemblies.filter(a => a.kind === "network_node").map(a => [a.itemId, a.status]));
      },
      save() { atomicJson(statePath, state); },
    };
  }

  async function restoreTemporaryStatuses(requestedIDs?: readonly number[]) {
    if (!Object.keys(context.state.temporaryStatuses || {}).length) return;
    await restoreSuiAssemblyTemporaryStatuses(context, currentSnapshotInput(), itemStore.findItemById, requestedIDs);
  }

  async function refreshChainStates(assemblyID?: number, options: SuiAssemblyStateOptions & { settleFuel?: boolean } = {}) {
    await refreshSuiAssemblyChainStates(context, currentSnapshotInput, assemblyID, options);
  }

  const worker = createAssemblySyncWorker({
    admission: supervisor,
    maxPending: Math.max(1, Number(process.env.EVEJS_SUI_ASSEMBLY_MAX_PENDING) || 64),
    report: (message) => log.warn(`[SuiAssemblySync] ${message}`),
    async reconcile() {
      const synced = readSyncedSuiWorldConfig(env);
      if (!synced) {
        clearTravelRoutePresentation();
        clearAssemblyEnergyConfig();
        energyRuntime.clearSuiNetworkNodeEnergy();
        throw new Error("Run FrontierWorld.ps1 sync to enable automatic Smart Assembly synchronization");
      }
      const industryDeployment = readSuiIndustryDeployment(synced, industryEnv());
      if (!context || context.supervisorGeneration !== supervisor.getGeneration() ||
          !sameSuiAssemblyDeployment(synced, context.synced) ||
          context.industryDeployment.fingerprint !== industryDeployment.fingerprint ||
          context.accessDeployment.fingerprint !== readSuiNpcWorldConfig(synced, industryEnv()).fingerprint) {
        clearTravelRoutePresentation();
        clearAssemblyEnergyConfig();
        energyRuntime.clearSuiNetworkNodeEnergy();
        context = await makeContext(synced, { characters: [] });
      }
      if (context.storageBinding && context.additionalBindingFamilies.size < NETWORK_BINDING_ASSEMBLY_KINDS.length &&
          Date.now() >= context.storageBindingProbeAt) {
        context.storageBindingProbeAt = Date.now() + 30_000;
        await probeBindingFamilies(context.storageBinding, context.supportedBindingFamilies, context.additionalBindingFamilies);
        if (context.supportedBindingFamilies.size) context.storageBindingDeploymentKey = context.storageBindingKey;
      }
      // Recover and apply any confirmed owner operation BEFORE capturing the
      // mirror snapshot, otherwise stale local status would undo the wallet action.
      try { await context.executor.recover(); }
      catch (error) {
        const receipt = context.executor.getLastTransaction();
        // A definitive failed relocation needs local rollback, and a failed
        // retirement needs fresh custody checks. Unknown outcomes stay pending.
        if (context.executor.hasPending() || receipt?.status !== "failure" ||
            !/^assembly:\d+:(?:relocation:(?:unanchor|anchor):|retire-released:\d+$)/.test(receipt.label)) throw error;
      }
      if (hasSponsoredOffer()) return;
      await restoreTemporaryStatuses();
      const relocationFailures = await reconcileSuiAssemblyRelocations(currentSnapshotInput(), context, {
        currentRelocationDeploymentKey, validDestination, trackedNodeDependents,
      });
      await refreshChainStates(undefined, { settleFuel: true });
      // Replace the shared cache only after a complete successful read. A
      // transient RPC failure preserves the last valid table for this world.
      await context.assertCurrent();
      const energyRequirements = await context.chain.readEnergyRequirements();
      await context.assertCurrent();
      assertAssemblyEnergyConfigMatches(
        energyRequirements,
        synced.assemblyEnergy,
        readStaticRows(TABLE.SPACE_COMPONENTS_BY_TYPE),
        Number(config.clientBuild),
      );
      setAssemblyEnergyConfig(energyRequirements, {
        energyConfigID: context.world.energyConfigId, chainId: synced.chainId,
      });
      networkNodeFuelRuntime.settleAllNetworkNodeFuel(Date.now());
      const snapshotInput = currentSnapshotInput();
      let rawItems = snapshotInput.items;
      const depletedDependents = findFuelDepletedAssemblyIds(snapshotInput);
      for (const itemId of depletedDependents) {
        const result = deploymentRuntime.offlineAssemblyForFuelDepletion(Number(itemId));
        if (!result?.success) throw new Error(`Could not offline assembly ${itemId} after fuel depletion: ${result?.errorMsg || "unknown failure"}`);
      }
      if (depletedDependents.length) snapshotInput.items = rawItems = itemStore.getAllItems();
      const snapshot = buildSuiAssemblySnapshot(snapshotInput);
      context.setCharacters(snapshot.characters);
      const localItemIds = new Set<string>(Object.values<any>(rawItems).map(item => String(item.itemID)));
      context.setSnapshotItemIds(localItemIds, snapshot.assemblies);
      try {
        await reconcileSuiAssemblies(snapshot, context, localItemIds);
        await ensureSuiAssemblyActionQueues(
          context,
          snapshot.assemblies.map(assembly => context.chain.deriveId(assembly.itemId)),
        );
        // Publish chain totals after status, fuel and temporary storage changes.
        await refreshChainStates();
      } finally {
        if (context.travelRelocationDeploymentKey) await projectTravelRoutePresentation();
      }
      // Lifecycle reconciliation may have changed a facility's online status.
      // Capture its latest inventory and recipe together, then use this worker's
      // durable executor for the separately derived SmartIndustry object.
      const industryInput = currentSnapshotInput();
      await reconcileSuiIndustryFacilities(buildSuiIndustrySnapshot(industryItems(industryInput)),
        buildSuiAssemblySnapshot(industryInput).assemblies, context);
      if (relocationFailures.length) throw new Error(`Assembly relocation: ${relocationFailures.join("; ")}`);
      const summary = JSON.stringify(snapshot.assemblies);
      if (summary !== lastSummary) {
        if (snapshot.assemblies.length) log.info(`[SuiAssemblySync] ${snapshot.assemblies.length} assemblies synchronized on ${synced.chainId}`);
        lastSummary = summary;
      }
    },
  });
  relocationSupport = {
    deploymentKey: currentRelocationDeploymentKey,
    callPackageID(typeID) {
      if (!currentRelocationDeploymentKey(typeID)) return null;
      const { world } = context;
      if (context.travelTypeIDs.has(typeID) && world.relocation?.gatePackageId) return world.relocation.gatePackageId;
      if (context.turretTypeIDs.has(typeID) && world.turret) return world.turret.packageId;
      return world.relocation?.packageId ?? null;
    },
    supports: typeID => Boolean(currentRelocationDeploymentKey(typeID) && context.relocationTypeIDs.has(typeID)),
    validateDestination: validDestination,
    requestSync() { void worker.runOnce().catch(error => log.warn(`[SuiAssemblySync] Relocation wakeup failed: ${error.message}`)); },
  };
  function clearTravelRoutePresentation() {
    for (const itemID of clearConfirmedSuiTravelRoutes()) deploymentRuntime.refreshSmartTravelRoutePresentation(itemID);
  }
  async function projectTravelRoutePresentation() {
    const observedContext = context;
    try {
      if (observedContext.executor.hasPending()) {
        clearTravelRoutePresentation();
        return;
      }
      const refreshed = buildSuiAssemblySnapshot(currentSnapshotInput());
      const changed = await observedContext.contents.projectSuiTravelRoutes(refreshed.assemblies, async () => {
        await observedContext.assertCurrent();
        if (!relocationSupport || context !== observedContext ||
            observedContext.supervisorGeneration !== supervisor.getGeneration()) {
          throw new Error("Sui travel synchronization changed during projection");
        }
      });
      for (const itemID of changed) deploymentRuntime.refreshSmartTravelRoutePresentation(itemID);
    } catch (error) {
      clearTravelRoutePresentation();
      log.warn(`[SuiAssemblySync] Travel route projection failed: ${error.message}`);
    }
  }
  const sponsoredAdmin = createSponsoredAssemblyAdmin({
    runExclusive: worker.runExclusive,
    getContext: () => context,
    getSnapshot: () => buildSuiAssemblySnapshot(currentSnapshotInput()),
    hasOtherPrepared: () => storageBindingRuntime.hasPrepared(),
    validateAccess(request, assembly) {
      const identity = request.assertAuthenticated();
      if (assembly.ownerId !== request.characterID || identity.characterID !== request.characterID || identity.walletAddress !== request.walletAddress) {
        throw Object.assign(new Error("Assembly owner differs from the active wallet"), { code: "ACCESS_DENIED" });
      }
      const session = identity.session;
      const system = Number(session.solarsystemid2 || session._space?.systemID || session.solarsystemid || session.locationid);
      if (system !== assembly.solarSystemId) throw Object.assign(new Error("Assembly is in another system"), { code: "ASSEMBLY_NOT_IN_CURRENT_SYSTEM" });
      if (request.action === "online") {
        const item = itemStore.findItemById(request.assemblyID);
        if (!item) throw Object.assign(new Error("Assembly was removed"), { code: "ASSEMBLY_NOT_FOUND" });
        const energy = require("./networkNodeEnergyRuntime").validateAssemblyOnline(item);
        if (!energy.success) throw Object.assign(new Error("Assembly cannot receive energy"), { code: energy.errorMsg });
      }
    },
  });
  function storageBindingOccupied(item: any, kind: NetworkBindingAssemblyKind) {
    // Offline Industry can still be settling an already-paid run into escrow.
    return deploymentRuntime.hasAssemblyOccupants(item, { preserveProduction: kind !== "industry" }) ||
      require("./assemblyCrossOwnerInventoryRuntime").hasPendingCrossOwnerAssemblyCustody(item.itemID) ||
      require("./smartAssemblyRequestRuntime").hasClaimedRequestForAssembly(item.itemID);
  }

  function storageBindingTransitionPending(item: any) {
    return !item || context.state.temporaryStatuses?.[String(item.itemID)] !== undefined ||
      deploymentRuntime.isAssemblyActivationPending(item) || deploymentRuntime.hasPendingAssemblyStateTransition(item.itemID) ||
      Boolean(readSuiAssemblyStatusIntent(item));
  }

  function supplementalBindingNodeIDs(item: any, deploymentKey?: string) {
    const binding = readSupplementalNetworkBinding(item, deploymentKey);
    return binding.kind === "invalid" ? null : binding.kind === "confirmed"
      ? binding.state.links.map(link => link.networkNodeID) : [];
  }

  function storageBindingIntent(request: StorageNetworkBindingRequest, targeted = false): SuiStorageNetworkBindingIntent {
    const item = itemStore.findItemById(request.assemblyID);
    const selected = targeted ? (() => {
      const ids = new Set([request.assemblyID, request.sourceNodeID, request.destinationNodeID]);
      // A regular Smart Gate's reciprocal travel endpoint is part of snapshot validation.
      const pairedGateID = deploymentRuntime.readConstructionState(item)?.destinationGateID;
      if (pairedGateID > 0) {
        ids.add(pairedGateID);
        ids.add(Number(context.state.assemblies[String(pairedGateID)]?.networkNodeId) || null);
      }
      return {
        items: [...ids].filter(id => id !== null).map(id => id === request.assemblyID ? item : itemStore.findItemById(id)).filter(Boolean),
        tracked: [...ids].filter(id => id !== null).map(id => context.state.assemblies[String(id)]).filter(Boolean),
      };
    })() : undefined;
    const snapshot = buildSuiAssemblySnapshot(currentSnapshotInput(selected), { includeStorageInventory: false });
    const storage = snapshot.assemblies.find(value => value.itemId === String(request.assemblyID));
    const kind = storage && networkBindingKindForAssembly(storage);
    if (!storage || !kind || !item) bindingError("ASSEMBLY_NOT_FOUND");
    if (!getSuiStorageNetworkBindingDeploymentKey(kind)) bindingError("DEPLOYMENT_UNAVAILABLE");
    if (storage.status !== 1 || isAssemblyRelocationSuspended(item) || storage.networkNodeId !==
        (request.sourceNodeID === null ? null : String(request.sourceNodeID)) ||
        !context.state.assemblies[storage.itemId]) bindingError("ASSEMBLY_STATE_CHANGED");
    if (request.sourceNodeID === request.destinationNodeID) bindingError("INVALID_ACTION");
    const supplementalDeploymentKey = getSuiSupplementalNetworkBindingDeploymentKey(kind);
    if (request.operationKind && !supplementalDeploymentKey) bindingError("DEPLOYMENT_UNAVAILABLE");
    if (request.operationKind && (!request.sourceNodeID || !request.destinationNodeID)) bindingError("INVALID_ACTION");
    const additionalNodeIDs = supplementalBindingNodeIDs(item, supplementalDeploymentKey ?? undefined);
    if (additionalNodeIDs === null) bindingError("ASSEMBLY_STATE_CHANGED");
    if (request.operationKind) {
      if (additionalNodeIDs.includes(request.destinationNodeID!) === (request.operationKind === "attach_additional")) {
        bindingError("ASSEMBLY_STATE_CHANGED");
      }
    } else if (additionalNodeIDs.length) bindingError("ADDITIONAL_NETWORK_BINDINGS_EXIST");
    if (storageBindingOccupied(item, kind)) bindingError("ASSEMBLY_OCCUPIED");
    function endpoint(id: number | null) {
      if (id === null) return null;
      const node = snapshot.assemblies.find(value => value.itemId === String(id));
      if (!node || node.kind !== "network_node" || node.solarSystemId !== storage!.solarSystemId ||
          !context.state.assemblies[node.itemId]) bindingError("ASSEMBLY_STATE_CHANGED");
      if (!(storageBindingDistance(storage, node) <= NETWORK_NODE_RADIUS_METERS)) {
        bindingError("NETWORK_NODE_OUT_OF_RANGE");
      }
      return node;
    }
    const source = endpoint(request.sourceNodeID);
    const destination = endpoint(request.destinationNodeID);
    for (const affected of [storage, source, destination]) {
      if (!affected) continue;
      if (storageBindingTransitionPending(itemStore.findItemById(Number(affected.itemId)))) bindingError("ASSEMBLY_STATE_PENDING");
    }
    if (!request.operationKind && destination && (storage.energyRequired ?? 0) > Number(destination.maxEnergy)) {
      bindingError("NETWORK_NODE_ENERGY_CAPACITY");
    }
    // Durable consent captures only fields relevant to the contract. Inventory is
    // checked separately while a binding transaction awaits the wallet signature.
    const identity = (value: AssemblySnapshot | null) => value && { ...value, inventory: [], singletons: undefined };
    return { operationId: request.operationID, storage: identity(storage)!, source: identity(source),
      destination: identity(destination), expectedRevision: storage.networkBindingRevision ?? 0,
      ...(request.operationKind ? { operationKind: request.operationKind, additionalNodeIds: additionalNodeIDs.map(String) } : {}) };
  }
  function storageBindingFingerprint(intent: SuiStorageNetworkBindingIntent) {
    const identity = (value: AssemblySnapshot | null) => value && [value.itemId, value.ownerId, value.kind, value.typeId,
      value.solarSystemId, value.position.x, value.position.y, value.position.z, value.chainRelocationRevision ?? 0, value.networkNodeId];
    return JSON.stringify([intent.operationId, intent.expectedRevision, identity(intent.storage), identity(intent.source), identity(intent.destination),
      intent.operationKind, intent.additionalNodeIds]);
  }
  function industryBindingItems(input: SuiAssemblySnapshotInput, itemId: string) {
    return Object.values<any>(input.items).filter(item => String(item.itemID) === itemId || String(item.locationID) === itemId);
  }
  const storageBindingRuntime = createStorageNetworkBindingRuntime({
    runExclusive: worker.runExclusive, getContext: () => context, hasOtherPrepared: () => sponsoredAdmin.hasPrepared(),
    listNearbyNativeLinkNodes(storage) {
      const position = itemStore.findItemById(Number(storage.itemId))?.spaceState?.position;
      if (!position) return [];
      return itemStore.listSystemSpaceItems(storage.solarSystemId).flatMap(item => {
        const nodePosition = item.spaceState?.position;
        if (Number(item.typeID) !== NETWORK_NODE_TYPE_ID || !nodePosition ||
            context.state.assemblies[String(item.itemID)]?.kind !== "network_node" ||
            storageBindingTransitionPending(item) || isAssemblyRelocationSuspended(item)) return [];
        const distance = storageBindingDistance({ position }, { position: nodePosition });
        return distance <= NETWORK_NODE_RADIUS_METERS ? [{ nodeID: Number(item.itemID), distance }] : [];
      }).sort((left, right) => left.distance - right.distance || left.nodeID - right.nodeID).map(node => node.nodeID);
    },
    listCandidates(actor) {
      const { assemblies } = buildSuiAssemblySnapshot(currentSnapshotInput(), { includeStorageInventory: false });
      const isAvailable = (assembly: AssemblySnapshot) => {
        if (!context.state.assemblies[assembly.itemId] || assembly.isCatapult) return false;
        const item = itemStore.findItemById(Number(assembly.itemId));
        const kind = networkBindingKindForAssembly(assembly);
        return !storageBindingTransitionPending(item) && !isAssemblyRelocationSuspended(item) &&
          (!kind || !storageBindingOccupied(item, kind));
      };
      const systemID = bindingActorSystemID(actor);
      const forFamily = (kind: NetworkBindingAssemblyKind) => {
        if (!context.supportedBindingFamilies.has(kind)) return [];
        const supplementalDeploymentKey = getSuiSupplementalNetworkBindingDeploymentKey(kind);
        return listStorageBindingCandidates(assemblies, actor.characterID, systemID, isAvailable, kind,
          supplementalDeploymentKey
            ? assembly => supplementalBindingNodeIDs(itemStore.findItemById(Number(assembly.itemId)), supplementalDeploymentKey)
            : undefined);
      };
      return {
        storageUnits: forFamily("storage_unit"), turrets: forFamily("turret"), gates: forFamily("gate"),
        industryFacilities: forFamily("industry"),
      };
    },
    captureIntent(request, actor, targeted) {
      const intent = storageBindingIntent(request, targeted);
      if (intent.storage.ownerId !== actor.characterID) bindingError("ACCESS_DENIED");
      return intent;
    },
    assertIntentCurrent(intent, targeted) {
      const current = storageBindingIntent({ operationID: intent.operationId, assemblyID: Number(intent.storage.itemId),
        sourceNodeID: intent.source ? Number(intent.source.itemId) : null,
        destinationNodeID: intent.destination ? Number(intent.destination.itemId) : null, operationKind: intent.operationKind }, targeted);
      if (storageBindingFingerprint(current) !== storageBindingFingerprint(intent)) bindingError("ASSEMBLY_STATE_CHANGED");
    },
    async assertBindingSettled(intent) {
      if (networkBindingKindForAssembly(intent.storage) === "industry") {
        const items = industryBindingItems(currentSnapshotInput(), intent.storage.itemId);
        const { facilities } = buildSuiIndustrySnapshot(items);
        if (!facilities.some(facility => facility.itemId === intent.storage.itemId)) bindingError("ASSEMBLY_STATE_PENDING");
      } else if (intent.storage.kind === "storage_unit" && !intent.destination) {
        // Storage inventory mirroring requires a power binding.
        const storage = buildSuiAssemblySnapshot(currentSnapshotInput()).assemblies.find(value => value.itemId === intent.storage.itemId);
        if (!storage || await context.contents.hasInventoryChanges(storage) || await context.storageSingletons?.hasChanges(storage)) {
          bindingError("ASSEMBLY_STATE_PENDING");
        }
      }
    },
    inventoryFingerprint(intent) {
      const input = currentSnapshotInput();
      const { itemId } = intent.storage;
      if (networkBindingKindForAssembly(intent.storage) === "industry") {
        return JSON.stringify(industryBindingItems(input, itemId).sort((left, right) => Number(left.itemID) - Number(right.itemID)));
      }
      return inventoryFingerprint(buildSuiAssemblySnapshot(input).assemblies.find(value => value.itemId === itemId));
    },
    project(bindingContext, intent, revision) {
      const deploymentKey = bindingContext.storageBindingDeploymentKey;
      const assembly = intent.storage;
      const kind = networkBindingKindForAssembly(assembly);
      if (bindingContext !== context || !kind ||
          deploymentKey !== getSuiStorageNetworkBindingDeploymentKey(kind) || revision !== intent.expectedRevision + 1) {
        throw new Error("Network Node binding confirmation no longer matches its World");
      }
      if (intent.operationKind && (!intent.source || !intent.destination ||
          deploymentKey !== getSuiSupplementalNetworkBindingDeploymentKey(kind))) {
        throw new Error("Additional Network Node binding confirmation no longer matches its World");
      }
      const itemID = Number(assembly.itemId);
      const primary = intent.operationKind ? intent.source : intent.destination;
      const state = { ...(kind !== "storage_unit" ? { assemblyKind: kind } : {}),
        deploymentKey, assemblyOwnerID: assembly.ownerId,
        networkNodeID: primary ? Number(primary.itemId) : null,
        networkNodeOwnerID: primary?.ownerId ?? null, revision, operationID: intent.operationId };
      const result = itemStore.updateInventoryItem(itemID, (item: any) => {
        if (item.typeID !== assembly.typeId || item.ownerID !== assembly.ownerId || item.locationID !== assembly.solarSystemId ||
            deploymentRuntime.readConstructionState(item)?.assemblyStatus !== 1 || isAssemblyRelocationSuspended(item)) return null;
        const previous = readStorageNetworkBinding(item, deploymentKey, kind);
        if (previous.kind === "invalid" || (previous.kind === "absent" && intent.expectedRevision !== 0) || (previous.kind === "confirmed" &&
            previous.state.revision !== intent.expectedRevision &&
            (previous.state.operationID !== intent.operationId || previous.state.revision !== revision))) return null;
        const info = typeof item.customInfo === "object" ? item.customInfo : JSON.parse(item.customInfo || "{}");
        let supplemental: SupplementalNetworkBindingState | undefined;
        if (intent.operationKind) {
          const saved = readSupplementalNetworkBinding(item, deploymentKey);
          if (saved.kind === "invalid") return null;
          const links = saved.kind === "confirmed" ? saved.state.links : [];
          if (saved.kind === "confirmed" && saved.state.revision === revision && previous.kind === "confirmed" &&
              previous.state.operationID === intent.operationId && previous.state.revision === revision) return item;
          if (JSON.stringify(links.map(link => String(link.networkNodeID))) !== JSON.stringify(intent.additionalNodeIds)) return null;
          const networkNodeID = Number(intent.destination!.itemId);
          const updated = links.filter(link => link.networkNodeID !== networkNodeID);
          if (intent.operationKind === "attach_additional") {
            updated.push({ networkNodeID, networkNodeOwnerID: intent.destination!.ownerId, revision, operationID: intent.operationId });
            updated.sort((a, b) => a.networkNodeID - b.networkNodeID);
          }
          supplemental = { deploymentKey, assemblyOwnerID: assembly.ownerId, revision, links: updated };
        }
        return { ...item, customInfo: JSON.stringify({ ...info, [STORAGE_NETWORK_BINDING_KEY]: state,
          ...(supplemental ? { [SUPPLEMENTAL_NETWORK_BINDING_KEY]: supplemental } : {}),
          [energyRuntime.ENERGY_INFO_KEY]: { networkNodeID: state.networkNodeID ?? 0, autoConnect: false } }) };
      }, { durable: true });
      if (!result.success) throw new Error("Could not durably project the confirmed Network Node binding");
      bindingContext.state.assemblies[assembly.itemId] = { ...(bindingContext.state.assemblies[assembly.itemId] ?? assembly),
        networkNodeId: primary?.itemId ?? null, networkBindingRevision: revision, status: 1 };
    },
  });
  const hasSponsoredOffer = () => sponsoredAdmin.hasPrepared() || storageBindingRuntime.hasPrepared();
  const unregisterStorageBinding = registerStorageNetworkBindingRuntime(storageBindingRuntime);
  const unregisterAdmin = registerSuiAssemblyAdminBridge(sponsoredAdmin);
  const unregisterAccessVerifier = registerAssemblyAccessChainVerifier(async (grant: any, proof: any) => {
    if (!context?.accessVerifier) return false;
    await context.assertCurrent();
    return context.accessVerifier(grant, proof);
  });
  const unregisterCustodyVerifier = registerAssemblyCustodyChainVerifier(async (operation: any, proof: any) => {
    if (!context?.client || !context?.accessDeployment) return false;
    await context.assertCurrent();
    const assemblyID = operation.action === "deposit"
      ? operation.destinationAssemblyID : operation.sourceAssemblyID;
    const destinationID = operation.action === "withdraw"
      ? operation.sourceAssemblyID : operation.destinationAssemblyID;
    return verifySuiAssemblyCustodyProof({
      client: context.client,
      world: {
        packageId: context.accessDeployment.accessPackageId,
        typeOrigin: context.accessDeployment.accessTypeOrigin,
        worldPackageId: context.synced.packageId,
        objectRegistryId: context.synced.objectRegistryId,
        accessRegistryId: context.accessDeployment.accessRegistryId,
        tenant: "dev",
      },
      proof: {
        digest: proof?.digest,
        operationId: operation.operationID,
        custodyKind: operation.custodyKind,
        sourceAssemblyItemId: assemblyID,
        destinationAssemblyItemId: destinationID,
        actorCharacterId: operation.actorID,
        typeId: operation.typeID,
        quantity: operation.quantity,
      },
    });
  });
  const unregisterRequestLink = registerSuiAssemblyRequestLinkBridge(createSuiAssemblyRequestLinkBridge({
    runExclusive: worker.runExclusive,
    getContext: () => context,
    getSnapshot: () => buildSuiAssemblySnapshot(currentSnapshotInput()),
    hasPrepared: hasSponsoredOffer,
  }));
  const unregisterActionQueue = registerSuiAssemblyActionQueueBridge(createSuiAssemblyActionQueueBridge({
    runExclusive: worker.runExclusive,
    getContext: () => context,
    getSnapshot: () => buildSuiAssemblySnapshot(currentSnapshotInput()),
    hasPrepared: hasSponsoredOffer,
  }));
  const unregisterState = registerSuiAssemblyStatesRunner((assemblyIDs, operation, options) => worker.runExclusive(async () => {
    try {
      if (!context) throw new Error(worker.getLastError() || "Assembly synchronization is starting");
      if (hasSponsoredOffer()) throw Object.assign(new Error("Assembly owner transaction is pending"), { code: "ASSEMBLY_STATE_PENDING" });
      await context.assertCurrent();
      await context.executor.recover();
      if (context.executor.hasPending()) throw Object.assign(new Error("Assembly transaction is pending"), { code: "ASSEMBLY_STATE_PENDING" });
      await restoreTemporaryStatuses(assemblyIDs);
      for (const assemblyID of assemblyIDs) {
        if (isAssemblyRelocationSuspended(itemStore.findItemById(assemblyID))) {
          throw Object.assign(new Error("Assembly relocation is pending"), { code: "ASSEMBLY_STATE_PENDING" });
        }
        await refreshChainStates(assemblyID, assemblyIDs.length === 1 ? options : undefined);
      }
    } catch (error: any) {
      if (error.code === "ASSEMBLY_STATE_PENDING") throw error;
      throw Object.assign(new Error("Assembly chain state is unavailable", { cause: error }), { code: "ASSEMBLY_STATE_UNAVAILABLE" });
    }
    // Inventory validation and mutation run without yielding after the fresh read.
    return operation();
  }), () => context);
  energyMutationRunner = createSuiAssemblyEnergyMutationRunner({
    runExclusive: worker.runExclusive, getContext: () => context,
    hasPrepared: hasSponsoredOffer,
  });
  async function readStorageStatus(request: SuiStorageSyncRequest): Promise<any> {
    return worker.runExclusive(async () => {
      if (!context) throw new Error(worker.getLastError() || "Sui assembly synchronization is starting");
      if (hasSponsoredOffer()) throw new Error("An assembly owner is signing a sponsored transaction; retry shortly");
      await context.assertCurrent();
      const snapshot = buildSuiAssemblySnapshot(currentSnapshotInput());
      const assembly = snapshot.assemblies.find(a => a.itemId === String(request.storageUnitID) && a.kind === "storage_unit");
      if (!assembly) throw new Error("Smart Storage Unit is not available for chain synchronization");
      const chain = await context.contents.getInventoryStatus(assembly, request.characterID);
      const singletonStatus = context.storageSingletons &&
        (assembly.singletons?.some(item => item.ownerId === request.characterID) ||
          context.storageSingletons.isReady(request.storageUnitID, request.characterID))
        ? await context.storageSingletons.readStatus(assembly, request.characterID) : null;
      const latest = buildSuiAssemblySnapshot(currentSnapshotInput()).assemblies.find(a => a.itemId === assembly.itemId);
      const current = inventoryFingerprint(latest) === inventoryFingerprint(assembly);
      const synchronized = current && chain.synchronized && (singletonStatus?.synchronized ?? true) && !context.executor.hasPending();
      return { ...request, status: synchronized ? "synced" : "pending", chain,
        ...(singletonStatus ? { singletons: singletonStatus } : {}),
        ...(synchronized ? {} : { error: worker.getLastError() || undefined }) };
    });
  }
  const unregisterStorageSync = registerSuiStorageSyncBridge({
    readStatus: readStorageStatus,
    async flush(request) {
      // If the first call joins an older scan, the second observes the newly
      // committed game inventory. Both share the worker's serialized executor.
      await worker.runOnce();
      await worker.runOnce();
      return readStorageStatus(request);
    },
  });
  const unregisterStorageSingletons = registerSuiStorageSingletonAvailability((itemId, characterId) =>
    context?.storageSingletons?.isReady(itemId, characterId) === true);
  const unregisterGateSync = registerSuiGateSyncBridge(createSuiGateSyncWorkerBridge({
    runExclusive: worker.runExclusive, runOnce: worker.runOnce,
    getContext: () => context, getSnapshot: () => buildSuiAssemblySnapshot(currentSnapshotInput()),
    getLastError: worker.getLastError, hasPrepared: hasSponsoredOffer,
  }));
  const unregisterIndustrySync = registerSuiIndustrySyncBridge(createSuiIndustrySyncWorkerBridge({
    runExclusive: worker.runExclusive, runOnce: worker.runOnce, getContext: () => context,
    getSnapshot: () => {
      const input = currentSnapshotInput();
      return { ...buildSuiIndustrySnapshot(industryItems(input)), assemblies: buildSuiAssemblySnapshot(input).assemblies };
    },
    getLastError: worker.getLastError, hasPrepared: hasSponsoredOffer,
  }));
  const unregisterTransferSnapshot = registerSuiIndustryStorageSnapshotReader(request => {
    const input = currentSnapshotInput();
    const facility = buildSuiIndustrySnapshot(industryItems(input)).facilities.find(f => f.itemId === String(request.facilityID));
    const assemblies = buildSuiAssemblySnapshot(input).assemblies;
    const storage = assemblies.find(a => a.itemId === String(request.storageUnitID));
    const assembly = assemblies.find(a => a.itemId === String(request.facilityID));
    if (!facility || !storage || !assembly) throw new Error("Transfer assemblies are not available");
    return JSON.stringify([industryFingerprint(facility), inventoryFingerprint(storage), assembly.chainRelocationRevision ?? 0,
      context?.synced.chainId, context?.synced.packageId, context?.industryDeployment.fingerprint]);
  });
  process.once("exit", () => {
    try { if (fs.readFileSync(lockPath, "utf8") === String(process.pid)) fs.unlinkSync(lockPath); } catch { /* process is exiting */ }
  });
  worker.start();
  log.info("[SuiAssemblySync] Automatic Localnet synchronization enabled (5 second scan)");
  return { ...worker, stop() {
    relocationSupport = null;
    storageNetworkBindingDeployment = null;
    supplementalNetworkBindingSupported = null;
    unregisterStorageBinding();
    clearTravelRoutePresentation();
    unregisterStorageSingletons(); unregisterStorageSync(); unregisterGateSync(); unregisterIndustrySync(); unregisterTransferSnapshot(); unregisterActionQueue(); unregisterRequestLink(); unregisterCustodyVerifier(); unregisterAccessVerifier(); unregisterAdmin(); unregisterState(); trackedNetworkNodeBinding = null;
    energyMutationRunner = null;
    const stopped = worker.stop();
    clearAssemblyEnergyConfig();
    energyRuntime.clearSuiNetworkNodeEnergy();
    return stopped.finally(async () => {
      await supervisor.close();
      try { if (fs.readFileSync(lockPath, "utf8") === String(process.pid)) fs.unlinkSync(lockPath); } catch { /* already removed */ }
      clearAssemblyEnergyConfig(); energyRuntime.clearSuiNetworkNodeEnergy();
    });
  } };
}
