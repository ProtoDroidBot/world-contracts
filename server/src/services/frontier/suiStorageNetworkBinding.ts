import { bcs } from "@mysten/sui/bcs";
import type { Ed25519Keypair } from "@mysten/sui/keypairs/ed25519";
import type { SuiGrpcClient } from "@mysten/sui/grpc";
import { Transaction } from "@mysten/sui/transactions";
import { isValidTransactionDigest, normalizeStructTag, normalizeSuiAddress, SUI_CLOCK_OBJECT_ID } from "@mysten/sui/utils";
import { NETWORK_NODE_RADIUS_METERS } from "./networkNodeEnergyConfig";
import { assemblyLocationHash, suiAssemblyFields, suiAssemblyOption } from "./suiAssemblyChain";
import { createAssemblyLocationProof } from "./suiAssemblyContents";
import { assemblyMoveBytes, readAssemblyDynamicField, readAssemblyMoveObject, type AssemblyMoveObject, type AssemblyReadClient } from "./suiAssemblyGrpc";
import type { AssemblySnapshot } from "./suiAssemblySnapshot";
import { networkBindingKindForAssembly, type AdditionalNetworkBindingOperation, type NetworkBindingAssemblyKind } from "./storageNetworkBindingState";
import { worldModulePackage, type SuiWorldPackages } from "./suiWorldPackages";

const MAX_GRANT_DURATION_MS = 600_000;
const PROOF_DURATION_MS = 60_000;
const BINDING_ASSEMBLIES = {
  storage_unit: { module: "storage_unit", type: "StorageUnit", label: "Storage Unit" },
  turret: { module: "turret", type: "Turret", label: "Smart Turret" },
  gate: { module: "gate", type: "Gate", label: "Smart Gate" },
  industry: { module: "assembly", type: "Assembly", label: "Smart Industry" },
} as const satisfies Record<NetworkBindingAssemblyKind, { module: string; type: string; label: string }>;
const NetworkBindingEndpoint = bcs.struct("NetworkBindingEndpoint", {
  node_id: bcs.Address,
  location_revision: bcs.u64(),
});
// The binding modules use the original Storage Unit scope, including its field order and proof domain.
const NetworkBindingChange = bcs.struct("NetworkBindingChange", {
  operation_id: bcs.vector(bcs.u8()),
  storage_unit_id: bcs.Address,
  storage_unit_type: bcs.u64(),
  requester: bcs.Address,
  requester_wallet: bcs.Address,
  requester_revision: bcs.u64(),
  source: bcs.option(NetworkBindingEndpoint),
  destination: bcs.option(NetworkBindingEndpoint),
  binding_revision: bcs.u64(),
  location_revision: bcs.u64(),
  tenant: bcs.string(),
  solar_system_id: bcs.u64(),
});
const NetworkBindingGrant = bcs.struct("NetworkBindingGrant", {
  id: bcs.Address,
  change: NetworkBindingChange,
  node_id: bcs.Address,
  owner: bcs.Address,
  owner_revision: bcs.u64(),
  owner_cap_id: bcs.Address,
  cap_revision: bcs.u64(),
  expires_at_ms: bcs.u64(),
});
const NetworkBindingGrantCreated = bcs.struct("NetworkBindingGrantCreatedEvent", {
  grant_id: bcs.Address,
  change: NetworkBindingChange,
  node_id: bcs.Address,
  owner: bcs.Address,
  expires_at_ms: bcs.u64(),
});
const NetworkBindingChanged = bcs.struct("NetworkBindingChangedEvent", {
  operation_id: bcs.vector(bcs.u8()),
  storage_unit_id: bcs.Address,
  requester: bcs.Address,
  source_node_id: bcs.option(bcs.Address),
  destination_node_id: bcs.option(bcs.Address),
  revision: bcs.u64(),
});
const AdditionalNetworkBindingChanged = bcs.struct("AdditionalNetworkBindingChangedEvent", {
  operation_id: bcs.vector(bcs.u8()),
  storage_unit_id: bcs.Address,
  requester: bcs.Address,
  source_node_id: bcs.Address,
  additional_node_id: bcs.Address,
  attached: bcs.bool(),
  revision: bcs.u64(),
});

export type SuiStorageNetworkBindingIntent = {
  operationId: string;
  storage: AssemblySnapshot;
  source: AssemblySnapshot | null;
  destination: AssemblySnapshot | null;
  expectedRevision: number;
  operationKind?: AdditionalNetworkBindingOperation;
  additionalNodeIds?: string[];
};

export type SuiNetworkBindingKind = NetworkBindingAssemblyKind;
export type SuiStorageNetworkBindingApproval = { nodeItemId: string; digest: string; grantId?: string };
export type FinalizedStorageNetworkBindingApproval = Required<SuiStorageNetworkBindingApproval> & { expiresAtMs: number };
export type SuiStorageNetworkTopology = {
  revision: number;
  nodeId: string | null;
  members: Record<string, boolean>;
  additionalNodeIds?: string[];
  additionalMembers?: Record<string, boolean>;
  additionalSourceMembers?: Record<string, boolean>;
};

export function matchesAdditionalNetworkTopology(deriveId: (itemId: string) => string,
  intent: SuiStorageNetworkBindingIntent, topology: SuiStorageNetworkTopology, committed: boolean) {
  const { source, destination, operationKind } = intent;
  if (!source || !destination || !operationKind || !intent.additionalNodeIds || !topology.additionalNodeIds) return false;
  const expected = new Set(intent.additionalNodeIds);
  const attaching = operationKind === "attach_additional";
  if (expected.has(destination.itemId) === attaching || expected.has(source.itemId)) return false;
  if (committed) {
    if (attaching) expected.add(destination.itemId);
    else expected.delete(destination.itemId);
  }
  return topology.additionalNodeIds.length === expected.size &&
    [...expected].every(id => topology.additionalNodeIds!.includes(normalizeSuiAddress(deriveId(id)))) &&
    topology.additionalMembers?.[destination.itemId] === expected.has(destination.itemId) &&
    topology.additionalMembers?.[source.itemId] === false &&
    topology.additionalSourceMembers?.[source.itemId] === (expected.size > 0) &&
    topology.additionalSourceMembers?.[destination.itemId] === false;
}

type World = SuiWorldPackages & {
  objectRegistryId: string;
  energyConfigId: string;
  serverAddressRegistryId: string;
  relocation?: { travelTypeOrigin?: string };
};
type Options = {
  client: AssemblyReadClient & Pick<SuiGrpcClient, "getTransaction" | "simulateTransaction" | "getMoveFunction">;
  world: World;
  tenant: string;
  deriveId(itemId: string): string;
  serverSigner: Ed25519Keypair;
  now?: () => number;
};

function address(value: any, label: string): string {
  const fields = suiAssemblyFields(value);
  const raw = typeof fields === "string" ? fields : fields?.id ?? fields?.bytes;
  if (typeof raw !== "string" || !/^0x[0-9a-f]{1,64}$/i.test(raw) || BigInt(raw) === 0n) {
    throw new Error(`Invalid ${label} in Network Node binding state`);
  }
  return normalizeSuiAddress(raw);
}

function integer(value: unknown, label: string): number {
  const result = Number(value);
  if (!/^\d+$/.test(String(value)) || !Number.isSafeInteger(result) || result < 0) {
    throw new Error(`Invalid ${label} in Network Node binding state`);
  }
  return result;
}

function uuidBytes(value: string): number[] {
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)) {
    throw new Error("Network Node binding operation ID must be a UUID");
  }
  return [...Buffer.from(value.replaceAll("-", ""), "hex")];
}

function assertType(actual: string, expected: string) {
  if (normalizeStructTag(actual) !== normalizeStructTag(expected)) throw new Error(`Expected Sui object type ${expected}`);
}

function matchKey(object: AssemblyMoveObject, itemId: string, tenant: string) {
  const key = suiAssemblyFields(object.json.key);
  if (String(key?.id ?? key?.item_id) !== itemId || key?.tenant !== tenant) {
    throw new Error(`Sui object ${object.objectId} does not match game item ${itemId} in tenant ${tenant}`);
  }
}

function sameBytes(a: ArrayLike<number>, b: ArrayLike<number>): boolean {
  return Buffer.from(a).equals(Buffer.from(b));
}

function statusVariant(value: unknown): string {
  const fields = suiAssemblyFields(value);
  const status = suiAssemblyFields(fields?.status ?? fields);
  return typeof status === "string" ? status : status?.["@variant"] ?? status?.$kind ?? status?.variant;
}

function bindingKind(assembly: AssemblySnapshot): SuiNetworkBindingKind {
  const kind = networkBindingKindForAssembly(assembly);
  if (kind) return kind;
  throw new Error(`Game item ${assembly.itemId} does not support Network Node binding changes`);
}

export function createSuiStorageNetworkBinding({ client, world, tenant, deriveId, serverSigner, now = Date.now }: Options) {
  const packageId = address(world.packageId, "World package");
  const typeOrigin = address(world.typeOrigin ?? packageId, "World type origin");
  const travelTypeOrigin = address(world.relocation?.travelTypeOrigin ?? worldModulePackage(world, "gate").typeOrigin, "Gate travel type origin");
  const registryId = address(world.objectRegistryId, "Object Registry");
  const energyConfigId = address(world.energyConfigId, "Energy Config");
  const signerRegistryId = address(world.serverAddressRegistryId, "server address registry");
  const nodeType = `${typeOrigin}::network_node::NetworkNode`;
  const endpointType = `${typeOrigin}::storage_unit::NetworkBindingEndpoint`;
  const grantType = `${typeOrigin}::storage_unit::NetworkBindingGrant`;
  const objectId = (itemId: string) => address(deriveId(itemId), "derived game object ID");
  const family = (kind: SuiNetworkBindingKind) => worldModulePackage(world, BINDING_ASSEMBLIES[kind].module);
  const assemblyType = (kind: SuiNetworkBindingKind) => `${family(kind).typeOrigin}::${BINDING_ASSEMBLIES[kind].module}::${BINDING_ASSEMBLIES[kind].type}`;
  const target = (kind: SuiNetworkBindingKind, name: string) => `${family(kind).packageId}::${BINDING_ASSEMBLIES[kind].module}::${name}` as const;
  const verified = new Set<SuiNetworkBindingKind>();
  const verifiedAdditional = new Set<SuiNetworkBindingKind>();

  async function supported(kind: SuiNetworkBindingKind = "storage_unit"): Promise<boolean> {
    if (verified.has(kind)) return true;
    try {
      const [{ function: endpoint }, registry, energy, signers] = await Promise.all([
        client.getMoveFunction({ packageId: family(kind).packageId, moduleName: BINDING_ASSEMBLIES[kind].module, name: "network_binding_endpoint" }),
        client.getObject({ objectId: registryId }),
        client.getObject({ objectId: energyConfigId }),
        client.getObject({ objectId: signerRegistryId }),
      ]);
      const declared = endpoint.returns.length === 1 && endpoint.returns[0];
      if (!declared || declared.reference !== null || declared.body.$kind !== "datatype") return false;
      assertType(declared.body.datatype.typeName, endpointType);
      assertType(registry.object.type, `${typeOrigin}::object_registry::ObjectRegistry`);
      assertType(energy.object.type, `${typeOrigin}::energy::EnergyConfig`);
      assertType(signers.object.type, `${typeOrigin}::access::ServerAddressRegistry`);
      const tx = new Transaction();
      tx.setSender(serverSigner.toSuiAddress());
      tx.moveCall({ target: target(kind, "is_network_binding_supported") });
      tx.moveCall({ target: `${packageId}::access::is_authorized_server_address`, arguments: [
        tx.object(signerRegistryId), tx.pure.address(serverSigner.toSuiAddress()),
      ] });
      const result = await client.simulateTransaction({ transaction: tx, checksEnabled: false, include: { commandResults: true } });
      const checks = result.commandResults?.map(command => command.returnValues[0]?.bcs);
      const ready = result.$kind === "Transaction" && result.Transaction.status.success === true &&
        checks?.length === 2 && checks.every(value => value?.length === 1 && bcs.bool().parse(value));
      if (ready) verified.add(kind);
      return ready;
    } catch {
      return false;
    }
  }

  async function requireSupported(kind: SuiNetworkBindingKind) {
    if (!(await supported(kind))) {
      throw new Error(`${BINDING_ASSEMBLIES[kind].label} network binding requires the guarded base World deployment`);
    }
  }

  async function additionalSupported(kind: SuiNetworkBindingKind = "storage_unit"): Promise<boolean> {
    if (verifiedAdditional.has(kind)) return true;
    if (!await supported(kind)) return false;
    try {
      const tx = new Transaction();
      tx.setSender(serverSigner.toSuiAddress());
      tx.moveCall({ target: target(kind, "is_additional_network_binding_supported") });
      const result = await client.simulateTransaction({ transaction: tx, checksEnabled: false, include: { commandResults: true } });
      const check = result.commandResults?.[0]?.returnValues[0]?.bcs;
      const ready = result.$kind === "Transaction" && result.Transaction.status.success === true &&
        result.commandResults?.length === 1 &&
        check?.length === 1 && bcs.bool().parse(check);
      if (ready) verifiedAdditional.add(kind);
      return ready;
    } catch {
      return false;
    }
  }

  async function requireAdditionalSupported(kind: SuiNetworkBindingKind) {
    if (!await additionalSupported(kind)) {
      throw new Error(`${BINDING_ASSEMBLIES[kind].label} additional Network Node binding requires a World published with the guarded ABI`);
    }
  }

  async function marker(parent: string, key: string, origin = typeOrigin) {
    const object = await readAssemblyDynamicField(client, parent, { type: `${origin}::${key}`, bcs: Uint8Array.of(0) }, true);
    if (!object) return null;
    if (object.json.value === undefined || object.json.value === null) throw new Error(`Empty Sui dynamic field ${key} on ${parent}`);
    return suiAssemblyFields(object.json.value);
  }

  async function memberMarker(parent: string, key: string): Promise<string[]> {
    const value = await marker(parent, key);
    if (value === null) return [];
    if (!Array.isArray(value)) throw new Error(`Invalid Network Node membership ${key}`);
    const members = value.map(member => address(member, "additional binding member ID"));
    if (new Set(members).size !== members.length) throw new Error(`Duplicate Network Node membership ${key}`);
    return members;
  }

  async function readGateTravel(object: AssemblyMoveObject, legacyRelocation: unknown) {
    const id = object.objectId;
    if (legacyRelocation !== null) throw new Error(`Smart Gate ${id} has an obsolete relocation record`);
    const [relocation, travelStatus] = await Promise.all([
      marker(id, "gate::TravelRelocationKey", travelTypeOrigin),
      marker(id, "gate::TravelStatusKey", travelTypeOrigin),
    ]);
    const historical = statusVariant(object.json.status);
    if (relocation === null && travelStatus === null) return { status: historical, relocation: null };
    const status = statusVariant(travelStatus);
    if (!relocation || !travelStatus || historical !== "NULL" ||
        integer(relocation.revision, "Gate travel relocation revision") === 0 || relocation.released !== (status === "NULL")) {
      throw new Error(`Smart Gate ${id} has inconsistent travel relocation state`);
    }
    const { object: latest } = await client.getObject({ objectId: id });
    if (latest.version !== object.version || latest.digest !== object.digest) {
      throw new Error(`Smart Gate ${id} changed during the travel relocation read`);
    }
    return { status, relocation };
  }

  async function readStructure(assembly: AssemblySnapshot, type: string) {
    const id = objectId(assembly.itemId);
    const [object, baseRelocation] = await Promise.all([
      readAssemblyMoveObject(client, id), marker(id, "location::RelocationKey"),
    ]);
    assertType(object!.type, type);
    if (address(object!.objectId, "structure ID") !== id || object!.owner.$kind !== "Shared") {
      throw new Error(`Sui structure ${assembly.itemId} is not shared under its derived ID`);
    }
    matchKey(object!, assembly.itemId, tenant);
    if (String(object!.json.type_id) !== String(assembly.typeId)) throw new Error(`Sui structure ${assembly.itemId} has a different type ID`);
    const { status, relocation } = assembly.kind === "gate" ? await readGateTravel(object!, baseRelocation)
      : { status: statusVariant(object!.json.status), relocation: baseRelocation };
    if (status !== "OFFLINE" && (assembly.kind !== "network_node" || status !== "ONLINE")) {
      throw new Error(`Sui structure ${assembly.itemId} is not anchored in the required state`);
    }
    const revision = relocation === null ? 0 : integer(relocation.revision, "relocation revision");
    const hash = [...assemblyMoveBytes(suiAssemblyFields(object!.json.location)?.location_hash)];
    if ((relocation !== null && relocation.released !== false) || revision !== (assembly.chainRelocationRevision ?? 0) ||
        !sameBytes(hash, assemblyLocationHash(assembly))) {
      throw new Error(`Sui structure ${assembly.itemId} is no longer at its recorded location`);
    }
    return { id, object: object!, hash, revision, capId: address(object!.json.owner_cap_id, "canonical OwnerCap") };
  }

  async function readCharacter(ownerId: number) {
    const id = objectId(String(ownerId));
    const [object, revision] = await Promise.all([
      readAssemblyMoveObject(client, id), marker(id, "character::OwnerRevision"),
    ]);
    assertType(object!.type, `${typeOrigin}::character::Character`);
    if (address(object!.objectId, "Character ID") !== id || object!.owner.$kind !== "Shared") {
      throw new Error(`Sui Character ${ownerId} is not shared under its derived ID`);
    }
    matchKey(object!, String(ownerId), tenant);
    return { id, wallet: address(object!.json.character_address, "Character wallet"), revision: integer(revision ?? 0, "owner revision") };
  }

  async function readExactCap(capId: string, allowedId: string, owner: string, type: string) {
    const cap = (await readAssemblyMoveObject(client, capId))!;
    assertType(cap.type, `${typeOrigin}::access::OwnerCap<${type}>`);
    const parent = cap.owner.$kind === "AddressOwner" ? cap.owner.AddressOwner
      : cap.owner.$kind === "ObjectOwner" ? cap.owner.ObjectOwner : null;
    if (address(cap.objectId, "OwnerCap ID") !== capId || !parent || address(parent, "OwnerCap custodian") !== owner ||
        address(cap.json.authorized_object_id, "OwnerCap target") !== allowedId) {
      throw new Error(`Canonical OwnerCap ${capId} no longer authorizes ${allowedId} for the node or assembly owner`);
    }
    return { objectId: capId, version: cap.version, digest: cap.digest };
  }

  async function readNode(assembly: AssemblySnapshot, childId: string, includeAdditional = false) {
    if (assembly.kind !== "network_node") throw new Error(`Game item ${assembly.itemId} is not a Network Node`);
    const structure = await readStructure(assembly, nodeType);
    const members = structure.object.json.connected_assembly_ids;
    if (!Array.isArray(members)) throw new Error(`Network Node ${assembly.itemId} membership is unavailable`);
    const membership = members.map(value => address(value, "connected assembly ID"));
    if (new Set(membership).size !== membership.length) throw new Error(`Network Node ${assembly.itemId} has duplicate memberships`);
    const [additional, additionalSources] = includeAdditional ? await Promise.all([
      memberMarker(structure.id, "network_node::AdditionalNetworkBindingKey"),
      memberMarker(structure.id, "network_node::AdditionalNetworkBindingSourceKey"),
    ]) : [[], []];
    return { ...structure, assembly, containsChild: membership.includes(childId),
      containsAdditional: additional.includes(childId), supportsAdditional: additionalSources.includes(childId) };
  }

  async function readTopologyState(assembly: AssemblySnapshot, affectedNodes: AssemblySnapshot[], kind: SuiNetworkBindingKind,
    includeAdditional = false) {
    const id = objectId(assembly.itemId);
    const [structure, binding, nodes, additionalNodeIds] = await Promise.all([
      readStructure(assembly, assemblyType(kind)), marker(id, `${BINDING_ASSEMBLIES[kind].module}::NetworkBindingKey`, family(kind).typeOrigin),
      Promise.all(affectedNodes.map(node => readNode(node, id, includeAdditional))),
      includeAdditional ? memberMarker(id, "storage_unit::AdditionalNetworkBindingKey") : undefined,
    ]);
    if (!Object.hasOwn(structure.object.json, "energy_source_id")) throw new Error("Assembly binding pointer is unavailable");
    const source = suiAssemblyOption(structure.object.json.energy_source_id);
    const topology: SuiStorageNetworkTopology = {
      revision: integer(binding === null ? 0 : binding.revision, "binding revision"),
      nodeId: source === null ? null : address(source, "bound node ID"),
      members: Object.fromEntries(nodes.map(node => [node.assembly.itemId, node.containsChild])),
      ...(includeAdditional ? { additionalNodeIds,
        additionalMembers: Object.fromEntries(nodes.map(node => [node.assembly.itemId, node.containsAdditional])),
        additionalSourceMembers: Object.fromEntries(nodes.map(node => [node.assembly.itemId, node.supportsAdditional])),
      } : {}),
    };
    return { structure, nodes, topology };
  }

  async function readTopology(assembly: AssemblySnapshot, affectedNodes: AssemblySnapshot[], includeAdditional = false) {
    const kind = bindingKind(assembly);
    await requireSupported(kind);
    if (includeAdditional) await requireAdditionalSupported(kind);
    return (await readTopologyState(assembly, affectedNodes, kind, includeAdditional)).topology;
  }

  async function readContext(intent: SuiStorageNetworkBindingIntent) {
    const { storage: assembly, source, destination, expectedRevision } = intent;
    const kind = bindingKind(assembly);
    const operation = uuidBytes(intent.operationId);
    if (intent.operationKind) {
      await requireAdditionalSupported(kind);
      operation.push(intent.operationKind === "attach_additional" ? 1 : 2);
    }
    if (assembly.status !== 1 || !Number.isSafeInteger(assembly.solarSystemId) || assembly.solarSystemId <= 0 ||
        !Number.isSafeInteger(expectedRevision) || expectedRevision < 0 || (!source && !destination) || source?.itemId === destination?.itemId ||
        assembly.networkNodeId !== (source?.itemId ?? null)) throw new Error("Invalid assembly binding endpoints");
    const affected = [source, destination].filter((entry): entry is AssemblySnapshot => entry !== null);
    for (const node of affected) {
      const distance = Math.hypot(node.position.x - assembly.position.x, node.position.y - assembly.position.y,
        node.position.z - assembly.position.z);
      if (node.solarSystemId !== assembly.solarSystemId || !Number.isFinite(distance) || distance > NETWORK_NODE_RADIUS_METERS) {
        throw new Error(`Network Node ${node.itemId} is outside the assembly binding range or solar system`);
      }
    }
    await requireSupported(kind);
    const [state, requester, clock] = await Promise.all([
      readTopologyState(assembly, affected, kind, Boolean(intent.operationKind)), readCharacter(assembly.ownerId),
      readAssemblyMoveObject(client, SUI_CLOCK_OBJECT_ID),
    ]);
    if (state.topology.revision !== expectedRevision || state.topology.nodeId !== (source ? objectId(source.itemId) : null) ||
        (source && !state.topology.members[source.itemId]) || (destination && state.topology.members[destination.itemId]) ||
        (intent.operationKind && !matchesAdditionalNetworkTopology(deriveId, intent, state.topology, false))) {
      throw new Error("Assembly binding or Network Node membership changed");
    }
    assertType(clock!.type, "0x2::clock::Clock");
    const chainTime = integer(clock!.json.timestamp_ms, "chain clock");
    const requesterCap = await readExactCap(state.structure.capId, state.structure.id, requester.id, assemblyType(kind));
    const endpoint = (node: AssemblySnapshot | null) => node ? {
      node_id: objectId(node.itemId), location_revision: node.chainRelocationRevision ?? 0,
    } : null;
    const change = {
      operation_id: operation, storage_unit_id: state.structure.id, storage_unit_type: assembly.typeId,
      requester: requester.id, requester_wallet: requester.wallet, requester_revision: requester.revision,
      source: endpoint(source), destination: endpoint(destination), binding_revision: expectedRevision,
      location_revision: state.structure.revision, tenant, solar_system_id: assembly.solarSystemId,
    };
    return { ...state, kind, requester, requesterCap, change, chainTime };
  }

  type Context = Awaited<ReturnType<typeof readContext>>;

  async function readNodeOwner(node: Context["nodes"][number]) {
    const [owner, recordedOwner] = await Promise.all([
      readCharacter(node.assembly.ownerId), marker(node.id, "network_node::BindingOwnerKey"),
    ]);
    if (address(recordedOwner, "recorded Network Node owner") !== owner.id) {
      throw new Error(`Network Node ${node.assembly.itemId} belongs to a different Character`);
    }
    const cap = await readExactCap(node.capId, node.id, owner.id, nodeType);
    return { owner, cap };
  }

  async function readFinalized(digest: string) {
    if (!isValidTransactionDigest(digest)) throw new Error("Invalid Network Node binding transaction digest");
    const result = await client.getTransaction({ digest, include: { events: true, transaction: true } });
    if (result.$kind !== "Transaction" || result.Transaction.digest !== digest || result.Transaction.status.success !== true ||
        result.Transaction.checkpoint === null || !/^\d+$/.test(result.Transaction.checkpoint)) {
      throw new Error(`Network Node binding transaction ${digest} has no successful finalized checkpoint`);
    }
    return result.Transaction;
  }

  async function verifiedGrant(context: Context, input: SuiStorageNetworkBindingApproval) {
    const node = context.nodes.find(entry => entry.assembly.itemId === input.nodeItemId);
    if (!node) throw new Error(`Network Node ${input.nodeItemId} is outside the binding operation scope`);
    const finalized = await readFinalized(input.digest);
    const { owner, cap } = await readNodeOwner(node);
    if (address(finalized.transaction.sender, "approval transaction sender") !== owner.wallet) {
      throw new Error(`Network Node ${input.nodeItemId} approval was not signed by its current owner`);
    }
    const changeBytes = NetworkBindingChange.serialize(context.change).toBytes();
    const expectedGrant = input.grantId === undefined ? null : address(input.grantId, "approval grant ID");
    const events = finalized.events.filter(event => event.eventType === `${typeOrigin}::storage_unit::NetworkBindingGrantCreatedEvent` &&
        address(event.sender, "approval event sender") === owner.wallet)
      .map(event => NetworkBindingGrantCreated.parse(event.bcs))
      .filter(event => event.node_id === node.id && event.owner === owner.id && (!expectedGrant || expectedGrant === event.grant_id) &&
        sameBytes(NetworkBindingChange.serialize(event.change).toBytes(), changeBytes));
    if (events.length !== 1) throw new Error(`Network Node ${input.nodeItemId} has no unique finalized approval for the exact binding terms`);
    const event = events[0];
    const [live, trackedRevision] = await Promise.all([
      client.getObject({ objectId: event.grant_id, include: { content: true, previousTransaction: true } }),
      marker(cap.objectId, "access::OwnerCapTransferRevision"),
    ]);
    assertType(live.object.type, grantType);
    const grant = NetworkBindingGrant.parse(live.object.content);
    const expiresAtMs = integer(grant.expires_at_ms, "grant expiry");
    if (live.object.owner.$kind !== "Shared" || live.object.previousTransaction !== input.digest ||
        live.object.objectId !== event.grant_id || grant.id !== event.grant_id || grant.node_id !== node.id || grant.owner !== owner.id ||
        Number(grant.owner_revision) !== owner.revision || grant.owner_cap_id !== cap.objectId ||
        trackedRevision === null || grant.cap_revision !== String(integer(trackedRevision, "cap transfer revision")) ||
        grant.expires_at_ms !== event.expires_at_ms || expiresAtMs <= Math.max(now(), context.chainTime) ||
        !sameBytes(NetworkBindingChange.serialize(grant.change).toBytes(), changeBytes)) {
      throw new Error(`Network Node ${input.nodeItemId} approval is stale or has no live canonical OwnerCap authority`);
    }
    return { node, owner, cap, proof: { nodeItemId: input.nodeItemId, digest: input.digest, grantId: event.grant_id, expiresAtMs } };
  }

  async function verifyGrant(intent: SuiStorageNetworkBindingIntent, approval: SuiStorageNetworkBindingApproval): Promise<FinalizedStorageNetworkBindingApproval> {
    return (await verifiedGrant(await readContext(intent), approval)).proof;
  }

  async function readLiveGrants(intent: SuiStorageNetworkBindingIntent, approvals: SuiStorageNetworkBindingApproval[]) {
    const context = await readContext(intent);
    const checked = await Promise.allSettled(approvals.map(approval => verifiedGrant(context, approval)));
    return checked.flatMap(result => result.status === "fulfilled" ? [result.value.proof] : []);
  }

  async function buildGrantTransaction(intent: SuiStorageNetworkBindingIntent, nodeItemId: string, expiresAtMs: number) {
    const context = await readContext(intent);
    const node = context.nodes.find(value => value.assembly.itemId === nodeItemId);
    if (!node) throw new Error(`Network Node ${nodeItemId} is outside the binding operation scope`);
    if (!Number.isSafeInteger(expiresAtMs) || expiresAtMs <= Math.max(now(), context.chainTime) ||
        expiresAtMs - context.chainTime > MAX_GRANT_DURATION_MS) throw new Error("Network Node binding grant lifetime is invalid");
    const { owner, cap } = await readNodeOwner(node);
    const tx = new Transaction();
    const endpointOption = (snapshot: AssemblySnapshot | null) => tx.moveCall({
      target: snapshot ? "0x1::option::some" : "0x1::option::none",
      typeArguments: [endpointType],
      arguments: snapshot ? [tx.moveCall({ target: target(context.kind, "network_binding_endpoint"),
        arguments: [tx.object(objectId(snapshot.itemId))] })] : [],
    });
    const termArgs = [
      tx.object(context.structure.id), tx.object(context.requester.id), tx.pure.vector("u8", uuidBytes(intent.operationId)),
      endpointOption(intent.source), endpointOption(intent.destination), tx.pure.u64(context.change.solar_system_id),
    ];
    if (intent.operationKind) termArgs.push(tx.pure.bool(intent.operationKind === "attach_additional"));
    const terms = tx.moveCall({ target: target(context.kind, intent.operationKind
      ? "new_additional_network_binding_change" : "new_network_binding_change"), arguments: termArgs });
    tx.moveCall({ target: target(context.kind, "grant_network_binding_change"), arguments: [tx.object(context.structure.id), tx.object(node.id),
      tx.object(owner.id), tx.receivingRef(cap), terms, tx.pure.u64(expiresAtMs), tx.object(SUI_CLOCK_OBJECT_ID)] });
    tx.setSender(owner.wallet);
    return { tx, sender: owner.wallet };
  }

  async function buildBindingTransaction(intent: SuiStorageNetworkBindingIntent, approvals: SuiStorageNetworkBindingApproval[]) {
    const context = await readContext(intent);
    if (approvals.length !== context.nodes.length || new Set(approvals.map(value => value.nodeItemId)).size !== context.nodes.length) {
      throw new Error("The binding change requires finalized approval from every affected Network Node owner");
    }
    const verifiedApprovals = await Promise.all(context.nodes.map(node => {
      const approval = approvals.find(value => value.nodeItemId === node.assembly.itemId);
      if (!approval) throw new Error(`Network Node ${node.assembly.itemId} approval is required`);
      return verifiedGrant(context, approval);
    }));
    const deadlineMs = Math.min(Math.max(now(), context.chainTime) + PROOF_DURATION_MS,
      ...verifiedApprovals.map(approval => approval.proof.expiresAtMs));
    if (deadlineMs <= Math.max(now(), context.chainTime)) throw new Error("Network Node binding approvals have expired");
    const data = [...Buffer.from("evejs:storage-network-binding:v1", "ascii"), ...NetworkBindingChange.serialize(context.change).toBytes()];
    const proofs = await Promise.all(verifiedApprovals.map(({ node }) => createAssemblyLocationProof({
      signer: serverSigner, playerAddress: context.requester.wallet, sourceId: context.structure.id, sourceHash: context.structure.hash,
      targetId: node.id, targetHash: node.hash,
      distance: String(Math.ceil(Math.hypot(node.assembly.position.x - intent.storage.position.x,
        node.assembly.position.y - intent.storage.position.y, node.assembly.position.z - intent.storage.position.z))), data, deadlineMs,
    })));

    const tx = new Transaction();
    tx.setSender(context.requester.wallet);
    const assembly = tx.object(context.structure.id);
    const requester = tx.object(context.requester.id);
    const nodeInputs = verifiedApprovals.map(({ node, owner, cap, proof }, index) => {
      const nodeObject = tx.object(node.id);
      const ownerObject = tx.object(owner.id);
      const authorization = tx.moveCall({ target: target(context.kind, "authorize_network_binding_change"), arguments: [
        tx.object(proof.grantId), assembly, nodeObject, ownerObject, tx.receivingRef(cap),
        tx.pure.vector("u8", proofs[index]), tx.object(signerRegistryId), tx.object(SUI_CLOCK_OBJECT_ID),
      ] });
      return { nodeObject, ownerObject, authorization };
    });
    const capType = assemblyType(context.kind);
    const [cap, receipt] = tx.moveCall({ target: `${packageId}::character::borrow_owner_cap`, typeArguments: [capType],
      arguments: [requester, tx.receivingRef(context.requesterCap)] });
    const args = [assembly, requester, cap, receipt, ...nodeInputs.map(input => input.nodeObject),
      ...nodeInputs.map(input => input.ownerObject), ...nodeInputs.map(input => input.authorization)];
    if (intent.destination && !intent.operationKind) args.push(tx.object(energyConfigId));
    const name = intent.operationKind === "attach_additional" ? "attach_additional_network_node" :
      intent.operationKind === "detach_additional" ? "detach_additional_network_node" :
        intent.source && intent.destination ? "relink_network_node" : intent.destination ? "link_network_node" : "delink_network_node";
    tx.moveCall({ target: target(context.kind, name), arguments: args });
    tx.moveCall({ target: `${packageId}::character::return_owner_cap`, typeArguments: [capType], arguments: [requester, cap, receipt] });
    return { tx, sender: context.requester.wallet, expiresAtMs: deadlineMs };
  }

  async function confirmBinding(intent: SuiStorageNetworkBindingIntent, digest: string): Promise<SuiStorageNetworkTopology> {
    const kind = bindingKind(intent.storage);
    await requireSupported(kind);
    if (intent.operationKind) await requireAdditionalSupported(kind);
    const finalized = await readFinalized(digest);
    const assemblyId = objectId(intent.storage.itemId);
    const requesterId = objectId(String(intent.storage.ownerId));
    const sourceId = intent.source ? objectId(intent.source.itemId) : null;
    const destinationId = intent.destination ? objectId(intent.destination.itemId) : null;
    const receipt = { operation_id: uuidBytes(intent.operationId), storage_unit_id: assemblyId,
      requester: requesterId, source_node_id: sourceId, revision: intent.expectedRevision + 1 };
    const expected = intent.operationKind ? AdditionalNetworkBindingChanged.serialize({ ...receipt,
      additional_node_id: destinationId, attached: intent.operationKind === "attach_additional" }).toBytes()
      : NetworkBindingChanged.serialize({ ...receipt, destination_node_id: destinationId }).toBytes();
    const eventName = intent.operationKind ? "AdditionalNetworkBindingChangedEvent" : "NetworkBindingChangedEvent";
    const sender = address(finalized.transaction.sender, "binding transaction sender");
    if (finalized.events.filter(event => event.eventType === `${typeOrigin}::storage_unit::${eventName}` &&
        address(event.sender, "binding event sender") === sender && sameBytes(event.bcs, expected)).length !== 1) {
      throw new Error("No finalized receipt for the exact assembly binding change");
    }
    const affected = [intent.source, intent.destination].filter((node): node is AssemblySnapshot => node !== null);
    const { topology } = await readTopologyState(intent.storage, affected, kind, Boolean(intent.operationKind));
    const exactMembership = intent.operationKind
      ? matchesAdditionalNetworkTopology(deriveId, intent, topology, true) &&
        topology.members[intent.source!.itemId] === true && topology.members[intent.destination!.itemId] === false
      : (!intent.source || topology.members[intent.source.itemId] === false) &&
        (!intent.destination || topology.members[intent.destination.itemId] === true);
    if (!exactMembership || topology.revision !== receipt.revision || topology.nodeId !== (intent.operationKind ? sourceId : destinationId)) {
      throw new Error("Assembly binding receipt does not match fresh reciprocal chain topology");
    }
    return topology;
  }

  return { supported, additionalSupported, readTopology, buildGrantTransaction, verifyGrant, readLiveGrants, buildBindingTransaction, confirmBinding };
}
