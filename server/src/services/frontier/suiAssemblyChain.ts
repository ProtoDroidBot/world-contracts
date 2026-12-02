import { createHash } from "node:crypto";
import { bcs } from "@mysten/sui/bcs";
import { ObjectError } from "@mysten/sui/client";
import type { SuiGrpcClient } from "@mysten/sui/grpc";
import { Transaction, type TransactionArgument } from "@mysten/sui/transactions";
import { deriveObjectID, normalizeStructTag, normalizeSuiAddress } from "@mysten/sui/utils";
import { assemblyDynamicFieldName, assertUnclaimedAssemblyObject, isMissingSuiObject, readAssemblyDynamicField, readAssemblyMoveObject } from "./suiAssemblyGrpc";
import type { AssemblySnapshot } from "./suiAssemblySnapshot";
import { normalizeAssemblyRelocationCallPackageID } from "./smartAssemblyRelocationState";
import { isDetachedNetworkBinding, networkBindingKindForAssembly } from "./storageNetworkBindingState";
import { worldModulePackage, type SuiWorldPackages } from "./suiWorldPackages";

export type SuiAssemblyKind = AssemblySnapshot["kind"];
export type SuiAssemblyWorld = SuiWorldPackages & {
  objectRegistryId: string;
  adminAclId: string;
  energyConfigId: string;
  fuelConfigId: string;
  locationRegistryId?: string;
  serverAddressRegistryId?: string;
  gateConfigId?: string;
  relocation?: { packageId: string; typeOrigin: string; gatePackageId?: string; travelTypeOrigin?: string; catapultTravelTypeOrigin?: string };
};
export type SuiAssemblyCapRef = {
  id: string;
  kind: SuiAssemblyKind | "character";
  ownerCapId: string;
};
export type SuiAssemblyChainObject = SuiAssemblyCapRef & {
  kind: SuiAssemblyKind;
  /** Exact immutable Sui object reference observed for this state. */
  version: string;
  digest: string;
  fields: Record<string, any>;
  online: boolean;
  released?: true;
  travelRevision?: number;
  networkNodeId: string | null;
  locationHash: number[];
};
export type SuiAssemblyRelocationIntent = {
  action: "unanchor" | "anchor";
  operationID: string;
  expectedChainRevision: number;
  callPackageID?: string;
  wasOnline?: boolean;
};
export type SuiAssemblyChainOptions = {
  client: SuiGrpcClient;
  world: SuiAssemblyWorld;
  tenant: string;
  execute: (label: string, tx: Transaction, ownerId?: number, assertSnapshotCurrent?: () => void,
    gasPayerOwnerId?: number) => Promise<unknown>;
  deriveId?: (itemId: string) => string;
  /** Existing nodes use chain fuel; inventory changes require explicit transfer intents. */
  fuelAuthority?: boolean;
  /** Reject a stale local fuel snapshot before it can replenish a newer burn. */
  assertFuelSnapshotCurrent?: (assembly: AssemblySnapshot) => void;
  assertAssemblyAnchored?: (assembly: AssemblySnapshot, allowMissing?: boolean) => void;
  /** Game-side relocation draw that has no physical reservation on chain. */
  getRelocationPowerBudget?: (assembly: AssemblySnapshot, observed?: SuiAssemblyEnergyState) =>
    { reserved: number; required: number };
};
export type SuiAssemblyFuelState = {
  typeID: number;
  quantity: number;
  unitVolume: string;
  observedAtMs: number;
};
export type SuiAssemblyEnergyState = {
  maxEnergy: number;
  currentEnergyProduction: number;
  energyUsed: number;
  observedAtMs: number;
};

const STRUCT_NAMES = {
  network_node: "NetworkNode", gate: "Gate", storage_unit: "StorageUnit",
  turret: "Turret", assembly: "Assembly", character: "Character",
} as const;
const TenantItemId = bcs.struct("TenantItemId", { id: bcs.u64(), tenant: bcs.string() });
const U64_MAX = (1n << 64n) - 1n;

function fuelU64(value: unknown, label: string): bigint {
  if ((typeof value !== "string" || !/^\d+$/.test(value)) &&
      (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0) &&
      typeof value !== "bigint") throw new Error(`${label} is not a valid u64`);
  const integer = BigInt(value as string | number | bigint);
  if (integer < 0n || integer > U64_MAX) throw new Error(`${label} is not a valid u64`);
  return integer;
}
function localFuelInteger(value: unknown, label: string): number {
  const integer = fuelU64(value, label);
  if (integer > BigInt(Number.MAX_SAFE_INTEGER)) throw new Error(`${label} is outside the local integer range`);
  return Number(integer);
}

/** Accept raw Move JSON and persisted snapshots using the older struct envelope. */
export function suiAssemblyFields(value: any): any {
  return value && typeof value === "object" && "fields" in value && !value.variant
    ? value.fields : value;
}
export function suiAssemblyOption(value: any): any | null {
  const fields = suiAssemblyFields(value);
  if (fields == null) return null;
  if (Array.isArray(fields.vec)) return fields.vec.length ? suiAssemblyFields(fields.vec[0]) : null;
  if (Array.isArray(fields)) return fields.length ? suiAssemblyFields(fields[0]) : null;
  return fields;
}
function sameId(a: unknown, b: unknown): boolean {
  return typeof a === "string" && typeof b === "string" &&
    normalizeSuiAddress(a) === normalizeSuiAddress(b);
}
function objectId(value: any): string | null {
  const field = suiAssemblyFields(value);
  return typeof field === "string" ? field : field?.id ?? field?.bytes ?? null;
}
function kindForType(type: string, world: SuiAssemblyWorld): SuiAssemblyKind | null {
  for (const [kind, name] of Object.entries(STRUCT_NAMES)) {
    if (kind !== "character" && normalizeStructTag(type) === normalizeStructTag(`${worldModulePackage(world, kind).typeOrigin}::${kind}::${name}`)) {
      return kind as SuiAssemblyKind;
    }
  }
  return null;
}
function statusVariant(value: any): string {
  const status = suiAssemblyFields(suiAssemblyFields(value)?.status ?? value);
  const variant = typeof status === "string" ? status : status?.["@variant"] ?? status?.$kind ?? status?.variant;
  if (variant === "ONLINE" || variant === "OFFLINE" || variant === "NULL") return variant;
  throw new Error(`Unsupported chain assembly status: ${JSON.stringify(status)}`);
}
function readHash(value: any): number[] {
  const hash = suiAssemblyFields(value)?.location_hash;
  if (Array.isArray(hash)) return hash.map(Number);
  // Native Move JSON encodes vector<u8> as base64.
  if (typeof hash === "string") return [...Buffer.from(hash, "base64")];
  throw new Error("Chain assembly location hash is missing");
}
function assertIntegerEqual(actual: any, expected: any, label: string): void {
  if (actual == null || BigInt(actual) !== BigInt(expected)) {
    throw new Error(`${label} differs from local state (chain=${actual}, local=${expected}); existing objects cannot be recreated`);
  }
}
export function assemblyLocationHash(assembly: Pick<AssemblySnapshot, "solarSystemId" | "position" | "chainRelocationRevision">): number[] {
  const position = assembly.position;
  return [...createHash("sha256").update(JSON.stringify([
    ...(assembly.chainRelocationRevision ? ["evejs:assembly-location:v1", assembly.chainRelocationRevision] : []),
    assembly.solarSystemId, String(position.x), String(position.y), String(position.z),
  ])).digest()];
}

function transitLocationHash(id: string, revision: number): number[] {
  const bytes = Buffer.alloc(8);
  bytes.writeBigUInt64LE(BigInt(revision));
  return [...createHash("sha256").update("evejs:assembly-transit:v1")
    .update(Buffer.from(normalizeSuiAddress(id).slice(2), "hex")).update(bytes).digest()];
}

function sameLocationHash(actual: number[], expected: number[]): boolean {
  return actual.length === expected.length && actual.every((byte, index) => byte === expected[index]);
}

/** Borrow Character-owned caps with explicit Receiving references and return every receipt. */
export async function withOwnerCaps(
  tx: Transaction,
  client: Pick<SuiGrpcClient, "getObject">,
  world: SuiAssemblyWorld,
  characterId: string,
  refs: SuiAssemblyCapRef[],
  callback: (caps: TransactionArgument[]) => void,
): Promise<void> {
  const borrowed: Array<{ cap: TransactionArgument; receipt: TransactionArgument; type: string }> = [];
  for (const ref of refs) {
    const object = await readAssemblyMoveObject(client, ref.ownerCapId);
    const owner = object!.owner;
    if (!sameId(owner?.AddressOwner ?? owner?.ObjectOwner, characterId)) {
      throw new Error(`OwnerCap for ${ref.id} belongs to a different character`);
    }
    const fields = object!.json;
    if (!sameId(objectId(fields?.authorized_object_id), ref.id)) {
      throw new Error(`OwnerCap ${ref.ownerCapId} is not authorized for ${ref.id}`);
    }
    const type = `${worldModulePackage(world, ref.kind).typeOrigin}::${ref.kind}::${STRUCT_NAMES[ref.kind]}`;
    const [cap, receipt] = tx.moveCall({
      target: `${world.packageId}::character::borrow_owner_cap`, typeArguments: [type],
      arguments: [tx.object(characterId), tx.receivingRef({
        objectId: object!.objectId, version: object!.version, digest: object!.digest,
      })],
    });
    borrowed.push({ cap, receipt, type });
  }
  callback(borrowed.map(({ cap }) => cap));
  for (const { cap, receipt, type } of borrowed) {
    tx.moveCall({ target: `${world.packageId}::character::return_owner_cap`, typeArguments: [type],
      arguments: [tx.object(characterId), cap, receipt] });
  }
}

export function createSuiAssemblyChain(options: SuiAssemblyChainOptions) {
  const { client, world, tenant, execute } = options;
  const deriveId = options.deriveId ?? ((itemId: string) => deriveObjectID(
    world.objectRegistryId, `${worldModulePackage(world, "in_game_id").typeOrigin}::in_game_id::TenantItemId`,
    TenantItemId.serialize({ id: BigInt(itemId), tenant }).toBytes(),
  ));
  const withCaps = (tx: Transaction, ownerId: number, refs: SuiAssemblyCapRef[],
    callback: (caps: TransactionArgument[]) => void) =>
    withOwnerCaps(tx, client, world, deriveId(String(ownerId)), refs, callback);

  const callPackage = (state: SuiAssemblyChainObject, relocationPackageID?: string) =>
    state.travelRevision ? relocationPackageID ?? world.relocation!.gatePackageId ?? world.relocation!.packageId
      : worldModulePackage(world, state.kind).packageId;

  async function readRelocationMarker(id: string, type: string) {
    const field = await readAssemblyDynamicField(client, id, { type, bcs: Uint8Array.of(0) }, true);
    if (!field) return null;
    const value = suiAssemblyFields(field.json.value);
    const revision = localFuelInteger(value?.revision, "Chain relocation revision");
    if (!revision || typeof value?.released !== "boolean") throw new Error(`Assembly ${id} has an invalid relocation record`);
    return { revision, released: value.released as boolean };
  }

  async function readObject(id: string, allowReleased = false): Promise<SuiAssemblyChainObject | null> {
    const tombstone = () => Object.assign(new Error(`Assembly ${id} was previously unanchored; its derived item ID cannot be reused`),
      { code: "CHAIN_ASSEMBLY_TOMBSTONE" });
    let object;
    try { object = await readAssemblyMoveObject(client, id, true); }
    catch (error) {
      if (error instanceof ObjectError && error.reason === "deleted") throw tombstone();
      throw error;
    }
    if (!object) {
      // gRPC reports a deleted object's current version as NOT_FOUND. The parent
      // retains this framework marker forever, so a claimed UID cannot be reused.
      await assertUnclaimedAssemblyObject(client, world.objectRegistryId, id);
      return null;
    }
    const kind = kindForType(object.type ?? "", world);
    if (!kind) {
      throw new Error(`Object ${id} has incompatible type ${object.type}`);
    }
    const fields = object.json;
    const ownerCapId = objectId(fields.owner_cap_id);
    if (!ownerCapId) throw new Error(`Assembly ${id} is missing its OwnerCap`);
    const version = String(object.version ?? "");
    const digest = String(object.digest ?? "");
    let status = statusVariant(fields.status);
    let travelRevision: number | undefined;
    const travelTypeOrigin = world.relocation?.travelTypeOrigin;
    if (kind === "gate" && status === "NULL" && travelTypeOrigin) {
      const [marker, travelStatus] = await Promise.all([
        readRelocationMarker(id, `${travelTypeOrigin}::gate::TravelRelocationKey`),
        readAssemblyDynamicField(client, id, { type: `${travelTypeOrigin}::gate::TravelStatusKey`, bcs: Uint8Array.of(0) }, true),
      ]);
      if (marker || travelStatus) {
        if (!marker || !travelStatus) throw new Error(`Gate ${id} has incomplete travel relocation state`);
        status = statusVariant(travelStatus.json.value);
        travelRevision = marker.revision;
        const latest = await client.getObject({ objectId: id });
        if (String(latest.object.version) !== version || String(latest.object.digest) !== digest ||
            marker.released !== (status === "NULL")) throw new Error(`Gate ${id} travel relocation state changed during the read`);
      }
    }
    if (status === "NULL" && !allowReleased) {
      throw Object.assign(new Error(`Assembly ${id} is released for relocation`), { code: "CHAIN_ASSEMBLY_RELEASED" });
    }
    return {
      id: object.objectId, kind, fields, ownerCapId,
      version, digest,
      online: status === "ONLINE",
      ...(travelRevision ? { travelRevision } : {}),
      ...(status === "NULL" ? { released: true as const } : {}),
      networkNodeId: objectId(suiAssemblyOption(fields.energy_source_id)),
      locationHash: readHash(fields.location),
    };
  }

  async function assertAssemblyIdentity(assembly: AssemblySnapshot, state: SuiAssemblyChainObject) {
    if (state.kind !== assembly.kind) throw new Error(`Assembly ${assembly.itemId} chain kind ${state.kind} differs from ${assembly.kind}`);
    const key = suiAssemblyFields(state.fields.key);
    assertIntegerEqual(key?.id ?? key?.item_id, assembly.itemId, `Assembly ${assembly.itemId} item ID`);
    if (key?.tenant !== tenant) throw new Error(`Assembly ${assembly.itemId} tenant differs from ${tenant}`);
    assertIntegerEqual(state.fields.type_id, assembly.typeId, `Assembly ${assembly.itemId} type`);
    if (assembly.kind !== "network_node") {
      const desired = assembly.networkNodeId ? deriveId(assembly.networkNodeId) : null;
      const approvedBinding = Number(assembly.networkBindingRevision) > 0 && networkBindingKindForAssembly(assembly) !== null;
      const matches = desired ? sameId(state.networkNodeId, desired) : approvedBinding && state.networkNodeId === null && !state.online;
      if (!matches) {
        throw new Error(`Assembly ${assembly.itemId} network node binding differs from local state`);
      }
      if (approvedBinding) {
        const marker = await readAssemblyDynamicField(client, state.id, {
          type: `${worldModulePackage(world, assembly.kind).typeOrigin}::${assembly.kind}::NetworkBindingKey`, bcs: Uint8Array.of(0),
        });
        assertIntegerEqual(suiAssemblyFields(marker!.json.value)?.revision, assembly.networkBindingRevision!,
          `Assembly ${assembly.itemId} network binding revision`);
      }
    } else {
      const fuel = suiAssemblyFields(state.fields.fuel);
      const energy = suiAssemblyFields(state.fields.energy_source);
      assertIntegerEqual(fuel?.max_capacity, assembly.fuelCapacity, `Network node ${assembly.itemId} fuel capacity`);
      assertIntegerEqual(fuel?.burn_rate_in_ms, assembly.burnRateMs, `Network node ${assembly.itemId} burn rate`);
      assertIntegerEqual(energy?.max_energy_production, assembly.maxEnergy, `Network node ${assembly.itemId} max energy`);
    }
    const capResponse = await client.getObject({ objectId: state.ownerCapId });
    const capOwner = capResponse.object.owner;
    if (!sameId(capOwner?.AddressOwner ?? capOwner?.ObjectOwner, deriveId(String(assembly.ownerId)))) {
      throw new Error(`Assembly ${assembly.itemId} chain owner differs from local owner ${assembly.ownerId}`);
    }
    if (assembly.kind === "storage_unit") {
      const inventory = await readInventory(state.id, state.ownerCapId);
      assertIntegerEqual(inventory.max_capacity, assembly.storageCapacity, `Storage ${assembly.itemId} capacity`);
    }
  }

  async function readAssembly(assembly: AssemblySnapshot): Promise<SuiAssemblyChainObject | null> {
    const state = await readObject(deriveId(assembly.itemId));
    if (!state) return null;
    if (!sameLocationHash(state.locationHash, assemblyLocationHash(assembly))) {
      throw new Error(`Assembly ${assembly.itemId} location differs from its recorded chain location`);
    }
    if (assembly.kind === "gate" && (state.travelRevision ?? 0) !== (assembly.chainRelocationRevision ?? 0)) {
      throw new Error(`Gate ${assembly.itemId} has an unexpected travel relocation revision`);
    }
    await assertAssemblyIdentity(assembly, state);
    return state;
  }

  async function relocateAssembly(
    assembly: AssemblySnapshot,
    intent: SuiAssemblyRelocationIntent,
    assertIntentCurrent: () => void,
    assertCanSubmit: (connectedAssemblyIDs: readonly string[]) => void,
  ): Promise<number> {
    const relocation = world.relocation;
    const travel = assembly.kind === "gate";
    if (!relocation || !world.locationRegistryId || (travel && !relocation.travelTypeOrigin)) {
      throw new Error(`Assembly ${assembly.itemId} has no supported relocation deployment`);
    }
    const beforeRevision = intent.expectedChainRevision;
    if (!Number.isSafeInteger(beforeRevision) || beforeRevision < 0 || beforeRevision >= Number.MAX_SAFE_INTEGER) {
      throw new Error(`Assembly ${assembly.itemId} has an invalid chain relocation revision`);
    }
    const revision = beforeRevision + 1;
    const id = deriveId(assembly.itemId);
    const releasing = intent.action === "unanchor";
    const anchorHash = assemblyLocationHash({ ...assembly, chainRelocationRevision: revision });
    const expectedHash = releasing ? transitLocationHash(id, revision) : anchorHash;
    async function marker(state: SuiAssemblyChainObject) {
      return travel ? { revision: state.travelRevision ?? 0, released: Boolean(state.released) }
        : await readRelocationMarker(id, `${relocation.typeOrigin}::location::RelocationKey`) ?? { revision: 0, released: false };
    }
    function confirmed(state: SuiAssemblyChainObject, observed: Awaited<ReturnType<typeof marker>>) {
      return observed.revision === revision && observed.released === releasing &&
        Boolean(state.released) === releasing && !state.online && sameLocationHash(state.locationHash, expectedHash);
    }

    const state = await readObject(id, true);
    if (!state) {
      // readObject proves the derived ID was never claimed, including after RPC ambiguity.
      if (beforeRevision !== 0) throw new Error(`Previously relocated assembly ${id} is missing`);
      assertIntentCurrent();
      assertCanSubmit([]);
      return 0;
    }
    await assertAssemblyIdentity(assembly, state);
    const observed = await marker(state);
    if (confirmed(state, observed)) {
      assertIntentCurrent();
      return revision;
    }
    if (observed.revision !== beforeRevision || observed.released === releasing ||
        Boolean(state.released) !== observed.released || !sameLocationHash(state.locationHash,
          releasing ? assemblyLocationHash({ ...assembly, chainRelocationRevision: beforeRevision })
            : transitLocationHash(id, beforeRevision))) {
      throw new Error(`Assembly ${id} has an unexpected relocation phase, revision, or location`);
    }
    // The type origin remains fenced by the deployment key. The executable
    // package can advance independently while this accepted intent is pending.
    const relocationPackageID = normalizeAssemblyRelocationCallPackageID(intent.callPackageID);
    if (!relocationPackageID) {
      throw Object.assign(new Error(`Assembly ${assembly.itemId} relocation has no verified original call package`),
        { code: "ASSEMBLY_RELOCATION_CALL_PACKAGE_UNKNOWN" });
    }
    if (state.online && (!releasing || !intent.wasOnline)) {
      throw Object.assign(new Error(`Assembly ${id} must be offline before relocation`), { code: "ASSEMBLY_MUST_BE_OFFLINE" });
    }
    if (releasing && state.kind === "storage_unit" &&
        (!Object.hasOwn(state.fields, "extension") || suiAssemblyOption(state.fields.extension) !== null)) {
      throw Object.assign(new Error(`Storage ${id} has an active or unknown extension configuration`), {
        code: "ASSEMBLY_RELOCATION_EXTENSION_ACTIVE",
      });
    }
    const connectedAssemblyIDs: string[] = [];
    if (assembly.kind === "network_node") {
      if (!Array.isArray(state.fields.connected_assembly_ids)) throw new Error(`Network Node ${id} has invalid connections`);
      for (const value of state.fields.connected_assembly_ids) {
        const dependent = objectId(value);
        if (!dependent || !/^0x[0-9a-f]{1,64}$/i.test(dependent)) throw new Error(`Network Node ${id} has an invalid connection`);
        connectedAssemblyIDs.push(normalizeSuiAddress(dependent));
      }
    }
    const tx = new Transaction();
    if (state.online) {
      // Release and energy settlement must succeed together. The local
      // relocation state independently tracks the moving assembly's power.
      await addStatusCalls(tx, assembly, state, false, relocationPackageID);
    }
    const args: TransactionArgument[] = [tx.object(id), tx.object(world.locationRegistryId), tx.object(world.adminAclId),
      tx.pure.u64(beforeRevision), tx.pure.u64(revision)];
    if (!releasing) args.push(tx.pure.vector("u8", anchorHash), tx.pure.u64(assembly.solarSystemId),
      tx.pure.string(String(assembly.position.x)), tx.pure.string(String(assembly.position.y)), tx.pure.string(String(assembly.position.z)));
    // Move IDs are a single address field in BCS. The ordered list fences
    // changes to the Node's connections between observation and settlement.
    if (assembly.kind === "network_node") args.push(tx.pure.vector("address", connectedAssemblyIDs));
    const selector = travel ? (releasing ? "release_for_travel_relocation" : "anchor_after_travel_relocation")
      : (releasing ? "release_for_relocation" : "anchor_after_relocation");
    tx.moveCall({ target: `${relocationPackageID}::${assembly.kind}::${selector}`, arguments: args });
    await execute(`assembly:${assembly.itemId}:relocation:${intent.action}:${intent.operationID}`, tx, state.online ? assembly.ownerId : undefined, () => {
      assertIntentCurrent();
      assertCanSubmit(connectedAssemblyIDs);
    });
    const after = await readObject(id, true);
    if (!after || !confirmed(after, await marker(after))) throw new Error(`Assembly ${id} relocation is not visible after confirmation`);
    await assertAssemblyIdentity(assembly, after);
    assertIntentCurrent();
    return revision;
  }

  async function readInventory(storageId: string, key: string): Promise<Record<string, any>> {
    const object = await readAssemblyDynamicField(client, storageId, assemblyDynamicFieldName("0x2::object::ID", key));
    return suiAssemblyFields(object!.json.value);
  }

  async function syncMetadata(assembly: AssemblySnapshot, existing?: SuiAssemblyChainObject): Promise<void> {
    const assertAnchored = () => options.assertAssemblyAnchored?.(assembly);
    assertAnchored();
    const state = existing ?? await readAssembly(assembly);
    if (!state) throw new Error(`Assembly ${assembly.itemId} must be anchored before metadata sync`);
    const metadata = suiAssemblyOption(state.fields.metadata);
    if (metadata?.name !== assembly.name) {
      const tx = new Transaction();
      await withCaps(tx, assembly.ownerId, [state], ([cap]) => {
        tx.moveCall({ target: `${callPackage(state)}::${assembly.kind}::update_metadata_name`,
          arguments: [tx.object(state.id), cap, tx.pure.string(assembly.name)] });
      });
      await execute(`assembly:${assembly.itemId}:name`, tx, assembly.ownerId, assertAnchored);
    }
    if (world.locationRegistryId) {
      const registry = await readAssemblyMoveObject(client, world.locationRegistryId);
      const registryFields = registry!.json;
      const locations = suiAssemblyFields(registryFields.locations);
      const tableId = objectId(locations?.id);
      if (!tableId) throw new Error("Location registry table ID is missing");
      const old = await readAssemblyDynamicField(client, tableId, assemblyDynamicFieldName("0x2::object::ID", state.id), true);
      const coordinates = suiAssemblyFields(old?.json.value);
      const p = assembly.position;
      if (!coordinates || String(coordinates.solarsystem) !== String(assembly.solarSystemId) ||
          String(coordinates.x) !== String(p.x) || String(coordinates.y) !== String(p.y) || String(coordinates.z) !== String(p.z)) {
        const tx = new Transaction();
        tx.moveCall({ target: `${callPackage(state)}::${assembly.kind}::reveal_location`, arguments: [
          tx.object(state.id), tx.object(world.locationRegistryId), tx.object(world.adminAclId),
          tx.pure.u64(assembly.solarSystemId), tx.pure.string(String(p.x)),
          tx.pure.string(String(p.y)), tx.pure.string(String(p.z)),
        ] });
        await execute(`assembly:${assembly.itemId}:location`, tx, undefined, assertAnchored, assembly.ownerId);
      }
    }
  }

  async function ensureAssembly(assembly: AssemblySnapshot): Promise<SuiAssemblyChainObject> {
    const assertAnchored = () => options.assertAssemblyAnchored?.(assembly);
    assertAnchored();
    let state = await readAssembly(assembly);
    if (!state) {
      const tx = new Transaction();
      const args: TransactionArgument[] = [tx.object(world.objectRegistryId)];
      if (assembly.kind !== "network_node") {
        if (!assembly.networkNodeId) throw new Error(`Assembly ${assembly.itemId} has no network node binding`);
        const node = await readObject(deriveId(assembly.networkNodeId));
        if (!node || node.kind !== "network_node") throw new Error(`Network node ${assembly.networkNodeId} must be anchored first`);
        args.push(tx.object(node.id));
      }
      args.push(tx.object(deriveId(String(assembly.ownerId))), tx.object(world.adminAclId),
        tx.pure.u64(assembly.itemId), tx.pure.u64(assembly.typeId));
      if (assembly.kind === "storage_unit") args.push(tx.pure.u64(assembly.storageCapacity));
      args.push(tx.pure.vector("u8", assemblyLocationHash(assembly)));
      if (assembly.kind === "network_node") {
        args.push(tx.pure.u64(assembly.fuelCapacity), tx.pure.u64(assembly.burnRateMs), tx.pure.u64(assembly.maxEnergy));
      }
      const packageId = worldModulePackage(world, assembly.kind).packageId;
      const [anchored] = tx.moveCall({ target: `${packageId}::${assembly.kind}::anchor`, arguments: args });
      tx.moveCall({ target: `${packageId}::${assembly.kind}::share_${assembly.kind}`, arguments: [anchored, tx.object(world.adminAclId)] });
      await execute(`assembly:${assembly.itemId}:anchor`, tx, undefined, assertAnchored, assembly.ownerId);
      state = await readAssembly(assembly);
      if (!state) throw new Error(`Assembly ${assembly.itemId} anchor was not visible after confirmation`);
    }
    await syncMetadata(assembly, state);
    return state;
  }

  /** Read confirmed fuel without consuming it again through a separate local clock. */
  async function readFuelState(assembly: AssemblySnapshot, existing?: SuiAssemblyChainObject): Promise<SuiAssemblyFuelState> {
    if (assembly.kind !== "network_node") throw new Error(`Assembly ${assembly.itemId} is not a Network Node`);
    const state = existing ?? await readAssembly(assembly);
    if (!state) throw new Error(`Network node ${assembly.itemId} must be anchored before reading fuel`);
    const fuel = suiAssemblyFields(state.fields.fuel);
    const quantity = localFuelInteger(fuel?.quantity, "Chain fuel quantity");
    const typeID = localFuelInteger(suiAssemblyOption(fuel?.type_id) ?? 0, "Chain fuel type");
    const unitVolume = fuelU64(suiAssemblyOption(fuel?.unit_volume) ?? 0, "Chain fuel unit volume");
    if (quantity > 0 && (typeID === 0 || unitVolume === 0n)) {
      throw new Error(`Network node ${assembly.itemId} has invalid chain fuel`);
    }
    return { typeID, quantity, unitVolume: String(unitVolume), observedAtMs: Date.now() };
  }

  function readNodeEnergy(state: SuiAssemblyChainObject): SuiAssemblyEnergyState {
    if (state.kind !== "network_node") throw new Error(`Assembly ${state.id} chain object is not a Network Node`);
    const energy = suiAssemblyFields(state.fields.energy_source);
    const maxEnergy = localFuelInteger(energy?.max_energy_production, "Chain maximum energy production");
    const currentEnergyProduction = localFuelInteger(energy?.current_energy_production, "Chain current energy production");
    const energyUsed = localFuelInteger(energy?.total_reserved_energy, "Chain reserved energy");
    if (maxEnergy === 0 || currentEnergyProduction > maxEnergy || energyUsed > maxEnergy) {
      throw new Error(`Network node ${state.id} has invalid chain energy`);
    }
    return { maxEnergy, currentEnergyProduction, energyUsed, observedAtMs: Date.now() };
  }

  /** Reservations are held by the node; current type costs cannot reconstruct them. */
  async function readEnergyState(assembly: AssemblySnapshot, existing?: SuiAssemblyChainObject): Promise<SuiAssemblyEnergyState> {
    if (assembly.kind !== "network_node") throw new Error(`Assembly ${assembly.itemId} is not a Network Node`);
    const state = existing ?? await readAssembly(assembly);
    if (!state) throw new Error(`Network node ${assembly.itemId} must be anchored before reading energy`);
    return readNodeEnergy(state);
  }

  /** Settle elapsed chain burn cycles before importing the node's confirmed state. */
  async function updateFuel(assembly: AssemblySnapshot, assertSnapshotCurrent?: () => void): Promise<boolean> {
    if (assembly.kind !== "network_node") return false;
    assertSnapshotCurrent?.();
    const state = await readAssembly(assembly);
    if (!state || !state.online) return false;
    const fuel = suiAssemblyFields(state.fields.fuel);
    if (typeof fuel?.is_burning !== "boolean") throw new Error("Chain fuel burning state is invalid");
    if (!fuel.is_burning) return false;
    const burnStart = fuelU64(fuel.burn_start_time, "Chain fuel burn start");
    if (burnStart === 0n) return false;
    const previousElapsed = fuelU64(fuel.previous_cycle_elapsed_time, "Chain previous fuel elapsed time");
    const burnRate = fuelU64(fuel.burn_rate_in_ms, "Chain fuel burn rate");
    const typeID = fuelU64(suiAssemblyOption(fuel.type_id) ?? 0, "Chain fuel type");
    if (typeID === 0n || burnRate === 0n) throw new Error("Chain burning fuel has an invalid type or burn rate");

    const clockResponse = await readAssemblyMoveObject(client, "0x6");
    const clockFields = clockResponse!.json;
    const now = fuelU64(clockFields.timestamp_ms, "Sui Clock timestamp");
    if (fuelU64(fuel.last_updated, "Chain fuel last updated time") === now) return false;
    const configResponse = await readAssemblyMoveObject(client, world.fuelConfigId);
    const table = suiAssemblyFields(configResponse!.json.fuel_efficiency);
    const tableID = objectId(table?.id);
    if (!tableID) throw new Error("FuelConfig efficiency table ID is missing");
    const entry = await readAssemblyDynamicField(client, tableID, assemblyDynamicFieldName("u64", String(typeID)));
    const efficiencyFields = entry!.json;
    if (efficiencyFields.name !== undefined && fuelU64(efficiencyFields.name, "Fuel efficiency type") !== typeID) {
      throw new Error("Fuel efficiency entry belongs to another type");
    }
    const efficiency = fuelU64(efficiencyFields.value, `Fuel ${typeID} efficiency`);
    if (efficiency === 0n || efficiency > 100n || burnRate * efficiency > U64_MAX) throw new Error("Chain fuel efficiency or burn rate is invalid");
    const cycleMs = burnRate * efficiency / 100n;
    const elapsed = (now > burnStart ? now - burnStart : 0n) + previousElapsed;
    if (cycleMs === 0n || elapsed > U64_MAX) throw new Error("Chain fuel cycle duration or elapsed time is invalid");
    if (elapsed < cycleMs) return false;

    const ids = state.fields.connected_assembly_ids;
    if (!Array.isArray(ids)) throw new Error("Network node connected assembly IDs are missing");
    const connected: SuiAssemblyChainObject[] = [];
    const seen = new Set<string>();
    for (const rawID of ids) {
      const id = objectId(rawID);
      if (!id || seen.has(normalizeSuiAddress(id))) throw new Error("Network node contains invalid or duplicate connected assembly IDs");
      seen.add(normalizeSuiAddress(id));
      const target = await readObject(id, true);
      if (!target || target.kind === "network_node" || !sameId(target.networkNodeId, state.id)) {
        throw new Error(`Connected assembly ${id} cannot be brought offline by this Network Node`);
      }
      connected.push(target);
    }
    const tx = new Transaction();
    let [hotPotato] = tx.moveCall({ target: `${world.packageId}::network_node::update_fuel`, arguments: [
      tx.object(state.id), tx.object(world.fuelConfigId), tx.object(world.adminAclId), tx.object("0x6"),
    ] });
    // The final unit can expire while building. These calls safely pass through
    // an empty hot potato while fuel remains, and atomically offline all children
    // if execution exhausts it. The Move contract decides which case applies.
    for (const child of connected) {
      [hotPotato] = tx.moveCall({ target: `${callPackage(child)}::${child.kind}::offline_connected_${child.kind}`, arguments: [
        tx.object(child.id), hotPotato, tx.object(state.id), tx.object(world.energyConfigId),
      ] });
    }
    tx.moveCall({ target: `${world.packageId}::network_node::destroy_offline_assemblies`, arguments: [hotPotato] });
    assertSnapshotCurrent?.();
    await execute(`assembly:${assembly.itemId}:fuel-burn`, tx, undefined, assertSnapshotCurrent,
      assembly.ownerId);
    return true;
  }

  async function syncFuelIntent(assembly: AssemblySnapshot): Promise<void> {
    const intent = assembly.fuelIntent;
    if (!intent) return;
    if (typeof intent.id !== "string" || !intent.id || !Number.isSafeInteger(intent.quantityDelta) ||
        intent.quantityDelta === 0 || !Number.isSafeInteger(intent.typeID) || intent.typeID <= 0) {
      throw new Error(`Network node ${assembly.itemId} has an invalid fuel transfer intent`);
    }
    options.assertFuelSnapshotCurrent?.(assembly);
    const state = await readAssembly(assembly);
    if (!state) throw new Error(`Network node ${assembly.itemId} must be anchored before fuel sync`);
    const fuel = suiAssemblyFields(state.fields.fuel);
    const current = fuelU64(fuel?.quantity, "Chain fuel quantity");
    const currentType = fuelU64(suiAssemblyOption(fuel?.type_id) ?? 0, "Chain fuel type");
    const delta = BigInt(intent.quantityDelta);
    if (current > 0n && currentType !== BigInt(intent.typeID)) {
      throw new Error(`Network node ${assembly.itemId} chain fuel type differs from the transfer intent`);
    }
    if (current + delta < 0n) throw new Error(`Network node ${assembly.itemId} has insufficient chain fuel for withdrawal`);
    let volume = 0n;
    if (delta > 0n) {
      volume = fuelU64(assembly.fuel.unitVolume, "Fuel transfer unit volume");
      if (volume === 0n) throw new Error(`Network node ${assembly.itemId} has invalid fuel transfer volume`);
      if (current > 0n && fuelU64(suiAssemblyOption(fuel?.unit_volume) ?? 0, "Chain fuel unit volume") !== volume) {
        throw new Error(`Network node ${assembly.itemId} chain fuel unit volume differs from the transfer intent`);
      }
      const capacity = fuelU64(fuel?.max_capacity, "Chain fuel capacity");
      if (current + delta > U64_MAX || (current + delta) * volume > capacity) {
        throw new Error(`Network node ${assembly.itemId} fuel transfer exceeds chain capacity`);
      }
    }
    const tx = new Transaction();
    await withCaps(tx, assembly.ownerId, [state], ([cap]) => {
      if (delta > 0n) tx.moveCall({ target: `${world.packageId}::network_node::deposit_fuel`, arguments: [
        tx.object(state.id), tx.object(world.adminAclId), cap, tx.pure.u64(intent.typeID),
        tx.pure.u64(volume), tx.pure.u64(delta), tx.object("0x6"),
      ] });
      else tx.moveCall({ target: `${world.packageId}::network_node::withdraw_fuel`, arguments: [
        tx.object(state.id), tx.object(world.adminAclId), cap, tx.pure.u64(intent.typeID), tx.pure.u64(-delta),
      ] });
    });
    options.assertFuelSnapshotCurrent?.(assembly);
    await execute(`assembly:${assembly.itemId}:fuel:${intent.id}`, tx, assembly.ownerId,
      () => options.assertFuelSnapshotCurrent?.(assembly));
  }

  async function syncFuel(assembly: AssemblySnapshot): Promise<void> {
    if (assembly.kind !== "network_node") return;
    if (options.fuelAuthority) return syncFuelIntent(assembly);
    options.assertFuelSnapshotCurrent?.(assembly);
    const state = await readAssembly(assembly);
    if (!state) throw new Error(`Network node ${assembly.itemId} must be anchored before fuel sync`);
    const fuel = suiAssemblyFields(state.fields.fuel);
    const current = BigInt(fuel.quantity);
    const desired = BigInt(assembly.fuel.quantity);
    const currentType = suiAssemblyOption(fuel.type_id);
    const volume = suiAssemblyOption(fuel.unit_volume);
    const sameType = String(currentType) === String(assembly.fuel.typeId);
    if (current > 0n && sameType && BigInt(volume) !== BigInt(assembly.fuel.unitVolume)) {
      throw new Error(`Network node ${assembly.itemId} fuel unit volume differs from local state`);
    }
    if (desired > 0n && (assembly.fuel.typeId <= 0 || BigInt(assembly.fuel.unitVolume) <= 0n)) {
      throw new Error(`Network node ${assembly.itemId} has invalid local fuel`);
    }
    if (current === desired && (desired === 0n || sameType)) return;
    const tx = new Transaction();
    await withCaps(tx, assembly.ownerId, [state], ([cap]) => {
      const withdraw = sameType ? (current > desired ? current - desired : 0n) : current;
      const deposit = sameType ? (desired > current ? desired - current : 0n) : desired;
      if (withdraw > 0n) tx.moveCall({ target: `${world.packageId}::network_node::withdraw_fuel`, arguments: [
        tx.object(state.id), tx.object(world.adminAclId), cap, tx.pure.u64(currentType), tx.pure.u64(withdraw),
      ] });
      if (deposit > 0n) tx.moveCall({ target: `${world.packageId}::network_node::deposit_fuel`, arguments: [
        tx.object(state.id), tx.object(world.adminAclId), cap, tx.pure.u64(assembly.fuel.typeId),
        tx.pure.u64(assembly.fuel.unitVolume), tx.pure.u64(deposit), tx.object("0x6"),
      ] });
    });
    options.assertFuelSnapshotCurrent?.(assembly);
    await execute(`assembly:${assembly.itemId}:fuel`, tx, assembly.ownerId,
      () => options.assertFuelSnapshotCurrent?.(assembly));
  }

  async function configureFuelEfficiency(typeId: number, efficiency: number): Promise<void> {
    // The deployed legacy contract rejects efficiencies below 10. This fallback
    // supplies absent defaults; authoritative existing chain rates stay intact.
    const contractEfficiency = typeId === 77818 && efficiency === 8 ? 10 : efficiency;
    if (!Number.isSafeInteger(typeId) || typeId <= 0 || !Number.isInteger(contractEfficiency) || contractEfficiency < 10 || contractEfficiency > 100) {
      throw new Error(`Fuel ${typeId} efficiency ${efficiency} cannot be represented by the deployed contract (10–100 percent)`);
    }
    const response = await readAssemblyMoveObject(client, world.fuelConfigId);
    const config = response!.json;
    const table = suiAssemblyFields(config.fuel_efficiency);
    const tableId = objectId(table?.id);
    if (!tableId) throw new Error("FuelConfig efficiency table ID is missing");
    const entry = await readAssemblyDynamicField(client, tableId, assemblyDynamicFieldName("u64", String(typeId)), true);
    const fields = entry?.json;
    if (options.fuelAuthority && fields) {
      const current = fuelU64(fields.value, `Fuel ${typeId} efficiency`);
      if (current === 0n || current > 100n) throw new Error(`Fuel ${typeId} chain efficiency is outside the valid range`);
      return;
    }
    if (fields && String(fields.value) === String(contractEfficiency)) return;
    const tx = new Transaction();
    tx.moveCall({ target: `${world.packageId}::fuel::set_fuel_efficiency`, arguments: [
      tx.object(world.fuelConfigId), tx.object(world.adminAclId), tx.pure.u64(typeId), tx.pure.u64(contractEfficiency),
    ] });
    await execute(`fuel:${typeId}:efficiency`, tx);
  }

  /** Read the authoritative energy table without modifying deployed game balance. */
  async function readEnergyRequirements(): Promise<Array<{ typeID: number; energyRequired: number }>> {
    const response = await readAssemblyMoveObject(client, world.energyConfigId);
    const config = response!.json;
    const table = suiAssemblyFields(config.assembly_energy);
    const tableId = objectId(table?.id);
    if (!tableId) throw new Error("EnergyConfig assembly energy table ID is missing");
    const requirements = new Map<number, number>();
    const cursors = new Set<string>();
    let cursor: string | null = null;
    do {
      const page = await client.listDynamicFields({ parentId: tableId, cursor, limit: 50 });
      const values = await Promise.all(page.dynamicFields.map(async entry => {
        if (entry.name.type !== "u64") throw new Error("EnergyConfig contains a non-u64 assembly type");
        const name = bcs.u64().parse(entry.name.bcs);
        const typeID = Number(name);
        if (!Number.isSafeInteger(typeID) || typeID <= 0) throw new Error("EnergyConfig contains an invalid assembly type");
        const result = await readAssemblyDynamicField(client, tableId, entry.name);
        const fields = result!.json;
        const energyRequired = fields && Number(fields.value);
        if (!fields || String(fields.name) !== String(name) ||
            !Number.isSafeInteger(energyRequired) || energyRequired < 0) {
          throw new Error(`Cannot read energy requirement for assembly type ${typeID}`);
        }
        return { typeID, energyRequired };
      }));
      for (const entry of values) {
        if (requirements.has(entry.typeID)) throw new Error("EnergyConfig contains duplicate assembly types");
        requirements.set(entry.typeID, entry.energyRequired);
      }
      cursor = page.hasNextPage ? page.cursor : null;
      if (page.hasNextPage && (!cursor || cursors.has(cursor))) throw new Error("EnergyConfig pagination did not advance");
      if (cursor) cursors.add(cursor);
    } while (cursor);
    if (table.size !== undefined && BigInt(table.size) !== BigInt(requirements.size)) {
      throw new Error("EnergyConfig changed during reading; retry the current table");
    }
    if (response!.version) {
      const latest = await client.getObject({ objectId: world.energyConfigId });
      if (latest.object.version !== response!.version) {
        throw new Error("EnergyConfig changed during reading; retry the current table");
      }
    }
    return [...requirements].map(([typeID, energyRequired]) => ({ typeID, energyRequired }))
      .sort((a, b) => a.typeID - b.typeID);
  }

  async function addStatusCalls(tx: Transaction, assembly: AssemblySnapshot, state: SuiAssemblyChainObject, desiredOnline: boolean,
    relocationPackageID?: string) {
    let connected: SuiAssemblyChainObject[] = [];
    if (assembly.kind === "network_node" && !desiredOnline) {
      for (const rawId of state.fields.connected_assembly_ids ?? []) {
        const id = objectId(rawId);
        if (!id) throw new Error("Network node contains an invalid connected assembly ID");
        const target = await readObject(id, true);
        if (!target || target.kind === "network_node") throw new Error(`Connected assembly ${id} cannot be brought offline`);
        connected.push(target);
      }
    }
    if (!options.fuelAuthority && assembly.kind === "network_node" && desiredOnline &&
      (BigInt(assembly.fuel.quantity) <= 0n || assembly.fuel.typeId <= 0)) {
      throw new Error(`Network node ${assembly.itemId} is locally online without available fuel; cannot mirror online state`);
    }
    if (assembly.kind === "network_node" && desiredOnline) {
      const fuel = suiAssemblyFields(state.fields.fuel);
      if (options.fuelAuthority && (fuelU64(fuel?.quantity, "Chain fuel quantity") === 0n ||
          fuelU64(suiAssemblyOption(fuel?.type_id) ?? 0, "Chain fuel type") === 0n)) {
        throw new Error(`Network node ${assembly.itemId} has no available chain fuel`);
      }
      if (!options.fuelAuthority && (BigInt(fuel.quantity) !== BigInt(assembly.fuel.quantity) ||
          String(suiAssemblyOption(fuel.type_id)) !== String(assembly.fuel.typeId) ||
          String(suiAssemblyOption(fuel.unit_volume)) !== String(assembly.fuel.unitVolume))) {
        throw new Error(`Network node ${assembly.itemId} fuel must be synchronized before bringing it online`);
      }
    }
    await withCaps(tx, assembly.ownerId, [state], ([cap]) => {
      if (assembly.kind === "network_node") {
        if (desiredOnline) {
          tx.moveCall({ target: `${world.packageId}::network_node::online`, arguments: [tx.object(state.id), cap, tx.object("0x6")] });
          // Legacy local-authority mode replaces the native startup charge.
          if (!options.fuelAuthority) tx.moveCall({ target: `${world.packageId}::network_node::deposit_fuel`, arguments: [
            tx.object(state.id), tx.object(world.adminAclId), cap, tx.pure.u64(assembly.fuel.typeId),
            tx.pure.u64(assembly.fuel.unitVolume), tx.pure.u64(1), tx.object("0x6"),
          ] });
        } else {
          // Native offline settles elapsed fuel. Only legacy local-authority mode
          // empties and restores the tank to avoid charging its local burn twice.
          const fuel = suiAssemblyFields(state.fields.fuel);
          const currentQuantity = BigInt(fuel.quantity);
          if (!options.fuelAuthority && currentQuantity > 0n) tx.moveCall({ target: `${world.packageId}::network_node::withdraw_fuel`, arguments: [
            tx.object(state.id), tx.object(world.adminAclId), cap,
            tx.pure.u64(suiAssemblyOption(fuel.type_id)), tx.pure.u64(currentQuantity),
          ] });
          let [hotPotato] = tx.moveCall({ target: `${world.packageId}::network_node::offline`, arguments: [
            tx.object(state.id), tx.object(world.fuelConfigId), cap, tx.object("0x6"),
          ] });
          for (const item of connected) {
            [hotPotato] = tx.moveCall({ target: `${callPackage(item, relocationPackageID)}::${item.kind}::offline_connected_${item.kind}`,
              arguments: [tx.object(item.id), hotPotato, tx.object(state.id), tx.object(world.energyConfigId)] });
          }
          tx.moveCall({ target: `${world.packageId}::network_node::destroy_offline_assemblies`, arguments: [hotPotato] });
          if (!options.fuelAuthority && assembly.fuel.quantity > 0) tx.moveCall({ target: `${world.packageId}::network_node::deposit_fuel`, arguments: [
            tx.object(state.id), tx.object(world.adminAclId), cap, tx.pure.u64(assembly.fuel.typeId),
            tx.pure.u64(assembly.fuel.unitVolume), tx.pure.u64(assembly.fuel.quantity), tx.object("0x6"),
          ] });
        }
      } else {
        const status = desiredOnline ? "online" : "offline";
        const args = [tx.object(state.id), tx.object(state.networkNodeId!), tx.object(world.energyConfigId), cap];
        if (state.travelRevision) args.push(tx.pure.u64(state.travelRevision));
        tx.moveCall({ target: `${callPackage(state, relocationPackageID)}::${assembly.kind}::${status}${state.travelRevision ? "_at_travel_revision" : ""}`,
          arguments: args });
      }
    });
    return connected.map(item => item.id);
  }

  /** Construct only the allowlisted status calls; wallet sponsorship reuses this builder. */
  async function buildStatusTransaction(assembly: AssemblySnapshot) {
    if (assembly.kind === "network_node") options.assertFuelSnapshotCurrent?.(assembly);
    const state = await readAssembly(assembly);
    if (!state) throw new Error(`Assembly ${assembly.itemId} must be anchored before status sync`);
    const desiredOnline = assembly.status === 2;
    if (state.online === desiredOnline) return null;
    if (isDetachedNetworkBinding(assembly)) {
      throw new Error(`Assembly ${assembly.itemId} requires an approved Network Node before going online`);
    }
    const tx = new Transaction();
    const connectedAssemblyIds = await addStatusCalls(tx, assembly, state, desiredOnline);
    if (assembly.kind === "network_node") options.assertFuelSnapshotCurrent?.(assembly);
    return { transaction: tx, connectedAssemblyIds };
  }

  async function syncStatus(assembly: AssemblySnapshot, assertStatusCurrent?: () => void): Promise<void> {
    const assertAnchored = () => {
      options.assertAssemblyAnchored?.(assembly, true);
      assertStatusCurrent?.();
    };
    assertAnchored();
    const built = await buildStatusTransaction(assembly);
    if (!built) return;
    let nodeEnergy: SuiAssemblyEnergyState | undefined;
    const nodeId = assembly.status === 2 ? assembly.networkNodeId : null;
    const powerBudget = nodeId ? options.getRelocationPowerBudget : undefined;
    if (nodeId && powerBudget?.(assembly).reserved) {
      const node = await readObject(deriveId(nodeId));
      if (node) nodeEnergy = readNodeEnergy(node);
    }
    function assertPowerBudget() {
      const budget = powerBudget?.(assembly, nodeEnergy);
      if (budget?.reserved && (!nodeEnergy ||
          nodeEnergy.energyUsed + budget.reserved + budget.required > nodeEnergy.currentEnergyProduction)) {
        throw Object.assign(new Error(`Network Node has insufficient energy for assembly ${assembly.itemId} and moving assemblies`),
          { code: "NETWORK_NODE_ENERGY_EXCEEDED" });
      }
    }
    assertAnchored();
    assertPowerBudget();
    await execute(`assembly:${assembly.itemId}:${assembly.status === 2 ? "online" : "offline"}`, built.transaction, assembly.ownerId,
      () => { assertAnchored(); assertPowerBudget(); if (assembly.kind === "network_node") options.assertFuelSnapshotCurrent?.(assembly); });
  }

  async function retireReleasedAssembly(
    assembly: AssemblySnapshot,
    expectedReleasedRevision: number,
    retirementPackageID: string,
    assertStillDestroyed: () => void,
  ): Promise<"retired" | "never-created"> {
    const { relocation, locationRegistryId } = world;
    if (!relocation || !locationRegistryId || !/^0x[0-9a-f]{1,64}$/i.test(retirementPackageID) ||
        BigInt(retirementPackageID) === 0n) {
      throw new Error(`Assembly ${assembly.itemId} has no configured released retirement deployment`);
    }
    if (!Number.isSafeInteger(expectedReleasedRevision) || expectedReleasedRevision < 0) {
      throw new Error(`Assembly ${assembly.itemId} has an invalid released retirement revision`);
    }
    const id = deriveId(assembly.itemId);
    const markerName = { type: "vector<u8>", bcs: bcs.vector(bcs.u8()).serialize([
      ...Buffer.from("evejs:assembly-retirement:v1"), ...Buffer.from(normalizeSuiAddress(id).slice(2), "hex"),
    ]).toBytes() };

    async function hasRetirementProof() {
      const marker = await readAssemblyDynamicField(client, locationRegistryId, markerName, true);
      if (!marker) return false;
      if (expectedReleasedRevision === 0 ||
          localFuelInteger(marker.json.value, "Released retirement revision") !== expectedReleasedRevision) {
        throw new Error(`Assembly ${assembly.itemId} has a different terminal retirement revision`);
      }
      return true;
    }

    assertStillDestroyed();
    if (await hasRetirementProof()) {
      assertStillDestroyed();
      return "retired";
    }
    let state: SuiAssemblyChainObject | null;
    try { state = await readObject(id, true); }
    catch (error) {
      if (error?.code !== "CHAIN_ASSEMBLY_TOMBSTONE") throw error;
      // The index may expose the deletion before the LocationRegistry field.
      if (!await hasRetirementProof()) throw new Error(`Assembly ${assembly.itemId} is missing without a released retirement proof`);
      assertStillDestroyed();
      return "retired";
    }
    if (!state) {
      if (expectedReleasedRevision > 0) throw new Error(`Previously released assembly ${assembly.itemId} is missing without retirement proof`);
      assertStillDestroyed();
      return "never-created";
    }
    const splitPackage = state.kind === "gate" ? relocation.gatePackageId ?? world.gate?.packageId
      : state.kind === "turret" ? world.turret?.packageId : undefined;
    const packageID = normalizeSuiAddress(splitPackage ?? retirementPackageID);

    const marker = state.kind === "gate"
      ? { released: Boolean(state.released), revision: state.travelRevision ?? 0 }
      : await readRelocationMarker(id, `${relocation.typeOrigin}::location::RelocationKey`);
    if (expectedReleasedRevision === 0 || !state.released || state.online || !marker?.released ||
        marker.revision !== expectedReleasedRevision || !sameLocationHash(state.locationHash, transitLocationHash(id, expectedReleasedRevision))) {
      throw new Error(`Assembly ${assembly.itemId} differs from its recorded released phase or revision`);
    }
    await assertAssemblyIdentity(assembly, state);
    const cap = await readAssemblyMoveObject(client, state.ownerCapId);
    if (!sameId(objectId(cap!.json.authorized_object_id), id) ||
        !sameId(cap!.owner?.AddressOwner ?? cap!.owner?.ObjectOwner, deriveId(String(assembly.ownerId)))) {
      throw new Error(`OwnerCap ${state.ownerCapId} no longer authorizes assembly ${assembly.itemId}`);
    }
    if (state.kind === "storage_unit" || state.kind === "gate" || state.kind === "turret") {
      if (!Object.hasOwn(state.fields, "extension") || suiAssemblyOption(state.fields.extension) !== null) {
        throw releasedRetirementBlocked(`Assembly ${assembly.itemId} has an active or unverified extension`);
      }
    }
    if (state.kind === "storage_unit") {
      if (!Array.isArray(state.fields.inventory_keys)) throw releasedRetirementBlocked(`Storage ${assembly.itemId} inventories are unverified`);
      await assertStorageInventoriesEmpty(assembly.itemId, state, state.fields.inventory_keys);
    }
    if (state.kind === "network_node") {
      const fuel = suiAssemblyFields(state.fields.fuel);
      if (localFuelInteger(fuel?.quantity, "Network Node retirement fuel") !== 0) {
        throw releasedRetirementBlocked(`Network Node ${assembly.itemId} still contains fuel; preserving custody`);
      }
      if (!Array.isArray(state.fields.connected_assembly_ids) || state.fields.connected_assembly_ids.length > 0) {
        throw releasedRetirementBlocked(`Network Node ${assembly.itemId} still has, or may have, connected assemblies`);
      }
      if (hasActiveRetirementEnergy(state)) {
        throw releasedRetirementBlocked(`Network Node ${assembly.itemId} still has active fuel or energy`);
      }
    }

    const tx = new Transaction();
    if (state.kind === "gate") {
      if (!Object.hasOwn(state.fields, "linked_gate_id")) throw releasedRetirementBlocked(`Gate ${assembly.itemId} link is unverified`);
      const linked = suiAssemblyOption(state.fields.linked_gate_id);
      if (linked !== null) {
        const linkedID = objectId(linked);
        const other = linkedID && !sameId(linkedID, id) ? await readObject(linkedID, true) : null;
        if (other?.kind !== "gate" || !sameId(objectId(suiAssemblyOption(other.fields.linked_gate_id)), id)) {
          throw releasedRetirementBlocked(`Gate ${assembly.itemId} has an inconsistent chain link`);
        }
        tx.moveCall({ target: `${packageID}::gate::unlink_gates_by_admin`, arguments: [
          tx.object(id), tx.object(other.id), tx.object(world.adminAclId),
        ] });
      }
    }

    const args = [tx.object(id)];
    if (state.networkNodeId && state.kind !== "network_node") {
      const node = await readObject(state.networkNodeId, true);
      const dependents = node?.fields.connected_assembly_ids;
      if (node?.kind !== "network_node" || !Array.isArray(dependents) ||
          !dependents.some(dependent => sameId(objectId(dependent), id))) {
        throw releasedRetirementBlocked(`Assembly ${assembly.itemId} bound Network Node membership is unverified`);
      }
      if (node.released && hasActiveRetirementEnergy(node)) {
        throw releasedRetirementBlocked(`Assembly ${assembly.itemId} is attached to a released Network Node with active fuel or energy`);
      }
      args.push(tx.object(node.id));
    }
    const variant = args.length === 2 ? "retire_released_with_node" : "retire_released";
    tx.moveCall({ target: `${packageID}::${state.kind}::${variant}`, arguments: [
      ...args, tx.object(locationRegistryId), tx.object(world.adminAclId), tx.pure.u64(expectedReleasedRevision),
    ] });
    assertStillDestroyed();
    await execute(`assembly:${assembly.itemId}:retire-released:${expectedReleasedRevision}`, tx, undefined, assertStillDestroyed, assembly.ownerId);
    if (!await hasRetirementProof()) throw new Error(`Assembly ${assembly.itemId} released retirement is not yet confirmed`);
    assertStillDestroyed();
    return "retired";
  }

  function releasedRetirementBlocked(message: string) {
    return Object.assign(new Error(message), { code: "CHAIN_ASSEMBLY_RETIREMENT_BLOCKED" });
  }

  function hasActiveRetirementEnergy(state: SuiAssemblyChainObject) {
    const fuel = suiAssemblyFields(state.fields.fuel);
    const energy = suiAssemblyFields(state.fields.energy_source);
    return fuel?.is_burning !== false || localFuelInteger(energy?.current_energy_production, "Retirement energy production") !== 0 ||
      localFuelInteger(energy?.total_reserved_energy, "Retirement energy reservations") !== 0;
  }

  async function assertStorageInventoriesEmpty(itemId: string, state: SuiAssemblyChainObject, inventoryKeys: unknown[]) {
    for (const keyValue of inventoryKeys) {
      const key = objectId(keyValue);
      if (!key) throw new Error(`Storage ${itemId} contains an invalid inventory key`);
      const inventory = await readInventory(state.id, key);
      const items = suiAssemblyFields(inventory.items)?.contents;
      if (!Array.isArray(items) || items.length !== 0 || BigInt(inventory.used_capacity) !== 0n) {
        throw releasedRetirementBlocked(`Storage ${itemId} contains chain inventory; refusing destructive removal`);
      }
    }
  }

  /** Only call for a previously confirmed mirror which has disappeared locally. */
  async function removeAssembly(assembly: AssemblySnapshot): Promise<void> {
    const assertAnchored = () => options.assertAssemblyAnchored?.(assembly, true);
    assertAnchored();
    const id = deriveId(assembly.itemId);
    // An already-deleted UID is a successful removal, never a reason to reanchor.
    try { await client.getObject({ objectId: id }); }
    catch (error) {
      if (isMissingSuiObject(error) || error instanceof ObjectError && error.reason === "deleted") return;
      throw error;
    }
    const state = await readAssembly(assembly);
    if (!state) return;
    if (state.online) throw new Error(`Assembly ${assembly.itemId} must be offline before removal`);
    if (suiAssemblyOption(state.fields.linked_gate_id)) {
      throw new Error(`Gate ${assembly.itemId} must be unlinked before removal`);
    }
    if (state.kind === "storage_unit") {
      await assertStorageInventoriesEmpty(assembly.itemId, state, state.fields.inventory_keys ?? []);
    }
    if (state.kind === "network_node") {
      if (BigInt(suiAssemblyFields(state.fields.fuel).quantity) !== 0n) {
        throw new Error(`Network node ${assembly.itemId} still contains fuel`);
      }
      if ((state.fields.connected_assembly_ids ?? []).length) {
        throw new Error(`Network node ${assembly.itemId} still has connected assemblies`);
      }
    }
    const tx = new Transaction();
    if (state.kind === "network_node") {
      const [orphans] = tx.moveCall({ target: `${world.packageId}::network_node::unanchor`, arguments: [
        tx.object(state.id), tx.object(world.adminAclId),
      ] });
      tx.moveCall({ target: `${world.packageId}::network_node::destroy_network_node`, arguments: [
        tx.object(state.id), orphans, tx.object(world.adminAclId),
      ] });
    } else if (isDetachedNetworkBinding(assembly)) {
      tx.moveCall({ target: `${worldModulePackage(world, state.kind).packageId}::${state.kind}::unanchor_orphan`, arguments: [
        tx.object(state.id), tx.object(world.adminAclId),
      ] });
    } else {
      tx.moveCall({ target: `${callPackage(state)}::${state.kind}::unanchor`, arguments: [
        tx.object(state.id), tx.object(state.networkNodeId!), tx.object(world.energyConfigId), tx.object(world.adminAclId),
      ] });
    }
    await execute(`assembly:${assembly.itemId}:unanchor`, tx, undefined, assertAnchored, assembly.ownerId);
  }

  return { deriveId, readAssembly, readObject, relocateAssembly, retireReleasedAssembly, ensureAssembly, syncMetadata, configureFuelEfficiency, readEnergyRequirements,
    readFuelState, readEnergyState, updateFuel, syncFuel, syncStatus, buildStatusTransaction, removeAssembly, withCaps };
}
export type SuiAssemblyChain = ReturnType<typeof createSuiAssemblyChain>;
