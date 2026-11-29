import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { bcs } from "@mysten/sui/bcs";
import type { SuiGrpcClient } from "@mysten/sui/grpc";
import { Transaction, type TransactionArgument, type TransactionObjectArgument } from "@mysten/sui/transactions";
import { deriveObjectID, normalizeSuiAddress, normalizeStructTag } from "@mysten/sui/utils";
import { assertUnclaimedAssemblyObject, readAssemblyMoveObject, readAssemblyDynamicField } from "./suiAssemblyGrpc";
import { suiAssemblyFields, suiAssemblyOption } from "./suiAssemblyChain";

type World = { chainId: string; packageId: string; objectRegistryId: string;
  sourceWorkspace?: string; modularManifestSha256?: string };
type Package = { address: string; origin: string };
export type SuiStorageSingletonDeployment = {
  fingerprint: string;
  core: Package;
  creation: Package;
  power: Package;
  inventory: Package;
  variant: Package;
  objectRegistry: string;
  variantRegistry: string;
  adminAcl: string;
  legacyPackageId: string;
  legacyObjectRegistry: string;
};

export type StorageSingleton = {
  ownerId: number;
  itemId: string;
  typeId: number;
  variantId: string;
  /** Volume of one whole item, already scaled to nano-m³. */
  unitVolume: string;
  properties: Record<string, number>;
};

export type StorageSingletonAssembly = {
  itemId: string;
  typeId: number;
  ownerId: number;
  status: number;
  storageCapacity?: string;
  personalCapacity?: string;
  singletonCapacity?: string;
  singletons?: StorageSingleton[];
};

type Client = Pick<SuiGrpcClient, "getObject" | "getDynamicField" | "listDynamicFields" | "simulateTransaction">;
type Options = {
  client: Client;
  deployment: SuiStorageSingletonDeployment;
  adminAddress: string;
  execute(label: string, transaction: Transaction, ownerId?: number,
    assertSnapshotCurrent?: () => void): Promise<unknown>;
  assertSnapshotCurrent?: (assembly: StorageSingletonAssembly) => void;
};

const LIMIT_U64 = (1n << 64n) - 1n;
const TENANT = "dev";
const EntityKey = bcs.struct("EntityKey", { id: bcs.u64(), tenant: bcs.string() });
const VariantKey = bcs.struct("VariantKey", { tenant: bcs.string(), type_id: bcs.u64(), variant_id: bcs.u64() });
const GENERATOR_ID = 1n;
const FUEL_BAY_ID = 2n;
const FUEL_TYPE_ID = 77818n; // Unstable Fuel for the companion's service grid.
const FUEL_VARIANT_ID = 0x3d11251f523d3f0dn;
const FUEL_BAY_CAPACITY = 10_000_000n;
const COMPANION_FUEL_MASS = 500n * 1_000_000_000n;
const POWER_ACTION = "ssu-companion-power";
const FUEL_ACTION = "ssu-companion-fuel";
const LAYOUT_ACTION = "ssu-companion-layout";

function address(value: unknown, label: string): string {
  if (typeof value !== "string" || !/^0x[0-9a-f]{1,64}$/i.test(value) || BigInt(value) === 0n) {
    throw new Error(`Invalid modular storage ${label}`);
  }
  return normalizeSuiAddress(value);
}

function uint(value: unknown, label: string, allowZero = false): bigint {
  if (!/^\d+$/.test(String(value)) || typeof value === "number" && !Number.isSafeInteger(value)) {
    throw new Error(`Invalid modular storage ${label}`);
  }
  const result = BigInt(String(value));
  if (result > LIMIT_U64 || (!allowZero && result === 0n)) throw new Error(`Invalid modular storage ${label}`);
  return result;
}

export function readSuiStorageSingletonDeployment(synced: World): SuiStorageSingletonDeployment | null {
  if (!synced.modularManifestSha256) return null;
  if (!synced.sourceWorkspace || !/^[0-9a-f]{64}$/.test(synced.modularManifestSha256)) {
    throw new Error("Missing synchronized modular storage deployment metadata");
  }
  const bytes = fs.readFileSync(path.join(synced.sourceWorkspace, "world-contracts", "deployments", "localnet", "world.json"));
  const fingerprint = createHash("sha256").update(bytes).digest("hex");
  const manifest = JSON.parse(bytes.toString("utf8"));
  if (fingerprint !== synced.modularManifestSha256 || manifest?.chainId !== synced.chainId) {
    throw new Error("Modular storage deployment changed; run FrontierWorld.ps1 sync");
  }
  const pkg = (key: string) => ({
    address: address(manifest.packages?.[key]?.publishedAt, `${key} package`),
    origin: address(manifest.packages?.[key]?.originalId, `${key} type origin`),
  });
  const core = pkg("core"), variant = pkg("variant");
  const shared = (key: string, type: string) => {
    const object = manifest.sharedObjects?.[key];
    if (typeof object?.type !== "string" || normalizeStructTag(object.type) !== normalizeStructTag(type)) {
      throw new Error(`Invalid modular storage ${key} type`);
    }
    return address(object.id, key);
  };
  return { fingerprint, core, variant, creation: pkg("creation"), power: pkg("power"), inventory: pkg("inventory"),
    objectRegistry: shared("objectRegistry", `${core.origin}::object_registry::ObjectRegistry`),
    adminAcl: shared("adminAcl", `${core.origin}::admin_service::AdminACL`),
    variantRegistry: shared("variantRegistry", `${variant.origin}::variant::VariantRegistry`),
    legacyPackageId: address(synced.packageId, "legacy package"),
    legacyObjectRegistry: address(synced.objectRegistryId, "legacy object registry"),
  };
}

export function deriveStorageSingletonEntityID(deployment: SuiStorageSingletonDeployment, itemId: string) {
  return deriveObjectID(deployment.objectRegistry, `${deployment.core.origin}::entity_key::EntityKey`,
    EntityKey.serialize({ id: uint(itemId, "assembly ID"), tenant: TENANT }).toBytes());
}

type Key = { tenant: string; type_id: bigint; variant_id: bigint };
type Property = { id: number; magnitude: bigint; negative: boolean };
type Variant = { key: Key; mass: boolean; volume: bigint; properties: Property[] };

function property(id: number, value: number): Property {
  if (!Number.isSafeInteger(id) || id <= 0 || id > 0xffffffff || !Number.isFinite(value) || Math.abs(value) >= 1e21) {
    throw new Error("Invalid modular storage variant property");
  }
  const [whole, fraction] = Math.abs(value).toFixed(9).split(".");
  const magnitude = BigInt(whole) * 1_000_000_000n + BigInt(fraction);
  return { id, magnitude, negative: magnitude > 0n && value < 0 };
}

function variantFor(row: StorageSingleton): Variant {
  return {
    key: { tenant: TENANT, type_id: uint(row.typeId, "type ID"), variant_id: uint(row.variantId, "variant ID", true) },
    mass: false,
    volume: uint(row.unitVolume, "nano-m³ volume"),
    properties: Object.entries(row.properties).map(([id, value]) => property(Number(id), value)).sort((a, b) => a.id - b.id),
  };
}

function fuelVariant(): Variant {
  return { key: { tenant: TENANT, type_id: FUEL_TYPE_ID, variant_id: FUEL_VARIANT_ID }, mass: true,
    volume: 1n, properties: [property(208, 90), property(209, 0), property(210, 14), property(211, 5)] };
}

function deriveVariantID(deployment: SuiStorageSingletonDeployment, key: Key) {
  return deriveObjectID(deployment.variantRegistry, `${deployment.variant.origin}::variant::VariantKey`,
    VariantKey.serialize(key).toBytes());
}

function makeCommands(d: SuiStorageSingletonDeployment, tx: Transaction) {
  function call(pkg: Package, module: string, fn: string, args: TransactionArgument[] = []) {
    return tx.moveCall({ target: `${pkg.address}::${module}::${fn}`, arguments: args });
  }
  const core = (module: string, fn: string, args?: TransactionArgument[]) => call(d.core, module, fn, args);
  const admin = (request: TransactionArgument) => core("admin_service", "verify_admin", [request, tx.object(d.adminAcl)]);
  const complete = (entity: TransactionArgument, request: TransactionArgument) => core("entity", "complete_request", [entity, request]);
  function completeAdmin(entity: TransactionArgument, request: TransactionArgument) {
    admin(request);
    complete(entity, request);
  }
  const interact = (entity: TransactionArgument, action: string) => core("entity", "interact", [entity, tx.pure.string(action)]);
  function enable(entity: TransactionArgument, name: string, requirements: TransactionObjectArgument[]) {
    const requirement = tx.makeMoveVec({ type: `${d.core.origin}::requirement::Requirement`, elements: requirements });
    const action = core("action", "new", [requirement]);
    completeAdmin(entity, core("entity", "enable_admin_action", [entity, tx.pure.string(name), action]));
  }
  return { call, core, admin, complete, completeAdmin, interact, enable };
}

function registerVariant(d: SuiStorageSingletonDeployment, variant: Variant) {
  const tx = new Transaction();
  const { call, admin } = makeCommands(d, tx);
  const { key, properties } = variant;
  const kind = call(d.variant, "variant", variant.mass ? "mass" : "units");
  const [record, request] = call(d.variant, "variant", "register", [tx.object(d.variantRegistry),
    tx.pure.string(key.tenant), tx.pure.u64(key.type_id), tx.pure.u64(key.variant_id), kind, tx.pure.u64(variant.volume),
    tx.pure.vector("u32", properties.map(v => v.id)), tx.pure.vector("u128", properties.map(v => v.magnitude)),
    tx.pure.vector("bool", properties.map(v => v.negative))]);
  admin(request);
  call(d.variant, "variant", "complete_registration", [record, request]);
  return tx;
}

function capacity(assembly: StorageSingletonAssembly, ownerId: number) {
  const micro = ownerId === assembly.ownerId ? assembly.storageCapacity : assembly.personalCapacity;
  if (micro !== undefined) return uint(micro, "storage capacity") * 1_000n;
  if (ownerId !== assembly.ownerId) throw new Error("Singleton storage is missing visitor capacity");
  return uint(assembly.singletonCapacity, "singleton storage capacity");
}

const bridgeAction = (ownerId: number, mint: boolean) => `ssu-singleton-${mint ? "in" : "out"}-${ownerId}`;

function installPartition(d: SuiStorageSingletonDeployment, tx: Transaction, entity: TransactionArgument,
  assembly: StorageSingletonAssembly, ownerId: number) {
  const { call, core, completeAdmin, enable } = makeCommands(d, tx);
  const component = tx.pure.u64(uint(ownerId, "inventory owner"));
  completeAdmin(entity, call(d.inventory, "inventory", "install", [entity,
    component, tx.pure.u64(assembly.typeId), tx.pure.option("string", String(ownerId)),
    tx.pure.u64(capacity(assembly, ownerId)), tx.pure.u64(1), call(d.power, "power_grid", "firm"),
    tx.pure.u64(0), tx.pure.u64(0), tx.object.clock()]));
  for (const mint of [true, false]) {
    enable(entity, bridgeAction(ownerId, mint), [core("admin_service", "admin_requirement"),
      call(d.inventory, "inventory", mint ? "bridge_in_requirement" : "bridge_out_requirement",
        [component, ...Array.from({ length: 5 }, () => tx.pure.option("u64", null))])]);
  }
}

function prepareCompanion(d: SuiStorageSingletonDeployment, assembly: StorageSingletonAssembly) {
  const tx = new Transaction();
  const { call, core, completeAdmin, interact, enable } = makeCommands(d, tx);
  const [entity, create] = core("entity", "new", [tx.object(d.objectRegistry), tx.pure.u64(assembly.itemId), tx.pure.string(TENANT)]);
  completeAdmin(entity, create);
  completeAdmin(entity, call(d.power, "power_grid", "install", [entity, tx.object.clock()]));
  completeAdmin(entity, call(d.power, "grid_generator", "install", [entity, tx.pure.u64(GENERATOR_ID),
    tx.pure.option("string", null), tx.pure.u64(FUEL_TYPE_ID), tx.pure.vector("u64", []),
    tx.pure.u64(64), tx.pure.u64(100n * 10_000n), tx.pure.u64(1), tx.object.clock()]));
  completeAdmin(entity, call(d.power, "grid_fuel", "install", [entity, tx.pure.u64(FUEL_BAY_ID),
    tx.pure.option("string", null), tx.pure.u64(FUEL_BAY_CAPACITY), tx.pure.u64(0), tx.object.clock()]));
  // The legacy SSU's actual on-chain anchor identifies the control seat in this
  // admin-operated companion. The normal modular grid checks still apply.
  const anchorId = deriveObjectID(d.legacyObjectRegistry, `${d.legacyPackageId}::in_game_id::TenantItemId`,
    EntityKey.serialize({ id: assembly.itemId, tenant: TENANT }).toBytes());
  const gridId = call(d.power, "power_grid", "component_id");
  const moduleIds = tx.makeMoveVec({ type: "u64", elements: [gridId] });
  const sections = tx.makeMoveVec({ type: "vector<u64>", elements: [moduleIds] });
  completeAdmin(entity, call(d.creation, "layout", "install", [entity, tx.pure.vector("u64", [1]), sections]));
  enable(entity, LAYOUT_ACTION, [call(d.creation, "layout", "edit_requirement")]);
  const layout = interact(entity, LAYOUT_ACTION);
  call(d.creation, "layout", "set_shell", [entity, layout, tx.pure.id(anchorId), gridId]);
  completeAdmin(entity, layout);
  enable(entity, POWER_ACTION, [call(d.power, "power_grid", "operate_grid_requirement")]);
  enable(entity, FUEL_ACTION, [call(d.power, "power_grid", "admin_deposit_fuel_requirement")]);
  installPartition(d, tx, entity, assembly, assembly.ownerId);
  core("entity", "share", [entity]);
  return tx;
}

function powerPartition(d: SuiStorageSingletonDeployment, entityId: string, ownerId: number, capId: string,
  fuel?: { id: string; amount: bigint }) {
  const tx = new Transaction();
  const { call, core, complete, completeAdmin, interact } = makeCommands(d, tx);
  const entity = tx.object(entityId), cap = tx.object(capId);
  if (fuel && fuel.amount > 0n) {
    const request = interact(entity, FUEL_ACTION);
    call(d.power, "grid_fuel", "admin_deposit_fuel", [entity, request, tx.pure.u64(FUEL_BAY_ID),
      tx.object(fuel.id), tx.pure.u64(fuel.amount), tx.object.clock()]);
    completeAdmin(entity, request);
  }
  function operate(module: string, fn: string, args: TransactionArgument[]) {
    const request = interact(entity, POWER_ACTION);
    call(d.power, module, fn, [entity, request, ...args, tx.object.clock()]);
    core("entity", "verify_owner", [entity, request, cap]);
    complete(entity, request);
  }
  if (fuel) {
    operate("grid_fuel", "set_fuel_bay", [tx.pure.u64(FUEL_BAY_ID), tx.pure.bool(true)]);
    operate("power_grid", "set_power_grid", [tx.pure.bool(true)]);
    operate("grid_generator", "set_generator", [tx.pure.u64(GENERATOR_ID), tx.pure.bool(true)]);
  }
  operate("grid_load", "set_desired_state", [tx.pure.u64(ownerId), tx.pure.bool(true)]);
  return tx;
}

type Stored = { itemId: string; key: Key; unitVolume: bigint };
type Planned = { ownerId: number; remove?: Stored; add?: { itemId: string; variant: Variant; variantObjectId: string } };

function bridgeSingletons(d: SuiStorageSingletonDeployment, entityId: string, changes: Planned[]) {
  const tx = new Transaction();
  const { call, core, admin, complete, interact } = makeCommands(d, tx);
  const entity = tx.object(entityId);
  function move(ownerId: number, itemId: string, variant: TransactionArgument, mint: boolean) {
    const request = interact(entity, bridgeAction(ownerId, mint));
    admin(request);
    call(d.inventory, "inventory", mint ? "game_item_to_chain_inventory" : "chain_item_to_game_inventory",
      [entity, request, variant, tx.pure.option("u64", uint(itemId, "item ID")), tx.pure.option("u64", null)]);
    core("admin_service", "verify_sponsor", [request, tx.object(d.adminAcl)]);
    call(d.power, "grid_load", "assert_online", [entity, request, tx.object.clock()]);
    complete(entity, request);
  }
  for (const { ownerId, remove, add } of changes) {
    if (remove) {
      const { tenant, type_id, variant_id } = remove.key;
      const key = call(d.variant, "variant", "new_key", [tx.pure.string(tenant), tx.pure.u64(type_id), tx.pure.u64(variant_id)]);
      move(ownerId, remove.itemId, key, false);
    }
    if (add) move(ownerId, add.itemId, tx.object(add.variantObjectId), true);
  }
  return tx;
}

function moveObjectID(value: any, label: string) {
  const fields = suiAssemblyFields(value);
  return address(typeof fields === "string" ? fields : fields?.id ?? fields?.bytes, label);
}

function readKey(raw: any): Key {
  const key = suiAssemblyFields(raw);
  if (key?.tenant !== TENANT) throw new Error("Modular storage inventory tenant changed");
  return { tenant: TENANT, type_id: uint(key.type_id, "chain variant type ID"),
    variant_id: uint(key.variant_id, "chain variant ID", true) };
}

function sameKey(a: Key, b: Key) {
  return a.tenant === b.tenant && a.type_id === b.type_id && a.variant_id === b.variant_id;
}

type Partition = { ownerId: number; capacity: bigint; used: bigint; singletons: Map<string, Stored> };
type Companion = { id: string; capId: string | null; partitions: Map<number, Partition> };

export function createSuiStorageSingletons({ client, deployment: d, adminAddress,
  execute, assertSnapshotCurrent }: Options) {
  adminAddress = address(adminAddress, "admin address");
  const ready = new Map<string, Set<number>>();
  const confirmedVariants = new Set<string>();
  let sponsorVerified = false;

  async function simulate(tx: Transaction) {
    tx.setSender(adminAddress);
    const result = await client.simulateTransaction({ transaction: tx, checksEnabled: false, include: { commandResults: true } });
    if (result.$kind !== "Transaction" || !result.Transaction.status.success) {
      throw new Error("Modular storage state could not be verified", {
        cause: result.FailedTransaction?.status.error?.message,
      });
    }
    return result.commandResults.map(row => row.returnValues[0]?.bcs);
  }

  async function readPartition(entityId: string, ownerId: number): Promise<Partition | null> {
    const name = { type: `${d.core.origin}::entity::ComponentKey`, bcs: bcs.u64().serialize(ownerId).toBytes() };
    const object = await readAssemblyDynamicField(client, entityId, name, true);
    const expected = `0x2::dynamic_field::Field<${name.type},${d.core.origin}::component::Component<${d.inventory.origin}::inventory::Inventory>>`;
    if (!object || normalizeStructTag(object.type) !== normalizeStructTag(expected)) return null;
    const component = suiAssemblyFields(object.json.value);
    if (suiAssemblyOption(component?.name) !== String(ownerId)) throw new Error("Modular storage partition owner changed");
    const inv = suiAssemblyFields(component.inner);
    const bag = suiAssemblyFields(inv?.items);
    if (uint(suiAssemblyFields(bag?.balances)?.size, "unexpected stack count", true) !== 0n) {
      throw new Error("Singleton companion contains an unexpected stack balance");
    }
    const stored = suiAssemblyFields(bag?.singletons);
    const tableId = moveObjectID(stored?.id, "singleton table ID");
    const singletons = new Map<string, Stored>();
    const seen = new Set<string>();
    let cursor: string | null = null;
    do {
      const page = await client.listDynamicFields({ parentId: tableId, cursor, limit: 50 });
      const rows = await Promise.all(page.dynamicFields.map(async field => {
        if (field.name.type !== "u64") throw new Error("Modular storage contains a non-item key");
        const itemId = bcs.u64().parse(field.name.bcs);
        const object = await readAssemblyMoveObject(client, field.fieldId);
        const info = suiAssemblyFields(suiAssemblyFields(object.json.value)?.value);
        if (uint(object.json.name, "chain item ID").toString() !== itemId) throw new Error("Modular storage item ID changed");
        return { itemId, key: readKey(info?.key), unitVolume: uint(info?.unit_volume, "chain singleton volume") };
      }));
      for (const row of rows) {
        if (singletons.has(row.itemId)) throw new Error("Duplicate modular storage item ID");
        singletons.set(row.itemId, row);
      }
      cursor = page.hasNextPage ? page.cursor : null;
      if (page.hasNextPage && (!cursor || seen.has(cursor))) throw new Error("Invalid modular storage pagination");
      if (cursor) seen.add(cursor);
    } while (cursor);
    const used = uint(inv?.used, "used nano-m³", true);
    const capacity = uint(inv?.capacity, "capacity nano-m³");
    if (BigInt(singletons.size) !== uint(stored.size, "singleton table size", true) ||
        used !== [...singletons.values()].reduce((total, item) => total + item.unitVolume, 0n) || used > capacity) {
      throw new Error("Modular storage contents changed during verification");
    }
    return { ownerId, capacity, used, singletons };
  }

  async function readCompanion(assembly: StorageSingletonAssembly): Promise<Companion | null> {
    const id = deriveStorageSingletonEntityID(d, assembly.itemId);
    const object = await readAssemblyMoveObject(client, id, true);
    if (!object) return null;
    const fields = object.json, key = suiAssemblyFields(fields.key);
    if (normalizeStructTag(object.type) !== normalizeStructTag(`${d.core.origin}::entity::Entity`) ||
        key?.tenant !== TENANT || String(key.id) !== assembly.itemId || object.owner?.$kind !== "Shared") {
      throw new Error("Modular storage companion binding changed");
    }
    const componentIds = suiAssemblyFields(fields.component_ids)?.contents;
    if (!Array.isArray(componentIds)) throw new Error("Modular storage companion component IDs are missing");
    const ids = componentIds.map(id => BigInt(id))
      .filter(id => id > FUEL_BAY_ID && id <= BigInt(Number.MAX_SAFE_INTEGER)).map(Number);
    const partitions = new Map<number, Partition>();
    for (const partition of await Promise.all(ids.map(ownerId => readPartition(id, ownerId)))) {
      if (partition) partitions.set(partition.ownerId, partition);
    }
    const tx = new Transaction();
    makeCommands(d, tx).core("entity", "has_admin_action", [tx.object(id), tx.pure.string(POWER_ACTION)]);
    const [binding] = await simulate(tx);
    if (!binding || !bcs.bool().parse(binding)) throw new Error("The existing modular Entity is not an SSU companion");
    const rawCap = suiAssemblyOption(fields.access_cap_id);
    return { id, capId: rawCap ? moveObjectID(rawCap, "companion AccessCap") : null, partitions };
  }

  async function statuses(entity: Companion) {
    const tx = new Transaction();
    const { call } = makeCommands(d, tx);
    const owners = [...entity.partitions.keys()];
    if (!owners.length) return new Map<number, number>();
    for (const ownerId of owners) {
      call(d.power, "power_grid", "module_status", [tx.object(entity.id), tx.pure.u64(ownerId), tx.object.clock()]);
    }
    const reply = await simulate(tx);
    return new Map(owners.map((ownerId, index) => {
      const bytes = reply[index];
      if (bytes?.length !== 1 || bytes[0] > 5) throw new Error("Modular storage power status is invalid");
      return [ownerId, bytes[0]]; // PowerStatus::Online is the first Move enum variant.
    }));
  }

  async function ensureVariant(variant: Variant, save?: (label: string, tx: Transaction) => Promise<unknown>) {
    const id = deriveVariantID(d, variant.key);
    const expected = [variant.volume, variant.mass ? 9 : 0, ...variant.properties.map(p => [p.id, p.magnitude, p.negative])];
    const fingerprint = JSON.stringify([id, expected], (_, value) => typeof value === "bigint" ? value.toString() : value);
    if (confirmedVariants.has(fingerprint)) return id;
    let object = await readAssemblyMoveObject(client, id, true);
    if (!object) {
      if (!save) throw new Error("Modular storage singleton is missing its immutable variant");
      await save(`singleton:variant:${id}`, registerVariant(d, variant));
      object = await readAssemblyMoveObject(client, id);
    }
    const fields = object.json;
    const entries = suiAssemblyFields(fields.values)?.contents;
    const actual = [uint(fields.unit_volume, "variant volume"), Number(fields.decimals),
      ...entries.map(entry => {
        const row = suiAssemblyFields(entry), value = suiAssemblyFields(row.value);
        return [Number(row.key), BigInt(value.magnitude), value.negative];
      })];
    if (normalizeStructTag(object.type) !== normalizeStructTag(`${d.variant.origin}::variant::Variant`) ||
        object.owner?.$kind !== "Immutable" || !sameKey(variant.key, readKey(fields.key)) ||
        JSON.stringify([id, actual], (_, value) => typeof value === "bigint" ? value.toString() : value) !== fingerprint) {
      throw new Error("Immutable modular variant does not match the game's item stats");
    }
    confirmedVariants.add(fingerprint);
    return id;
  }

  async function ensureSponsor(save: (label: string, tx: Transaction) => Promise<unknown>) {
    if (sponsorVerified) return;
    const read = async () => {
      const tx = new Transaction();
      makeCommands(d, tx).core("admin_service", "is_sponsor", [tx.object(d.adminAcl), tx.pure.address(adminAddress)]);
      const [bytes] = await simulate(tx);
      return !!bytes && bcs.bool().parse(bytes);
    };
    if (!await read()) {
      const tx = new Transaction();
      makeCommands(d, tx).core("admin_service", "add_sponsors", [tx.object(d.adminAcl), tx.pure.vector("address", [adminAddress])]);
      await save("singleton:enable-sponsor", tx);
      if (!await read()) throw new Error("Modular storage sponsor was not verified");
    }
    sponsorVerified = true;
  }

  async function verifyAccessCap(entity: Companion) {
    if (!entity.capId) return false;
    const cap = await readAssemblyMoveObject(client, entity.capId);
    if (normalizeStructTag(cap.type) !== normalizeStructTag(`${d.core.origin}::access_cap::AccessCap`) ||
        cap.owner?.$kind !== "AddressOwner" || normalizeSuiAddress(cap.owner.AddressOwner) !== adminAddress ||
        moveObjectID(cap.json.entity, "AccessCap entity") !== entity.id || cap.json.transferable !== false) {
      throw new Error("Modular storage AccessCap is not held by the configured administrator");
    }
    return true;
  }

  async function prepareFuel(entityId: string, save: (label: string, tx: Transaction) => Promise<unknown>) {
    // FuelBayState reports remaining quantity at the grid's 1e4 scale.
    const tx = new Transaction();
    makeCommands(d, tx).call(d.power, "power_grid", "projected_bays", [tx.object(entityId), tx.object.clock()]);
    const [bytes] = await simulate(tx);
    if (!bytes) throw new Error("Modular storage fuel bay is not readable");
    const Fuel = bcs.struct("Fuel", { fuel_type: bcs.option(bcs.u64()), quantity: bcs.u64(), impulse: bcs.u64(),
      containment_burden: bcs.u64(), volatility: bcs.u64(), thermal_inefficiency: bcs.u64() });
    const Bays = bcs.vector(bcs.struct("Entry", { key: bcs.u64(),
      value: bcs.struct("FuelBayState", { capacity: bcs.u64(), containment_rating: bcs.u64(), online: bcs.bool(), fuel: Fuel }) }));
    const bay = Bays.parse(bytes).find(row => BigInt(row.key) === FUEL_BAY_ID)?.value;
    if (!bay || BigInt(bay.capacity) !== FUEL_BAY_CAPACITY) throw new Error("Modular storage fuel bay changed");
    const unfilled = (FUEL_BAY_CAPACITY - BigInt(bay.fuel.quantity)) * 100_000n;
    const amount = unfilled < COMPANION_FUEL_MASS ? unfilled : COMPANION_FUEL_MASS;
    // Supplying no extra fuel is still useful when an existing grid was switched off.
    return { id: amount > 0n ? await ensureVariant(fuelVariant(), save) : "", amount };
  }

  function desired(assembly: StorageSingletonAssembly) {
    const rows = new Map<number, Map<string, Variant>>();
    rows.set(assembly.ownerId, new Map());
    const ids = new Set<string>();
    for (const item of assembly.singletons ?? []) {
      const id = uint(item.itemId, "item ID").toString();
      if (ids.has(id)) throw new Error("Duplicate local singleton storage item");
      ids.add(id);
      const ownerId = Number(uint(item.ownerId, "inventory owner"));
      if (!Number.isSafeInteger(ownerId) || BigInt(ownerId) <= FUEL_BAY_ID) {
        throw new Error("Unsupported singleton storage inventory owner");
      }
      if (!rows.has(ownerId)) rows.set(ownerId, new Map());
      rows.get(ownerId)!.set(id, variantFor(item));
    }
    return rows;
  }

  function plan(wanted: ReturnType<typeof desired>, entity: Companion): Planned[] {
    const changes: Planned[] = [];
    for (const ownerId of new Set([...wanted.keys(), ...entity.partitions.keys()])) {
      const before = entity.partitions.get(ownerId)?.singletons ?? new Map<string, Stored>();
      const after = wanted.get(ownerId) ?? new Map<string, Variant>();
      for (const itemId of new Set([...before.keys(), ...after.keys()])) {
        const remove = before.get(itemId), variant = after.get(itemId);
        if (remove && variant && sameKey(remove.key, variant.key) && remove.unitVolume === variant.volume) continue;
        changes.push({ ownerId, remove, ...(variant ? { add: { itemId, variant, variantObjectId: deriveVariantID(d, variant.key) } } : {}) });
      }
    }
    return changes;
  }

  async function readStatus(assembly: StorageSingletonAssembly, characterId?: number) {
    ready.delete(assembly.itemId);
    const wanted = desired(assembly);
    const entity = await readCompanion(assembly);
    const power = entity ? await statuses(entity) : new Map<number, number>();
    const validCap = entity && await verifyAccessCap(entity);
    const changes = entity ? plan(wanted, entity) : [];
    for (const [ownerId, items] of wanted) {
      const partition = entity?.partitions.get(ownerId);
      for (const [itemId, variant] of items) {
        const current = partition?.singletons.get(itemId);
        if (current && sameKey(current.key, variant.key) && current.unitVolume === variant.volume) await ensureVariant(variant);
      }
    }
    if (assembly.status === 2 && validCap && sponsorVerified) {
      ready.set(assembly.itemId, new Set([...power].filter(([, status]) => status === 0).map(([ownerId]) => ownerId)));
    }
    const owners = characterId !== undefined ? [characterId] : [...new Set([...wanted.keys(), ...power.keys()])];
    const partitions = owners.map(ownerId => {
      const partition = entity?.partitions.get(ownerId);
      const powered = power.get(ownerId) === 0;
      const needsPower = (assembly.status === 2 && wanted.has(ownerId)) || Boolean(partition?.singletons.size);
      return { characterId: ownerId, componentId: String(ownerId), powered,
        synchronized: (!needsPower || powered) && !changes.some(move => move.ownerId === ownerId), capacity: partition?.capacity.toString(),
        used: partition?.used.toString(), items: [...(partition?.singletons.values() ?? [])].map(item => ({
          itemId: item.itemId, typeId: item.key.type_id.toString(), variantId: item.key.variant_id.toString(),
          unitVolume: item.unitVolume.toString(),
        })) };
    });
    return { companionObjectId: entity?.id ?? null, synchronized: partitions.every(p => p.synchronized), partitions };
  }

  async function hasChanges(assembly: StorageSingletonAssembly) {
    const result = await readStatus(assembly);
    if (assembly.status === 2) return !result.synchronized || !ready.get(assembly.itemId)?.has(assembly.ownerId);
    return result.partitions.some(partition => partition.items.length > 0 && !partition.synchronized);
  }

  async function sync(assembly: StorageSingletonAssembly) {
    const wanted = desired(assembly);
    const save = (label: string, tx: Transaction) => execute(label, tx, undefined,
      assertSnapshotCurrent ? () => assertSnapshotCurrent(assembly) : undefined);
    ready.delete(assembly.itemId);
    let entity = await readCompanion(assembly);
    if (!entity) {
      if (assembly.status !== 2) return;
      await save(`singleton:${assembly.itemId}:create`, prepareCompanion(d, assembly));
      entity = await readCompanion(assembly);
      if (!entity) throw new Error("Modular storage companion was not confirmed");
    }
    for (const [ownerId, items] of wanted) {
      if (!entity.partitions.has(ownerId) && (assembly.status === 2 || items.size > 0)) {
        const tx = new Transaction();
        installPartition(d, tx, tx.object(entity.id), assembly, ownerId);
        await save(`singleton:${assembly.itemId}:partition:${ownerId}`, tx);
      }
    }
    entity = await readCompanion(assembly);
    if (!entity) throw new Error("Modular storage companion disappeared");
    if (assembly.status !== 2 && !plan(wanted, entity).length) return;
    await ensureSponsor(save);
    if (!entity.capId) {
      const tx = new Transaction();
      const { core, completeAdmin } = makeCommands(d, tx);
      const ref = tx.object(entity.id);
      completeAdmin(ref, core("entity", "mint_access", [ref, tx.pure.address(adminAddress), tx.pure.bool(false)]));
      await save(`singleton:${assembly.itemId}:access`, tx);
      entity = await readCompanion(assembly);
    }
    if (!entity?.capId || !await verifyAccessCap(entity)) throw new Error("Modular storage AccessCap was not confirmed");
    const power = await statuses(entity);
    let fuelPrepared = false;
    for (const [ownerId, status] of power) {
      if (status === 0) continue;
      if (!wanted.has(ownerId) && !entity.partitions.get(ownerId)!.singletons.size) continue;
      const fuel = !fuelPrepared && ![...power.values()].includes(0) ? await prepareFuel(entity.id, save) : undefined;
      await save(`singleton:${assembly.itemId}:power:${ownerId}`, powerPartition(d, entity.id, ownerId, entity.capId, fuel));
      fuelPrepared ||= !!fuel;
    }
    const changes = plan(wanted, entity);
    for (const change of changes) if (change.add) await ensureVariant(change.add.variant, save);
    // Release space before filling it, including moves between two owner partitions.
    const operations = [...changes.filter(move => move.remove).map(({ add, ...move }) => move),
      ...changes.filter(move => move.add).map(({ remove, ...move }) => move)];
    for (let i = 0; i < operations.length; i += 8) {
      await save(`singleton:${assembly.itemId}:inventory:${i}`, bridgeSingletons(d, entity.id, operations.slice(i, i + 8)));
    }
    const status = await readStatus(assembly);
    if (!status.synchronized) {
      throw new Error("Modular storage inventory did not synchronize");
    }
  }

  async function assertRetirementCustodyClear(assembly: StorageSingletonAssembly) {
    const companion = await readCompanion(assembly);
    if (!companion) return assertUnclaimedAssemblyObject(client, d.objectRegistry, deriveStorageSingletonEntityID(d, assembly.itemId));
    if ([...companion.partitions.values()].some(partition => partition.singletons.size > 0)) {
      throw new Error("Modular storage still contains singleton assets");
    }
  }

  return { sync, hasChanges, readStatus, assertRetirementCustodyClear,
    isReady(storageID: number, characterID: number) { return ready.get(String(storageID))?.has(characterID) === true; } };
}
