import { bcs } from "@mysten/sui/bcs";
import type { Ed25519Keypair } from "@mysten/sui/keypairs/ed25519";
import { Transaction } from "@mysten/sui/transactions";
import { deriveObjectID, normalizeSuiAddress } from "@mysten/sui/utils";
import type { SuiAssemblyChain } from "./suiAssemblyChain";
import { type AssemblyReadClient, assemblyDynamicFieldName, readAssemblyDynamicField, readAssemblyMoveObject } from "./suiAssemblyGrpc";
import { normalizeStructTag } from "@mysten/sui/utils";
import type { AssemblySnapshot } from "./suiAssemblySnapshot";
import { replaceConfirmedSuiTravelRoutes, type SuiTravelRouteIdentity } from "./suiGateSync";
import { worldModulePackage, type SuiWorldPackages } from "./suiWorldPackages";

export type SuiContentsCharacter = {
  id: string;
  address: string;
  ownerCapId: string;
};

type ContentsOptions = {
  client: AssemblyReadClient;
  world: SuiWorldPackages & {
    objectRegistryId?: string;
    adminAclId: string;
    gateConfigId: string;
    serverAddressRegistryId: string;
    catapultPackageId: string;
    catapultTypeOrigin: string;
    catapultRegistryId: string;
    relocation?: { packageId: string; typeOrigin: string; gatePackageId?: string; travelTypeOrigin?: string; gateRouteTypeOrigin?: string; catapultTravelTypeOrigin?: string };
  };
  chain: SuiAssemblyChain;
  execute(label: string, transaction: Transaction, ownerId?: number, assertSnapshotCurrent?: () => void,
    gasPayerOwnerId?: number): Promise<unknown>;
  getCharacter(ownerId: number): Promise<SuiContentsCharacter>;
  serverSigner: Ed25519Keypair;
  now?: () => number;
  /** Reject inventory changes made while chain reads or transaction builds await RPC. */
  assertInventorySnapshotCurrent?: (snapshot: AssemblySnapshot) => void;
  /** Reject relinking or moving gates while a proof or transaction awaits RPC. */
  assertGateSnapshotCurrent?: (snapshot: AssemblySnapshot) => void;
};

export type SuiGateChainStatus = {
  gateObjectID: string;
  linkedGateObjectID: string | null;
  maxDistanceMeters?: string;
  distanceMeters?: string;
  online: boolean;
  reciprocal: boolean;
  synchronized: boolean;
  routeAvailable: boolean;
  destinationSolarSystemId?: string | null;
};

type InventoryItem = { itemId: string; typeId: string; quantity: number; unitVolume: string };
export type SuiStorageInventoryStatus = {
  assemblyId: string;
  online: boolean;
  synchronized: boolean;
  partitions: Array<{
    characterId: number;
    characterObjectId: string;
    inventoryKey: string;
    isOwner: boolean;
    maxCapacity: string;
    usedCapacity: string;
    items: InventoryItem[];
    synchronized: boolean;
  }>;
};
type InventoryPartition = {
  key: string;
  ownerId: number;
  character: SuiContentsCharacter;
  capKind: "storage_unit" | "character";
  capObjectId: string;
  maxCapacity: bigint;
  current: Map<string, InventoryItem>;
  desired: Map<string, InventoryItem>;
};
type InventoryChange = { item: InventoryItem; quantity: number; mint: boolean };

const U64_MAX = (1n << 64n) - 1n;
const U32_MAX = 0xffffffff;
const LocationProofMessage = bcs.struct("LocationProofMessage", {
  server_address: bcs.Address,
  player_address: bcs.Address,
  source_structure_id: bcs.Address,
  source_location_hash: bcs.vector(bcs.u8()),
  target_structure_id: bcs.Address,
  target_location_hash: bcs.vector(bcs.u8()),
  distance: bcs.u64(),
  data: bcs.vector(bcs.u8()),
  deadline_ms: bcs.u64(),
});
const CatapultKey = bcs.struct("CatapultKey", { gate_id: bcs.Address });

function fields(value: any): any {
  return value && typeof value === "object" && value.fields ? value.fields : value;
}

function objectId(value: any, label: string): string {
  const raw = fields(value);
  const id = typeof raw === "string" ? raw : raw?.id;
  if (typeof id !== "string" || !/^0x[0-9a-fA-F]{1,64}$/.test(id)) {
    throw new Error(`Invalid ${label} in Sui assembly state`);
  }
  return normalizeSuiAddress(id);
}

function uint(value: unknown, bits: 32 | 64, label: string): bigint {
  if (typeof value === "number" && !Number.isSafeInteger(value)) {
    throw new Error(`${label} must be a safe integer or decimal string`);
  }
  if (!/^\d+$/.test(String(value))) throw new Error(`${label} must be an unsigned integer`);
  const n = BigInt(String(value));
  if (n > (bits === 32 ? BigInt(U32_MAX) : U64_MAX)) throw new Error(`${label} exceeds u${bits}`);
  return n;
}

function optionalId(value: any): string | null {
  if (value === null || value === undefined) return null;
  const raw = fields(value);
  const values = Array.isArray(raw) ? raw : raw?.vec;
  if (Array.isArray(values)) {
    if (values.length === 0) return null;
    if (values.length === 1) return objectId(values[0], "linked gate ID");
  }
  if (typeof raw === "string") return objectId(raw, "linked gate ID");
  throw new Error("Invalid linked gate option in Sui assembly state");
}

/** Match the world's raw PersonalMessage intent, which intentionally omits an extra BCS byte-vector envelope. */
export async function createAssemblyLocationProof(options: {
  signer: Ed25519Keypair;
  playerAddress: string;
  sourceId: string;
  sourceHash: number[];
  targetId: string;
  targetHash: number[];
  distance: string;
  data?: number[];
  deadlineMs: number;
}): Promise<Uint8Array> {
  for (const hash of [options.sourceHash, options.targetHash]) {
    if (hash.length !== 32 || hash.some((v) => !Number.isInteger(v) || v < 0 || v > 255)) {
      throw new Error("Assembly location proof requires two 32-byte hashes");
    }
  }
  const message = LocationProofMessage.serialize({
    server_address: options.signer.toSuiAddress(),
    player_address: options.playerAddress,
    source_structure_id: options.sourceId,
    source_location_hash: options.sourceHash,
    target_structure_id: options.targetId,
    target_location_hash: options.targetHash,
    distance: uint(options.distance, 64, "proof distance"),
    data: options.data ?? [],
    deadline_ms: uint(options.deadlineMs, 64, "proof deadline"),
  }).toBytes();
  const signed = await options.signer.signWithIntent(message, "PersonalMessage");
  const signature = bcs.vector(bcs.u8()).serialize(Buffer.from(signed.signature, "base64")).toBytes();
  const proof = new Uint8Array(message.length + signature.length);
  proof.set(message);
  proof.set(signature, message.length);
  return proof;
}

function gateDistanceProofData(sourceRevision: number, destinationRevision: number): number[] {
  if (sourceRevision === 0 && destinationRevision === 0) return [];
  return [
    ...Buffer.from("evejs:gate-distance:v1", "ascii"),
    ...bcs.u64().serialize(sourceRevision).toBytes(),
    ...bcs.u64().serialize(destinationRevision).toBytes(),
  ];
}

export function aggregateAssemblyInventory(items: AssemblySnapshot["inventory"]): Map<number, Map<string, InventoryItem>> {
  const owners = new Map<number, Map<string, InventoryItem>>();
  for (const item of items) {
    if (!Number.isSafeInteger(item.ownerId) || item.ownerId <= 0) throw new Error("Inventory owner must be a game character ID");
    const typeId = uint(item.typeId, 64, "inventory type ID").toString();
    const itemId = uint(item.itemId, 64, "inventory item ID").toString();
    if (typeId === "0" || itemId === "0") throw new Error("Inventory type and item IDs must be positive");
    const quantity = Number(uint(item.quantity, 32, "inventory quantity"));
    const unitVolume = uint(item.unitVolume, 64, "inventory unit volume").toString();
    if (quantity === 0) continue;
    let inventory = owners.get(item.ownerId);
    if (!inventory) owners.set(item.ownerId, inventory = new Map());
    const previous = inventory.get(typeId);
    if (previous) {
      if (previous.unitVolume !== unitVolume) throw new Error(`Conflicting unit volumes for inventory type ${typeId}`);
      const total = previous.quantity + quantity;
      if (total > U32_MAX) throw new Error(`Inventory type ${typeId} total exceeds u32`);
      previous.quantity = total;
      if (BigInt(itemId) < BigInt(previous.itemId)) previous.itemId = itemId;
    } else {
      inventory.set(typeId, { itemId, typeId, quantity, unitVolume });
    }
  }
  return owners;
}

function inventoryItems(inventory: any): Map<string, InventoryItem> {
  const entries = fields(inventory.items)?.contents;
  if (!Array.isArray(entries)) throw new Error("Malformed Sui storage inventory item map");
  const items = new Map<string, InventoryItem>();
  let used = 0n;
  for (const entry of entries) {
    const pair = fields(entry);
    const value = fields(pair.value);
    const typeId = uint(pair.key, 64, "chain inventory type ID").toString();
    if (String(value.type_id) !== typeId || items.has(typeId)) throw new Error("Inconsistent Sui inventory type map");
    const item = {
      typeId,
      itemId: uint(value.item_id, 64, "chain inventory item ID").toString(),
      quantity: Number(uint(value.quantity, 32, "chain inventory quantity")),
      unitVolume: uint(value.volume, 64, "chain inventory unit volume").toString(),
    };
    used += BigInt(item.quantity) * BigInt(item.unitVolume);
    items.set(typeId, item);
  }
  if (used !== uint(inventory.used_capacity, 64, "chain used capacity")) throw new Error("Inconsistent Sui inventory used capacity");
  return items;
}

function partitionChanges(partition: InventoryPartition): InventoryChange[] {
  const removals: InventoryChange[] = [];
  const additions: InventoryChange[] = [];
  let desiredVolume = 0n;
  for (const desired of partition.desired.values()) desiredVolume += BigInt(desired.quantity) * BigInt(desired.unitVolume);
  if (desiredVolume > partition.maxCapacity) throw new Error(`Inventory for character ${partition.ownerId} exceeds on-chain capacity`);
  for (const typeId of new Set([...partition.current.keys(), ...partition.desired.keys()])) {
    const current = partition.current.get(typeId);
    const desired = partition.desired.get(typeId);
    // Move preserves the first volume per type. Burn the old entry completely before replacing that volume.
    const replace = current && desired && current.unitVolume !== desired.unitVolume;
    const remove = current ? current.quantity - (replace ? 0 : desired?.quantity || 0) : 0;
    const add = desired ? desired.quantity - (replace ? 0 : current?.quantity || 0) : 0;
    if (remove > 0) removals.push({ item: current!, quantity: remove, mint: false });
    if (add > 0) additions.push({ item: desired!, quantity: add, mint: true });
  }
  return [...removals, ...additions];
}

export function createSuiAssemblyContents(options: ContentsOptions) {
  const { client, world, chain, execute, getCharacter, serverSigner } = options;
  const now = options.now || Date.now;
  const target = (module: string, name: string) => `${worldModulePackage(world, module).packageId}::${module}::${name}`;
  const catapultTarget = (name: string) => `${world.catapultPackageId}::catapult::${name}`;
  const travelGatePackage = world.relocation?.travelTypeOrigin
    ? world.relocation.gatePackageId ?? world.relocation.packageId : undefined;
  const gateLinkTarget = (name: string) => `${travelGatePackage ?? worldModulePackage(world, "gate").packageId}::gate::${name}`;

  async function readInventory(snapshot: AssemblySnapshot) {
    if (snapshot.kind !== "storage_unit") throw new Error(`Assembly ${snapshot.itemId} is not a storage unit`);
    const assembly = await chain.readAssembly(snapshot);
    if (!assembly) throw new Error(`Storage unit ${snapshot.itemId} has not been anchored on Sui`);
    const desired = aggregateAssemblyInventory(snapshot.inventory);
    const partitions = new Map<string, InventoryPartition>();
    const owner = await getCharacter(snapshot.ownerId);
    const ownerKey = objectId(assembly.ownerCapId, "storage owner cap");
    const keys = assembly.fields.inventory_keys;
    if (!Array.isArray(keys)) throw new Error(`Storage unit ${snapshot.itemId} has no inventory keys`);
    const seenKeys = new Set<string>();
    let ownerCapacity: bigint | null = null;

    for (const rawKey of keys) {
      const key = objectId(rawKey, "inventory key");
      if (seenKeys.has(key)) throw new Error(`Duplicate storage inventory key ${key}`);
      seenKeys.add(key);
      const content = await readAssemblyDynamicField(client, assembly.id, assemblyDynamicFieldName("0x2::object::ID", key));
      const inventory = fields(content!.json.value);
      const current = inventoryItems(inventory);
      const maxCapacity = uint(inventory.max_capacity, 64, "inventory capacity");
      let character = owner;
      let ownerId = snapshot.ownerId;
      let capKind: InventoryPartition["capKind"] = "storage_unit";
      let capObjectId = assembly.id;
      if (key === ownerKey) {
        ownerCapacity = maxCapacity;
      } else {
        // Empty open inventory has no OwnerCap. It carries no game-owned items to mirror.
        const cap = await readAssemblyMoveObject(client, key, true);
        if (!cap) {
          if (current.size > 0) throw new Error(`Storage ${snapshot.itemId} contains open inventory without a local ownership mapping`);
          continue;
        }
        const expectedType = `${world.packageId}::access::OwnerCap<${world.packageId}::character::Character>`;
        if (normalizeStructTag(cap.type) !== normalizeStructTag(expectedType)) throw new Error(`Unsupported inventory capability type for ${key}`);
        const characterId = objectId(cap!.json.authorized_object_id, "inventory character");
        const characterContent = await readAssemblyMoveObject(client, characterId);
        const characterKey = fields(characterContent!.json.key);
        ownerId = Number(uint(characterKey.item_id ?? characterKey.id, 64, "inventory character ID"));
        if (!Number.isSafeInteger(ownerId) || ownerId <= 0) throw new Error("Inventory character ID is outside EveJS range");
        character = await getCharacter(ownerId);
        if (objectId(character.id, "character ID") !== characterId || objectId(character.ownerCapId, "character owner cap") !== key) {
          throw new Error(`Inventory capability does not match game character ${ownerId}`);
        }
        if (ownerId === snapshot.ownerId) {
          if (current.size > 0) throw new Error(`Storage owner ${ownerId} has a separate ephemeral partition not represented by local state`);
          continue;
        }
        capKind = "character";
        capObjectId = characterId;
      }
      partitions.set(key, { key, ownerId, character, capKind, capObjectId, maxCapacity, current, desired: desired.get(ownerId) || new Map() });
    }
    if (ownerCapacity === null) throw new Error(`Storage unit ${snapshot.itemId} is missing its owner inventory`);
    for (const [ownerId, items] of desired) {
      if ([...partitions.values()].some((partition) => partition.ownerId === ownerId)) continue;
      const character = await getCharacter(ownerId);
      const key = objectId(character.ownerCapId, "character owner cap");
      if (seenKeys.has(key)) throw new Error(`Unmapped inventory partition for character ${ownerId}`);
      partitions.set(key, { key, ownerId, character, capKind: "character", capObjectId: character.id, maxCapacity: ownerCapacity, current: new Map(), desired: items });
    }
    return { assembly, partitions: [...partitions.values()] };
  }

  async function hasInventoryChanges(snapshot: AssemblySnapshot): Promise<boolean> {
    const state = await readInventory(snapshot);
    return state.partitions.some((partition) => partitionChanges(partition).length > 0);
  }

  /** Verified on-chain quantities, optionally limited to the requesting character. */
  async function getInventoryStatus(snapshot: AssemblySnapshot, characterId?: number): Promise<SuiStorageInventoryStatus> {
    if (characterId !== undefined && (!Number.isSafeInteger(characterId) || characterId <= 0)) {
      throw new Error("Storage inventory status requires a valid game character ID");
    }
    const state = await readInventory(snapshot);
    let selected = state.partitions.filter(partition => characterId === undefined || partition.ownerId === characterId);
    // A visitor gets an empty inventory on first deposit. Its capacity is the
    // owner's capacity in the deployed contract, even before that field exists.
    if (characterId !== undefined && selected.length === 0) {
      const character = await getCharacter(characterId);
      const owner = state.partitions.find(partition => partition.ownerId === snapshot.ownerId)!;
      selected = [{
        key: objectId(character.ownerCapId, "character owner cap"), ownerId: characterId, character,
        capKind: "character", capObjectId: character.id, maxCapacity: owner.maxCapacity,
        current: new Map(), desired: new Map(),
      }];
    }
    const partitions = selected.map(partition => ({
      characterId: partition.ownerId, characterObjectId: partition.character.id,
      inventoryKey: partition.key, isOwner: partition.capKind === "storage_unit",
      maxCapacity: partition.maxCapacity.toString(),
      usedCapacity: [...partition.current.values()].reduce((total, item) => total + BigInt(item.unitVolume) * BigInt(item.quantity), 0n).toString(),
      items: [...partition.current.values()].sort((a, b) => BigInt(a.typeId) < BigInt(b.typeId) ? -1 : BigInt(a.typeId) > BigInt(b.typeId) ? 1 : 0),
      synchronized: partitionChanges(partition).length === 0,
    }));
    options.assertInventorySnapshotCurrent?.(snapshot);
    return { assemblyId: state.assembly.id, online: state.assembly.online,
      synchronized: partitions.every(partition => partition.synchronized), partitions };
  }

  async function syncInventory(snapshot: AssemblySnapshot): Promise<void> {
    const state = await readInventory(snapshot);
    options.assertInventorySnapshotCurrent?.(snapshot);
    // Validate all partitions before the first mutation, including capacity and supported ownership.
    const plans = state.partitions.map((partition) => ({ partition, changes: partitionChanges(partition) }));
    if (!plans.some((plan) => plan.changes.length)) return;
    if (!state.assembly.online) throw new Error(`Storage ${snapshot.itemId} must be online to mirror inventory changes`);
    for (const { partition, changes } of plans) {
      // Bound PTB size. Completed chunks are observed on the next read if a later transaction fails.
      for (let offset = 0; offset < changes.length; offset += 32) {
        const chunk = changes.slice(offset, offset + 32);
        const tx = new Transaction();
        const proof = chunk.some((change) => !change.mint) ? await createAssemblyLocationProof({
          signer: serverSigner, playerAddress: partition.character.address,
          sourceId: partition.character.id, sourceHash: state.assembly.locationHash,
          targetId: state.assembly.id, targetHash: state.assembly.locationHash,
          distance: "0", deadlineMs: now() + 300_000,
        }) : null;
        await chain.withCaps(tx, partition.ownerId, [{ id: partition.capObjectId, kind: partition.capKind, ownerCapId: partition.key }], ([cap]) => {
          for (const change of chunk) {
            const generic = partition.capKind === "character" ? target("character", "Character") : target("storage_unit", "StorageUnit");
            const args = change.mint ? [
              tx.object(state.assembly.id), tx.object(world.adminAclId), tx.object(partition.character.id), cap,
              tx.pure.u64(change.item.itemId), tx.pure.u64(change.item.typeId), tx.pure.u64(change.item.unitVolume), tx.pure.u32(change.quantity),
            ] : [
              tx.object(state.assembly.id), tx.object(world.serverAddressRegistryId), tx.object(partition.character.id), cap,
              tx.pure.u64(change.item.typeId), tx.pure.u32(change.quantity), tx.pure.vector("u8", Array.from(proof!)), tx.object("0x6"),
            ];
            tx.moveCall({ target: target("storage_unit", change.mint ? "game_item_to_chain_inventory" : "chain_item_to_game_inventory"), typeArguments: [generic], arguments: args });
          }
        });
        const assertSnapshotCurrent = options.assertInventorySnapshotCurrent
          ? () => options.assertInventorySnapshotCurrent!(snapshot) : undefined;
        assertSnapshotCurrent?.();
        await execute(`inventory:${snapshot.itemId}:${partition.ownerId}:${offset}`, tx, partition.ownerId, assertSnapshotCurrent);
      }
    }
  }

  async function readGateRange(typeId: number): Promise<bigint | null> {
    const config = await readAssemblyMoveObject(client, world.gateConfigId);
    const tableId = objectId(fields(config!.json.max_distance_by_type).id, "gate distance table");
    const current = await readAssemblyDynamicField(client, tableId, assemblyDynamicFieldName("u64", String(typeId)), true);
    return current ? uint(current!.json.value, 64, "gate type distance") : null;
  }

  function assertGateCurrent(snapshots: AssemblySnapshot[]): void {
    for (const snapshot of snapshots) options.assertGateSnapshotCurrent?.(snapshot);
  }

  /** A requested new link uses the client's authored type range on the linked world. */
  async function ensureGateRange(snapshot: AssemblySnapshot, assertCurrent: () => void): Promise<void> {
    const configured = await readGateRange(snapshot.typeId);
    const maximum = uint(snapshot.gateMaxDistanceMeters, 64, "gate maximum distance");
    if (maximum === 0n || snapshot.gateDistanceMeters !== null &&
        uint(snapshot.gateDistanceMeters, 64, "gate distance") > maximum) {
      throw new Error(`Gate ${snapshot.itemId} exceeds its authored link range`);
    }
    assertCurrent();
    if (configured === maximum) return;
    const tx = new Transaction();
    tx.moveCall({ target: target("gate", "set_max_distance"), arguments: [tx.object(world.gateConfigId), tx.object(world.adminAclId), tx.pure.u64(snapshot.typeId), tx.pure.u64(maximum)] });
    await execute(`gate-range:${snapshot.typeId}`, tx, undefined, assertCurrent);
  }

  function catapultObjectId(gateId: string): string {
    return deriveObjectID(
      world.catapultRegistryId,
      `${world.catapultTypeOrigin}::catapult::CatapultKey`,
      CatapultKey.serialize({ gate_id: gateId }).toBytes(),
    );
  }

  async function readCatapult(snapshot: AssemblySnapshot, gateId: string): Promise<{ id: string; fields: Record<string, any> } | null> {
    const id = catapultObjectId(gateId);
    const content = await readAssemblyMoveObject(client, id, true);
    if (!content) return null;
    if (normalizeStructTag(content.type) !== normalizeStructTag(`${world.catapultTypeOrigin}::catapult::Catapult`)) {
      throw new Error(`Catapult ${snapshot.itemId} has incompatible type ${content.type}`);
    }
    const value = fields(content!.json);
    if (objectId(value.gate_id, "catapult gate ID") !== objectId(gateId, "gate ID") ||
        uint(value.type_id, 64, "catapult type") !== BigInt(snapshot.typeId) ||
        uint(value.source_solar_system_id, 64, "catapult source system") !== BigInt(snapshot.solarSystemId)) {
      throw new Error(`Catapult ${snapshot.itemId} route identity differs from local state`);
    }
    return { id, fields: value };
  }

  async function hasCurrentGateRoute(source: AssemblySnapshot, destination: AssemblySnapshot, sourceId: string, destinationId: string) {
    const sourceRevision = source.chainRelocationRevision ?? 0;
    const destinationRevision = destination.chainRelocationRevision ?? 0;
    if (sourceRevision === 0 && destinationRevision === 0) return true;
    if (!world.relocation || !travelGatePackage) return false;
    const key = { type: `${world.relocation.gateRouteTypeOrigin ?? world.relocation.typeOrigin}::gate::GateRouteKey`, bcs: Uint8Array.of(0) };
    const [sourceMarker, destinationMarker] = await Promise.all([
      readAssemblyDynamicField(client, sourceId, key, true),
      readAssemblyDynamicField(client, destinationId, key, true),
    ]);
    function matches(marker: typeof sourceMarker, partnerId: string, revision: number, partnerRevision: number) {
      if (!marker) return false;
      const value = fields(marker.json.value);
      return objectId(value.partner_id, "gate route partner") === objectId(partnerId, "gate route partner") &&
        uint(value.revision, 64, "gate route revision") === BigInt(revision) &&
        uint(value.partner_revision, 64, "partner route revision") === BigInt(partnerRevision);
    }
    return matches(sourceMarker, destinationId, sourceRevision, destinationRevision) &&
      matches(destinationMarker, sourceId, destinationRevision, sourceRevision);
  }

  async function hasCurrentCatapultRoute(snapshot: AssemblySnapshot, catapult: NonNullable<Awaited<ReturnType<typeof readCatapult>>>) {
    const gateRevision = snapshot.chainRelocationRevision ?? 0;
    if (!gateRevision) return true;
    if (!world.relocation || !travelGatePackage) return false;
    const marker = await readAssemblyDynamicField(client, catapult.id, {
      type: `${world.relocation.catapultTravelTypeOrigin ?? world.catapultPackageId}::catapult::CatapultGateRevisionKey`,
      bcs: Uint8Array.of(0),
    }, true);
    if (!marker) return false;
    const value = fields(marker.json.value);
    return uint(value.gate_revision, 64, "catapult gate revision") === BigInt(gateRevision) &&
      uint(value.route_revision, 64, "catapult route revision") === uint(catapult.fields.revision, 64, "catapult revision");
  }

  async function syncCatapult(snapshot: AssemblySnapshot): Promise<void> {
    if (!snapshot.isCatapult) throw new Error(`Gate ${snapshot.itemId} is not a Smart Catapult`);
    if (snapshot.destinationGateId) throw new Error(`Catapult ${snapshot.itemId} cannot have a paired destination gate`);
    const destination = snapshot.destinationSolarSystemId ?? 0;
    const distance = snapshot.gateDistanceMeters ?? "0";
    if (destination > 0 && uint(distance, 64, "catapult distance") >
        uint(snapshot.gateMaxDistanceMeters, 64, "catapult maximum distance")) {
      throw new Error(`Catapult ${snapshot.itemId} exceeds its local route range`);
    }
    const gate = await chain.readAssembly(snapshot);
    if (!gate) throw new Error(`Catapult ${snapshot.itemId} has not been anchored on Sui`);
    const linked = optionalId(gate.fields.linked_gate_id);
    if (linked) {
      const other = await readAssemblyMoveObject(client, linked);
      if (normalizeStructTag(other!.type) !== normalizeStructTag(target("gate", "Gate")) || optionalId(other!.json.linked_gate_id) !== gate.id) {
        throw new Error(`Catapult ${snapshot.itemId} has an inconsistent on-chain gate link`);
      }
      const unlink = new Transaction();
      unlink.moveCall({ target: gateLinkTarget("unlink_gates_by_admin"), arguments: [
        unlink.object(gate.id), unlink.object(linked), unlink.object(world.adminAclId),
      ] });
      const assertCurrent = () => assertGateCurrent([snapshot]);
      assertCurrent();
      await execute(`catapult-unlink:${snapshot.itemId}`, unlink, undefined, assertCurrent, snapshot.ownerId);
    }
    const assertCurrent = () => assertGateCurrent([snapshot]);
    await ensureGateRange(snapshot, assertCurrent);
    const current = await readCatapult(snapshot, gate.id);
    const currentDestination = current
      ? optionalU64(current.fields.destination_solar_system_id, "catapult destination system")
      : null;
    if (current && (currentDestination ?? 0n) === BigInt(destination) &&
        uint(current.fields.distance, 64, "catapult distance") === BigInt(distance) &&
        (!destination || await hasCurrentCatapultRoute(snapshot, current))) return;
    const tx = new Transaction();
    const gateRevision = snapshot.chainRelocationRevision ?? 0;
    const guarded = Boolean(travelGatePackage);
    if (gateRevision && !guarded) throw new Error("Catapult relocation is not configured");
    const revisionArgument = guarded ? [tx.pure.u64(gateRevision)] : [];
    if (!current) {
      tx.moveCall({ target: catapultTarget(guarded ? "create_at_gate_revision" : "create"), arguments: [
        tx.object(world.catapultRegistryId), tx.object(gate.id), tx.object(world.gateConfigId),
        tx.object(world.adminAclId), ...revisionArgument, tx.pure.u64(snapshot.solarSystemId),
        tx.pure.u64(destination), tx.pure.u64(distance), tx.object("0x6"),
      ] });
    } else {
      tx.moveCall({ target: catapultTarget(guarded ? "sync_destination_at_gate_revision" : "sync_destination"), arguments: [
        tx.object(current.id), tx.object(gate.id), tx.object(world.gateConfigId),
        tx.object(world.adminAclId), tx.pure.u64(current.fields.revision),
        ...revisionArgument, tx.pure.u64(snapshot.solarSystemId), tx.pure.u64(destination),
        tx.pure.u64(distance), tx.object("0x6"),
      ] });
    }
    assertCurrent();
    await execute(`catapult-route:${snapshot.itemId}:${destination}`, tx, undefined, assertCurrent, snapshot.ownerId);
  }

  async function getGateStatus(snapshot: AssemblySnapshot, destinationSnapshot?: AssemblySnapshot): Promise<SuiGateChainStatus> {
    if (snapshot.kind !== "gate") throw new Error(`Assembly ${snapshot.itemId} is not a gate`);
    const gate = await chain.readAssembly(snapshot);
    const maximum = await readGateRange(snapshot.typeId);
    if (snapshot.isCatapult) {
      const catapult = gate ? await readCatapult(snapshot, gate.id) : null;
      const destination = catapult
        ? optionalU64(catapult.fields.destination_solar_system_id, "catapult destination system")
        : null;
      const expected = BigInt(snapshot.destinationSolarSystemId ?? 0);
      const distance = catapult ? uint(catapult.fields.distance, 64, "catapult distance") : null;
      const synchronized = !snapshot.travelRouteSuspended && !!gate && !!catapult && (destination ?? 0n) === expected &&
        distance === BigInt(snapshot.gateDistanceMeters ?? 0) && optionalId(gate.fields.linked_gate_id) === null &&
        (expected === 0n || await hasCurrentCatapultRoute(snapshot, catapult));
      assertGateCurrent([snapshot]);
      return {
        gateObjectID: objectId(gate?.id ?? chain.deriveId(snapshot.itemId), "gate ID"),
        linkedGateObjectID: null,
        destinationSolarSystemId: destination?.toString() ?? null,
        ...(maximum === null ? {} : { maxDistanceMeters: maximum.toString() }),
        ...(snapshot.gateDistanceMeters === null ? {} : { distanceMeters: snapshot.gateDistanceMeters }),
        online: !!gate?.online,
        reciprocal: true,
        synchronized,
        routeAvailable: synchronized && !!gate?.online && expected > 0n && maximum !== null && distance !== null && distance <= maximum,
      };
    }
    const linkedGateObjectID = gate ? optionalId(gate.fields.linked_gate_id) : null;
    const expected = snapshot.destinationGateId ? objectId(chain.deriveId(snapshot.destinationGateId), "expected gate ID") : null;
    let reciprocal = linkedGateObjectID === null;
    let routeVerified = !expected;
    let destinationOnline = false;
    if (gate && linkedGateObjectID && !snapshot.travelRouteSuspended && !destinationSnapshot?.travelRouteSuspended) {
      const linked = destinationSnapshot && linkedGateObjectID === expected ? await chain.readAssembly(destinationSnapshot) : null;
      const content = linked ? { type: target("gate", "Gate"), json: linked.fields }
        : await readAssemblyMoveObject(client, linkedGateObjectID, true);
      reciprocal = !!content && normalizeStructTag(content.type) === normalizeStructTag(target("gate", "Gate")) &&
        uint(content!.json.type_id, 64, "linked gate type") === BigInt(snapshot.typeId) &&
        optionalId(content!.json.linked_gate_id) === objectId(gate.id, "gate ID");
      if (reciprocal && linked && destinationSnapshot) {
        destinationOnline = linked.online;
        routeVerified = await hasCurrentGateRoute(snapshot, destinationSnapshot, gate.id, linked.id);
      }
    }
    const localReciprocal = !expected || !!destinationSnapshot && destinationSnapshot.kind === "gate" &&
      destinationSnapshot.itemId === snapshot.destinationGateId && destinationSnapshot.destinationGateId === snapshot.itemId &&
      destinationSnapshot.ownerId === snapshot.ownerId && destinationSnapshot.typeId === snapshot.typeId;
    assertGateCurrent([snapshot, ...(destinationSnapshot ? [destinationSnapshot] : [])]);
    const synchronized = !!gate && linkedGateObjectID === expected && reciprocal && localReciprocal && routeVerified;
    return {
      gateObjectID: objectId(gate?.id ?? chain.deriveId(snapshot.itemId), "gate ID"), linkedGateObjectID,
      ...(maximum === null ? {} : { maxDistanceMeters: maximum.toString() }),
      ...(snapshot.gateDistanceMeters === null ? {} : { distanceMeters: snapshot.gateDistanceMeters }),
      online: !!gate?.online, reciprocal,
      synchronized,
      routeAvailable: synchronized && !!gate?.online && destinationOnline && !!expected && maximum !== null && snapshot.gateDistanceMeters !== null &&
        BigInt(snapshot.gateDistanceMeters) <= maximum,
    };
  }

  async function projectSuiTravelRoutes(snapshots: AssemblySnapshot[], assertCurrent: () => void | Promise<void>): Promise<number[]> {
    const gates = new Map(snapshots.filter(snapshot => snapshot.kind === "gate")
      .map(snapshot => [snapshot.itemId, snapshot]));
    const routes: Array<SuiTravelRouteIdentity & { observedAtMs: number }> = [];
    if (travelGatePackage) {
      for (const source of gates.values()) {
        const destination = source.destinationGateId ? gates.get(source.destinationGateId) : undefined;
        const sourceRevision = source.chainRelocationRevision ?? 0;
        const destinationRevision = destination?.chainRelocationRevision ?? 0;
        if ((!sourceRevision && !destinationRevision) || source.status !== 2 ||
            (destination && destination.status !== 2) || source.travelRouteSuspended ||
            destination?.travelRouteSuspended || !source.destinationSolarSystemId || (!source.isCatapult && !destination)) continue;
        try {
          const observedAtMs = Date.now();
          const status = await getGateStatus(source, destination);
          if (!status.routeAvailable) continue;
          routes.push({
            sourceItemID: Number(source.itemId), sourceRevision,
            destinationItemID: destination ? Number(destination.itemId) : 0, destinationRevision,
            destinationSystemID: source.destinationSolarSystemId, observedAtMs,
          });
        } catch {
          // Unavailable reads or changed snapshots provide no authorization.
        }
      }
    }
    await assertCurrent();
    return replaceConfirmedSuiTravelRoutes(routes);
  }

  async function syncGateLinks(snapshots: AssemblySnapshot[]): Promise<void> {
    const gates = snapshots.filter((snapshot) => snapshot.kind === "gate" && !snapshot.travelRouteSuspended);
    const byItemId = new Map(gates.map((snapshot) => [snapshot.itemId, snapshot]));
    if (byItemId.size !== gates.length) throw new Error("Duplicate gate identities in local snapshot");
    for (const catapult of gates.filter(snapshot => snapshot.isCatapult)) {
      await syncCatapult(catapult);
    }
    const pairedGates = gates.filter(snapshot => !snapshot.isCatapult);
    // Links are reciprocal game state. Reject transient half-written pairs before changing the chain.
    for (const gate of pairedGates) {
      if (!gate.destinationGateId) continue;
      const destination = byItemId.get(gate.destinationGateId);
      if (!destination || destination.isCatapult || destination.destinationGateId !== gate.itemId || destination.itemId === gate.itemId) throw new Error(`Gate ${gate.itemId} has a nonreciprocal local link`);
      if (destination.ownerId !== gate.ownerId || destination.typeId !== gate.typeId) throw new Error(`Gate ${gate.itemId} links incompatible owner or type`);
      if (uint(gate.gateDistanceMeters, 64, "gate distance") > uint(gate.gateMaxDistanceMeters, 64, "gate maximum distance")) throw new Error(`Gate ${gate.itemId} exceeds its local link range`);
      if (gate.gateDistanceMeters !== destination.gateDistanceMeters) throw new Error(`Gate ${gate.itemId} has inconsistent reciprocal distances`);
    }
    assertGateCurrent(pairedGates);
    // Remove stale links first so rewiring A-B into A-C never attempts to link an occupied gate.
    for (const snapshot of pairedGates) {
      const gate = await chain.readAssembly(snapshot);
      if (!gate) throw new Error(`Gate ${snapshot.itemId} has not been anchored on Sui`);
      const actual = optionalId(gate.fields.linked_gate_id);
      const desired = snapshot.destinationGateId ? chain.deriveId(snapshot.destinationGateId) : null;
      if (!actual || actual === desired) continue;
      const other = await readAssemblyMoveObject(client, actual);
      if (normalizeStructTag(other!.type) !== normalizeStructTag(target("gate", "Gate")) || optionalId(other!.json.linked_gate_id) !== gate.id) throw new Error(`Gate ${snapshot.itemId} has an inconsistent on-chain link`);
      const tx = new Transaction();
      tx.moveCall({ target: gateLinkTarget("unlink_gates_by_admin"), arguments: [tx.object(gate.id), tx.object(actual), tx.object(world.adminAclId)] });
      const assertCurrent = () => assertGateCurrent(pairedGates);
      assertCurrent();
      await execute(`gate-unlink:${snapshot.itemId}`, tx, undefined, assertCurrent, snapshot.ownerId);
    }
    const processed = new Set<string>();
    for (const snapshot of pairedGates) {
      if (!snapshot.destinationGateId || processed.has(snapshot.itemId)) continue;
      const destinationSnapshot = byItemId.get(snapshot.destinationGateId)!;
      const gate = await chain.readAssembly(snapshot);
      const destination = await chain.readAssembly(destinationSnapshot);
      if (!gate || !destination) throw new Error(`Missing Sui gate for local link ${snapshot.itemId}`);
      const gateLink = optionalId(gate.fields.linked_gate_id);
      const destinationLink = optionalId(destination.fields.linked_gate_id);
      const alreadyLinked = gateLink === destination.id && destinationLink === gate.id;
      if (alreadyLinked && await hasCurrentGateRoute(snapshot, destinationSnapshot, gate.id, destination.id)) {
        processed.add(snapshot.itemId); processed.add(destinationSnapshot.itemId); continue;
      }
      if (!alreadyLinked && (gateLink || destinationLink)) throw new Error(`Gate ${snapshot.itemId} remains linked to an unexpected destination`);
      const sourceRevision = snapshot.chainRelocationRevision ?? 0;
      const destinationRevision = destinationSnapshot.chainRelocationRevision ?? 0;
      const guarded = Boolean(travelGatePackage);
      if ((sourceRevision || destinationRevision) && !guarded) throw new Error("Gate relocation is not configured");
      const assertCurrent = () => assertGateCurrent([snapshot, destinationSnapshot]);
      await ensureGateRange(snapshot, assertCurrent);
      const sender = alreadyLinked ? serverSigner.toSuiAddress() : (await getCharacter(snapshot.ownerId)).address;
      // Both link creation and revalidation bind the exact ordered pair and hashes.
      const proof = await createAssemblyLocationProof({
        signer: serverSigner, playerAddress: sender,
        sourceId: gate.id, sourceHash: gate.locationHash,
        targetId: destination.id, targetHash: destination.locationHash,
        distance: String(snapshot.gateDistanceMeters), data: gateDistanceProofData(sourceRevision, destinationRevision),
        deadlineMs: now() + 300_000,
      });
      const tx = new Transaction();
      const routeObjects = [tx.object(gate.id), tx.object(destination.id), tx.object(world.gateConfigId),
        tx.object(world.serverAddressRegistryId), tx.object(world.adminAclId)];
      const proofArguments = [tx.pure.vector("u8", Array.from(proof)), tx.object("0x6")];
      if (alreadyLinked) {
        tx.moveCall({ target: gateLinkTarget("revalidate_link_after_relocation"),
          arguments: [...routeObjects, ...proofArguments] });
      } else {
        const revisions = guarded ? [tx.pure.u64(sourceRevision), tx.pure.u64(destinationRevision)] : [];
        await chain.withCaps(tx, snapshot.ownerId, [gate, destination], ([sourceCap, destinationCap]) => {
          tx.moveCall({ target: gateLinkTarget(guarded ? "link_gates_at_revisions" : "link_gates"),
            arguments: [...routeObjects, ...revisions, sourceCap, destinationCap, ...proofArguments] });
        });
      }
      assertCurrent();
      await execute(`gate-${alreadyLinked ? "revalidate" : "link"}:${snapshot.itemId}:${destinationSnapshot.itemId}`,
        tx, alreadyLinked ? undefined : snapshot.ownerId, assertCurrent);
      processed.add(snapshot.itemId); processed.add(destinationSnapshot.itemId);
    }
  }

  return { hasInventoryChanges, getInventoryStatus, syncInventory, getGateStatus, projectSuiTravelRoutes, syncGateLinks };
}

function optionalU64(value: any, label: string): bigint | null {
  if (value === null || value === undefined) return null;
  const raw = fields(value);
  const values = Array.isArray(raw) ? raw : raw?.vec;
  if (Array.isArray(values)) {
    if (values.length === 0) return null;
    if (values.length === 1) return uint(fields(values[0]), 64, label);
  }
  if (["string", "number", "bigint"].includes(typeof raw)) return uint(raw, 64, label);
  throw new Error(`Invalid ${label} option in Sui catapult state`);
}
