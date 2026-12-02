import assert = require("node:assert/strict");
import { test } from "node:test";
import { bcs } from "@mysten/sui/bcs";
import { ObjectError } from "@mysten/sui/client";
import { Ed25519Keypair } from "@mysten/sui/keypairs/ed25519";
import { normalizeSuiAddress, SUI_CLOCK_OBJECT_ID, toBase58 } from "@mysten/sui/utils";
import { assemblyLocationHash } from "../src/services/frontier/suiAssemblyChain";
import type { AssemblySnapshot } from "../src/services/frontier/suiAssemblySnapshot";
import { createSuiStorageNetworkBinding, type SuiNetworkBindingKind } from "../src/services/frontier/suiStorageNetworkBinding";

const world = {
  packageId: normalizeSuiAddress("0x100"), objectRegistryId: normalizeSuiAddress("0x101"),
  energyConfigId: normalizeSuiAddress("0x102"), serverAddressRegistryId: normalizeSuiAddress("0x103"),
};
const tenant = "dev";
const now = 1_000;
const operationId = "a1e206c6-1234-45cf-9631-151a06d92d31";
const operation = [...Buffer.from(operationId.replaceAll("-", ""), "hex")];
const endpointCodec = bcs.struct("Endpoint", { node_id: bcs.Address, location_revision: bcs.u64() });
const changeCodec = bcs.struct("Change", {
  operation_id: bcs.vector(bcs.u8()), storage_unit_id: bcs.Address, storage_unit_type: bcs.u64(),
  requester: bcs.Address, requester_wallet: bcs.Address, requester_revision: bcs.u64(),
  source: bcs.option(endpointCodec), destination: bcs.option(endpointCodec), binding_revision: bcs.u64(),
  location_revision: bcs.u64(), tenant: bcs.string(), solar_system_id: bcs.u64(),
});
const grantCodec = bcs.struct("Grant", {
  id: bcs.Address, change: changeCodec, node_id: bcs.Address, owner: bcs.Address,
  owner_revision: bcs.u64(), owner_cap_id: bcs.Address, cap_revision: bcs.u64(), expires_at_ms: bcs.u64(),
});
const grantEventCodec = bcs.struct("GrantEvent", {
  grant_id: bcs.Address, change: changeCodec, node_id: bcs.Address, owner: bcs.Address, expires_at_ms: bcs.u64(),
});
const changeEventCodec = bcs.struct("ChangeEvent", {
  operation_id: bcs.vector(bcs.u8()), storage_unit_id: bcs.Address, requester: bcs.Address,
  source_node_id: bcs.option(bcs.Address), destination_node_id: bcs.option(bcs.Address), revision: bcs.u64(),
});
const additionalEventCodec = bcs.struct("AdditionalChangeEvent", {
  operation_id: bcs.vector(bcs.u8()), storage_unit_id: bcs.Address, requester: bcs.Address,
  source_node_id: bcs.Address, additional_node_id: bcs.Address, attached: bcs.bool(), revision: bcs.u64(),
});

function id(value: string | number): string { return normalizeSuiAddress(`0x${Number(value).toString(16)}`); }
function digest(value: number): string { return toBase58(Uint8Array.from({ length: 32 }, () => value)); }
function type(moduleName: string, name: string) { return `${world.packageId}::${moduleName}::${name}`; }

function snapshot(itemId: number, ownerId: number, kind: AssemblySnapshot["kind"], position: number, source?: number): AssemblySnapshot {
  const typeIds = { gate: 88086, turret: 92279, storage_unit: 88082, network_node: 88092, assembly: 87119 };
  return {
    itemId: String(itemId), ownerId, kind, typeId: typeIds[kind],
    name: `Assembly ${itemId}`, status: 1, solarSystemId: 31000100, position: { x: position, y: 0, z: 0 },
    networkNodeId: source ? String(source) : null, destinationGateId: null, gateDistanceMeters: null,
    gateMaxDistanceMeters: null, fuel: { typeId: 0, quantity: 0, unitVolume: "0" },
    fuelCapacity: "1000", burnRateMs: "1000", maxEnergy: "1000", storageCapacity: "1000", inventory: [],
  };
}

function fixture(kind: SuiNetworkBindingKind = "storage_unit", travelTypeOrigin?: string) {
  const storage = snapshot(31, 41, kind === "industry" ? "assembly" : kind, 0, 32);
  const source = snapshot(32, 42, "network_node", 1_000);
  const destination = snapshot(33, 43, "network_node", 80_000);
  const intent = { storage, source, destination, operationId, expectedRevision: 0 };
  const objects = new Map<string, any>();
  const markers = new Map<string, string>();
  const transactions = new Map<string, any>();
  function addObject(objectId: string, objectType: string, json: any = {}, extra: any = {}) {
    const value = { objectId, type: objectType, json, version: "1", digest: digest(8),
      owner: { $kind: "Shared", Shared: { initialSharedVersion: "1" } }, ...extra };
    objects.set(objectId, value);
    return value;
  }
  function setMarker(parentId: string, key: string, value: unknown, origin = world.packageId) {
    const name = `${origin}::${key}`;
    const fieldId = markers.get(`${parentId} ${name}`) ?? id(700 + markers.size);
    markers.set(`${parentId} ${name}`, fieldId);
    addObject(fieldId, `0x2::dynamic_field::Field<${name},u64>`, { value });
  }
  function addAssembly(assembly: AssemblySnapshot) {
    const node = assembly.kind === "network_node";
    const names = { network_node: "NetworkNode", gate: "Gate", turret: "Turret", storage_unit: "StorageUnit", assembly: "Assembly" };
    const objectType = type(assembly.kind, names[assembly.kind]);
    const objectId = id(assembly.itemId);
    const capId = id(Number(assembly.itemId) + 100);
    const owner = id(assembly.ownerId);
    const address = id(assembly.ownerId + 200);
    addObject(owner, type("character", "Character"), { character_address: address, key: { item_id: String(assembly.ownerId), tenant } });
    addObject(capId, type("access", `OwnerCap<${objectType}>`), { authorized_object_id: objectId },
      { owner: { $kind: "ObjectOwner", ObjectOwner: owner } });
    addObject(objectId, objectType, { type_id: String(assembly.typeId), key: { item_id: assembly.itemId, tenant }, owner_cap_id: capId,
      status: { status: { "@variant": "OFFLINE" } }, location: { location_hash: assemblyLocationHash(assembly) },
      ...(node ? { connected_assembly_ids: assembly === source ? [id(storage.itemId)] : [] } : { energy_source_id: id(source.itemId) }),
    });
    if (node) {
      setMarker(objectId, "network_node::BindingOwnerKey", owner);
      setMarker(capId, "access::OwnerCapTransferRevision", "0");
    }
    return { objectId, owner, address, capId };
  }
  const storageIds = addAssembly(storage);
  const sourceIds = addAssembly(source);
  const destinationIds = addAssembly(destination);
  addObject(world.objectRegistryId, type("object_registry", "ObjectRegistry"));
  addObject(world.energyConfigId, type("energy", "EnergyConfig"));
  addObject(world.serverAddressRegistryId, type("access", "ServerAddressRegistry"));
  addObject(SUI_CLOCK_OBJECT_ID, "0x2::clock::Clock", { timestamp_ms: String(now) });
  const terms = {
    operation_id: operation, storage_unit_id: storageIds.objectId, storage_unit_type: storage.typeId,
    requester: storageIds.owner, requester_wallet: storageIds.address, requester_revision: 0,
    source: { node_id: sourceIds.objectId, location_revision: 0 }, destination: { node_id: destinationIds.objectId, location_revision: 0 },
    binding_revision: 0, location_revision: 0, tenant, solar_system_id: storage.solarSystemId,
  };
  const expiresAtMs = now + 100_000;
  function addGrant(node: AssemblySnapshot, nodeIds: ReturnType<typeof addAssembly>, index: number, capId = nodeIds.capId, change = terms) {
    const grantId = id(300 + index);
    const proofDigest = digest(index);
    const grant = { id: grantId, change, node_id: nodeIds.objectId, owner: nodeIds.owner,
      owner_revision: 0, owner_cap_id: capId, cap_revision: 0, expires_at_ms: expiresAtMs };
    addObject(grantId, type("storage_unit", "NetworkBindingGrant"), {},
      { content: grantCodec.serialize(grant).toBytes(), previousTransaction: proofDigest });
    const finalized = { digest: proofDigest, checkpoint: "22", status: { success: true }, transaction: { sender: nodeIds.address },
      events: [{ eventType: type("storage_unit", "NetworkBindingGrantCreatedEvent"), sender: nodeIds.address,
        bcs: grantEventCodec.serialize({ ...grant, grant_id: grantId }).toBytes() }],
    };
    transactions.set(proofDigest, finalized);
    return { nodeItemId: node.itemId, digest: proofDigest, grantId };
  }
  const sourceApproval = addGrant(source, sourceIds, 11);
  const destinationApproval = addGrant(destination, destinationIds, 12);
  const approvals = [sourceApproval, destinationApproval];
  function missing(objectId: string): never {
    throw new ObjectError("notFound", `Missing object ${objectId}`, { objectId, reason: "notFound" });
  }
  const guarded = { storage_unit: true, turret: true, gate: true, industry: true };
  const additionalGuarded = { ...guarded };
  const client = {
    async getMoveFunction() { return { function: { returns: [
      { reference: null, body: { $kind: "datatype", datatype: { typeName: type("storage_unit", "NetworkBindingEndpoint") } } },
    ] } }; },
    async simulateTransaction({ transaction }) {
      const call = transaction.getData().commands[0].MoveCall;
      const module = call.module;
      const key = (module === "assembly" ? "industry" : module) as SuiNetworkBindingKind;
      const additional = call.function === "is_additional_network_binding_supported";
      return { $kind: "Transaction", Transaction: { status: { success: true } },
        commandResults: [
          { returnValues: [{ bcs: Uint8Array.of(Number((additional ? additionalGuarded : guarded)[key])) }] },
          ...(additional ? [] : [{ returnValues: [{ bcs: Uint8Array.of(1) }] }]),
        ] };
    },
    async getObject({ objectId }: { objectId: string }) {
      objectId = normalizeSuiAddress(objectId);
      return { object: objects.get(objectId) ?? missing(objectId) };
    },
    async getDynamicField({ parentId, name }: { parentId: string; name: { type: string } }) {
      return { dynamicField: { fieldId: markers.get(`${parentId} ${name.type}`) ?? missing(parentId) } };
    },
    async getTransaction({ digest: txDigest }: { digest: string }) {
      return { $kind: "Transaction", Transaction: transactions.get(txDigest) ?? missing(txDigest) };
    },
  };
  const messages: Uint8Array[] = [];
  const serverSigner = Ed25519Keypair.fromSecretKey(Uint8Array.from({ length: 32 }, () => 1));
  const signWithIntent = serverSigner.signWithIntent.bind(serverSigner);
  serverSigner.signWithIntent = (...args) => { messages.push(args[0]); return signWithIntent(...args); };
  const service = createSuiStorageNetworkBinding({ client: client as any, world: { ...world, relocation: { travelTypeOrigin } },
    tenant, deriveId: id, serverSigner, now: () => now });
  return { service, intent, objects, transactions, approvals, addGrant, setMarker, destinationIds, storageIds, sourceIds, expiresAtMs,
    terms, messages, signedProofs: () => messages.length,
    disableGuard: (family: SuiNetworkBindingKind = kind) => { guarded[family] = false; },
    disableAdditionalGuard: (family: SuiNetworkBindingKind = kind) => { additionalGuarded[family] = false; },
  };
}

test("storage binding waits for checkpointed approvals from both node owners before signing pair proofs", async () => {
  const { service, intent, approvals, transactions, signedProofs } = fixture();
  await assert.rejects(service.buildBindingTransaction(intent, [approvals[0]]), /every affected Network Node owner/);
  const last = transactions.get(approvals[1].digest);
  last.checkpoint = null;
  await assert.rejects(service.buildBindingTransaction(intent, approvals), /successful finalized checkpoint/);
  assert.equal(signedProofs(), 0);
  last.checkpoint = "22";
  const { tx, sender, expiresAtMs } = await service.buildBindingTransaction(intent, approvals);
  assert.equal(sender, id(intent.storage.ownerId + 200));
  assert.equal(signedProofs(), 2);
  assert.equal(expiresAtMs, now + 60_000);
  assert.deepEqual(tx.getData().commands.map(command => command.MoveCall?.function), [
    "authorize_network_binding_change", "authorize_network_binding_change", "borrow_owner_cap",
    "relink_network_node", "return_owner_cap",
  ]);
});

test("storage binding grant validation rejects a same-target duplicate cap and an outdated transfer revision", async () => {
  const { service, intent, approvals, addGrant, destinationIds, setMarker, expiresAtMs } = fixture();
  const duplicate = addGrant(intent.destination, destinationIds, 13, id(903));
  await assert.rejects(service.verifyGrant(intent, duplicate), /no live canonical OwnerCap authority/);
  assert.deepEqual(await service.verifyGrant(intent, approvals[1]), { ...approvals[1], expiresAtMs });
  setMarker(destinationIds.capId, "access::OwnerCapTransferRevision", "2");
  await assert.rejects(service.verifyGrant(intent, approvals[1]), /no live canonical OwnerCap authority/);
});

test("read-only monitor status returns only grants with finality and live canonical cap authority", async () => {
  const { service, intent, approvals, transactions, objects, signedProofs, expiresAtMs } = fixture();
  transactions.get(approvals[1].digest).checkpoint = null;
  assert.deepEqual(await service.readLiveGrants(intent, approvals), [{ ...approvals[0], expiresAtMs }]);
  transactions.get(approvals[1].digest).checkpoint = "22";
  objects.delete(approvals[0].grantId);
  assert.deepEqual(await service.readLiveGrants(intent, approvals), [{ ...approvals[1], expiresAtMs }]);
  assert.equal(signedProofs(), 0);
});

test("storage binding grant builder uses the node owner's signing account and exact cap", async () => {
  const { service, intent, destinationIds, expiresAtMs } = fixture();
  const { tx, sender } = await service.buildGrantTransaction(intent, intent.destination.itemId, expiresAtMs);
  assert.equal(sender, destinationIds.address);
  const data = tx.getData();
  assert.equal(data.commands.at(-1)?.MoveCall?.function, "grant_network_binding_change");
  assert.ok(data.inputs.some(input => input.Object?.Receiving?.objectId === destinationIds.capId));
});

test("storage binding projection requires the exact receipt and fresh reciprocal memberships", async () => {
  const { service, intent, objects, transactions, setMarker, storageIds, sourceIds, destinationIds } = fixture();
  const txDigest = digest(25);
  transactions.set(txDigest, { digest: txDigest, checkpoint: "23", status: { success: true },
    transaction: { sender: storageIds.address }, events: [{ eventType: type("storage_unit", "NetworkBindingChangedEvent"), sender: storageIds.address,
      bcs: changeEventCodec.serialize({ operation_id: operation, storage_unit_id: storageIds.objectId, requester: storageIds.owner,
        source_node_id: sourceIds.objectId, destination_node_id: destinationIds.objectId, revision: 1 }).toBytes() }],
  });
  await assert.rejects(service.confirmBinding(intent, txDigest), /fresh reciprocal chain topology/);
  objects.get(storageIds.objectId).json.energy_source_id = destinationIds.objectId;
  objects.get(sourceIds.objectId).json.connected_assembly_ids = [];
  objects.get(destinationIds.objectId).json.connected_assembly_ids = [storageIds.objectId];
  setMarker(storageIds.objectId, "storage_unit::NetworkBindingKey", { revision: "1" });
  assert.deepEqual(await service.confirmBinding(intent, txDigest), {
    revision: 1, nodeId: destinationIds.objectId, members: { [intent.source.itemId]: false, [intent.destination.itemId]: true },
  });
});

test("storage binding refuses a World that fails the guarded-origin readiness check", async () => {
  const { service, intent, approvals, disableGuard, signedProofs } = fixture();
  disableGuard();
  assert.equal(await service.supported(), false);
  await assert.rejects(service.buildBindingTransaction(intent, approvals), /guarded base World deployment/);
  assert.equal(signedProofs(), 0);
});

test("additional attachment needs both scoped grants and readback of every retained node and both endpoints", async () => {
  const { service, intent: stock, approvals, terms, addGrant, transactions, setMarker, storageIds, sourceIds, destinationIds } = fixture();
  const retainedId = id(34);
  const childKey = "storage_unit::AdditionalNetworkBindingKey";
  const memberKey = "network_node::AdditionalNetworkBindingKey";
  const primaryKey = "network_node::AdditionalNetworkBindingSourceKey";
  const intent = { ...stock, operationKind: "attach_additional" as const, additionalNodeIds: ["34"] };
  setMarker(storageIds.objectId, childKey, [retainedId]);
  setMarker(sourceIds.objectId, primaryKey, [storageIds.objectId]);
  const scopedTerms = { ...terms, operation_id: [...operation, 1] };
  const sourceGrant = addGrant(stock.source, sourceIds, 15, sourceIds.capId, scopedTerms);
  const destinationGrant = addGrant(stock.destination, destinationIds, 16, destinationIds.capId, scopedTerms);
  await assert.rejects(service.verifyGrant(intent, approvals[0]), /exact binding terms/);
  await assert.rejects(service.verifyGrant(stock, sourceGrant), /exact binding terms/);
  await assert.rejects(service.buildBindingTransaction(intent, [destinationGrant]), /every affected Network Node owner/);
  const grant = await service.buildGrantTransaction(intent, intent.destination.itemId, now + 50_000);
  assert.equal(grant.tx.getData().commands.at(-2).MoveCall.function, "new_additional_network_binding_change");
  const { tx } = await service.buildBindingTransaction(intent, [sourceGrant, destinationGrant]);
  const commit = tx.getData().commands.at(-2).MoveCall;
  assert.equal(commit.function, "attach_additional_network_node");
  assert.equal(commit.arguments.length, 10);
  const txDigest = digest(29);
  transactions.set(txDigest, { digest: txDigest, checkpoint: "23", status: { success: true },
    transaction: { sender: storageIds.address }, events: [{ eventType: type("storage_unit", "AdditionalNetworkBindingChangedEvent"),
      sender: storageIds.address, bcs: additionalEventCodec.serialize({ operation_id: operation, storage_unit_id: storageIds.objectId,
        requester: storageIds.owner, source_node_id: sourceIds.objectId, additional_node_id: destinationIds.objectId,
        attached: true, revision: 1 }).toBytes() }],
  });
  setMarker(storageIds.objectId, "storage_unit::NetworkBindingKey", { revision: "1" });
  setMarker(storageIds.objectId, childKey, [destinationIds.objectId, retainedId]);
  await assert.rejects(service.confirmBinding(intent, txDigest), /fresh reciprocal chain topology/);
  setMarker(destinationIds.objectId, memberKey, [storageIds.objectId]);
  const topology = await service.confirmBinding(intent, txDigest);
  assert.equal(topology.nodeId, sourceIds.objectId);
  assert.deepEqual(topology.members, { 32: true, 33: false });
  assert.deepEqual(topology.additionalNodeIds, [destinationIds.objectId, retainedId]);
  setMarker(storageIds.objectId, childKey, [destinationIds.objectId]);
  await assert.rejects(service.confirmBinding(intent, txDigest), /fresh reciprocal chain topology/);
});

test("additional readiness requires the specific family guard as well as its stock guard", async () => {
  const { service, intent: stock, disableAdditionalGuard, disableGuard, signedProofs } = fixture("gate");
  disableAdditionalGuard("gate");
  disableGuard("industry");
  assert.equal(await service.additionalSupported(), true);
  assert.equal(await service.additionalSupported("turret"), true);
  assert.equal(await service.supported("gate"), true);
  assert.equal(await service.additionalSupported("gate"), false);
  assert.equal(await service.additionalSupported("industry"), false);
  const intent = { ...stock, operationKind: "attach_additional" as const, additionalNodeIds: [] };
  await assert.rejects(service.buildBindingTransaction(intent, []), /Smart Gate additional Network Node binding requires/);
  await assert.rejects(service.readTopology({ ...stock.storage, isCatapult: true }, [], true), /does not support/);
  assert.equal(signedProofs(), 0);
});

for (const [kind, module, typeName] of [["turret", "turret", "Turret"], ["gate", "gate", "Gate"],
    ["industry", "assembly", "Assembly"]] as const) {
  test(`${kind} supplemental attach and detach use family authority and retain the primary power membership`, async () => {
    const { service, intent: stock, terms, addGrant, transactions, setMarker, storageIds, sourceIds, destinationIds } = fixture(kind);
    const childKey = "storage_unit::AdditionalNetworkBindingKey";
    const memberKey = "network_node::AdditionalNetworkBindingKey";
    const primaryKey = "network_node::AdditionalNetworkBindingSourceKey";
    const otherOperationId = "a1e206c6-1234-45cf-9631-151a06d92d32";
    for (const attaching of [true, false]) {
      const tag = attaching ? 1 : 2;
      const expectedRevision = attaching ? 0 : 1;
      const operationId = attaching ? stock.operationId : otherOperationId;
      const operationBytes = [...Buffer.from(operationId.replaceAll("-", ""), "hex")];
      const intent = { ...stock, operationId, expectedRevision,
        operationKind: attaching ? "attach_additional" as const : "detach_additional" as const,
        additionalNodeIds: attaching ? [] : [stock.destination.itemId],
      };
      const scopedTerms = { ...terms, operation_id: [...operationBytes, tag], binding_revision: expectedRevision };
      const sourceGrant = addGrant(stock.source, sourceIds, 15 + tag, sourceIds.capId, scopedTerms);
      const destinationGrant = addGrant(stock.destination, destinationIds, 20 + tag, destinationIds.capId, scopedTerms);
      await assert.rejects(service.buildBindingTransaction(intent, [sourceGrant]), /every affected Network Node owner/);
      const grant = await service.buildGrantTransaction(intent, intent.destination.itemId, now + 50_000);
      assert.equal(grant.tx.getData().commands.at(-2).MoveCall.module, module);
      assert.equal(grant.tx.getData().commands.at(-2).MoveCall.function, "new_additional_network_binding_change");
      const { tx } = await service.buildBindingTransaction(intent, [sourceGrant, destinationGrant]);
      const commands = tx.getData().commands.map(command => command.MoveCall);
      assert.deepEqual(commands.map(command => command.module), [module, module, "character", module, "character"]);
      assert.deepEqual(commands[2].typeArguments, [type(module, typeName)]);
      assert.equal(commands[3].function, `${attaching ? "attach" : "detach"}_additional_network_node`);
      assert.equal(commands[3].arguments.length, 10);

      const revision = expectedRevision + 1;
      const txDigest = digest(30 + tag);
      transactions.set(txDigest, { digest: txDigest, checkpoint: "23", status: { success: true },
        transaction: { sender: storageIds.address }, events: [{ eventType: type("storage_unit", "AdditionalNetworkBindingChangedEvent"),
          sender: storageIds.address, bcs: additionalEventCodec.serialize({ operation_id: operationBytes,
            storage_unit_id: storageIds.objectId, requester: storageIds.owner, source_node_id: sourceIds.objectId,
            additional_node_id: destinationIds.objectId, attached: attaching, revision }).toBytes() }],
      });
      setMarker(storageIds.objectId, `${module}::NetworkBindingKey`, { revision });
      setMarker(storageIds.objectId, childKey, attaching ? [destinationIds.objectId] : []);
      setMarker(sourceIds.objectId, primaryKey, attaching ? [storageIds.objectId] : []);
      await assert.rejects(service.confirmBinding(intent, txDigest), /fresh reciprocal chain topology/);
      setMarker(destinationIds.objectId, memberKey, attaching ? [storageIds.objectId] : []);
      const topology = await service.confirmBinding(intent, txDigest);
      assert.equal(topology.revision, revision);
      assert.equal(topology.nodeId, sourceIds.objectId);
      assert.deepEqual(topology.members, { 32: true, 33: false });
      assert.deepEqual(topology.additionalNodeIds, attaching ? [destinationIds.objectId] : []);
    }
  });
}

test("turret binding waits for both finalized exact-cap approvals and uses the Turret ABI", async () => {
  const { service, intent, approvals, addGrant, destinationIds, transactions, messages, expiresAtMs } = fixture("turret");
  await assert.rejects(service.buildBindingTransaction(intent, [approvals[0]]), /every affected Network Node owner/);
  const last = transactions.get(approvals[1].digest);
  last.checkpoint = null;
  await assert.rejects(service.buildBindingTransaction(intent, approvals), /successful finalized checkpoint/);
  last.checkpoint = "22";
  const duplicate = addGrant(intent.destination, destinationIds, 13, id(903));
  await assert.rejects(service.buildBindingTransaction(intent, [approvals[0], duplicate]), /no live canonical OwnerCap authority/);
  assert.equal(messages.length, 0);

  const grant = await service.buildGrantTransaction(intent, intent.destination.itemId, expiresAtMs);
  assert.equal(grant.sender, destinationIds.address);
  const grantCommands = grant.tx.getData().commands.map(command => command.MoveCall);
  assert.deepEqual(grantCommands.filter(call => call?.module === "turret").map(call => call?.function), [
    "network_binding_endpoint", "network_binding_endpoint", "new_network_binding_change", "grant_network_binding_change",
  ]);
  const { tx } = await service.buildBindingTransaction(intent, approvals);
  const commands = tx.getData().commands.map(command => command.MoveCall);
  assert.deepEqual(commands.map(call => `${call?.module}::${call?.function}`), [
    "turret::authorize_network_binding_change", "turret::authorize_network_binding_change", "character::borrow_owner_cap",
    "turret::relink_network_node", "character::return_owner_cap",
  ]);
  assert.deepEqual(commands[2]?.typeArguments, [type("turret", "Turret")]);
  assert.deepEqual(commands[4]?.typeArguments, [type("turret", "Turret")]);
  assert.equal(messages.length, 2);
  assert.ok(messages.every(message => Buffer.from(message).includes("evejs:storage-network-binding:v1")));
});

test("turret delink confirms the shared event and the Turret revision marker with a null binding", async () => {
  const { service, intent, objects, transactions, setMarker, storageIds, sourceIds, addGrant, terms } = fixture("turret");
  const delink = { ...intent, destination: null };
  const approval = addGrant(intent.source, sourceIds, 14, sourceIds.capId, { ...terms, destination: null });
  const { tx } = await service.buildBindingTransaction(delink, [approval]);
  assert.ok(tx.getData().commands.some(command => command.MoveCall?.module === "turret" && command.MoveCall.function === "delink_network_node"));

  const txDigest = digest(25);
  transactions.set(txDigest, { digest: txDigest, checkpoint: "23", status: { success: true },
    transaction: { sender: storageIds.address }, events: [{ eventType: type("storage_unit", "NetworkBindingChangedEvent"), sender: storageIds.address,
      bcs: changeEventCodec.serialize({ operation_id: operation, storage_unit_id: storageIds.objectId, requester: storageIds.owner,
        source_node_id: sourceIds.objectId, destination_node_id: null, revision: 1 }).toBytes() }],
  });
  objects.get(storageIds.objectId).json.energy_source_id = null;
  objects.get(sourceIds.objectId).json.connected_assembly_ids = [];
  setMarker(storageIds.objectId, "storage_unit::NetworkBindingKey", { revision: "1" });
  await assert.rejects(service.confirmBinding(delink, txDigest), /fresh reciprocal chain topology/);
  setMarker(storageIds.objectId, "turret::NetworkBindingKey", { revision: "1" });
  assert.deepEqual(await service.confirmBinding(delink, txDigest), {
    revision: 1, nodeId: null, members: { [intent.source.itemId]: false },
  });
});

test("relinking a detached turret prepares one authorization for the intended destination owner", async () => {
  const { service, intent, objects, setMarker, storageIds, sourceIds, destinationIds, addGrant, terms, signedProofs } = fixture("turret");
  objects.get(storageIds.objectId).json.energy_source_id = null;
  objects.get(sourceIds.objectId).json.connected_assembly_ids = [];
  setMarker(storageIds.objectId, "turret::NetworkBindingKey", { revision: "1" });
  const link = { ...intent, storage: { ...intent.storage, networkNodeId: null }, source: null, expectedRevision: 1 };
  const approval = addGrant(intent.destination, destinationIds, 14, destinationIds.capId,
    { ...terms, source: null, binding_revision: 1 });
  await assert.rejects(service.buildBindingTransaction(link, []), /every affected Network Node owner/);
  assert.equal(signedProofs(), 0);
  const { tx } = await service.buildBindingTransaction(link, [approval]);
  assert.deepEqual(tx.getData().commands.map(command => command.MoveCall?.function), [
    "authorize_network_binding_change", "borrow_owner_cap", "link_network_node", "return_owner_cap",
  ]);
  assert.equal(tx.getData().commands[2].MoveCall?.module, "turret");
  assert.equal(signedProofs(), 1);
});

test("Storage Unit readiness cannot enable binding for a Turret lacking a guarded origin", async () => {
  const { service, intent, approvals, disableGuard, signedProofs } = fixture("turret");
  disableGuard("turret");
  assert.equal(await service.supported(), true);
  assert.equal(await service.supported("turret"), false);
  await assert.rejects(service.buildBindingTransaction(intent, approvals), /Smart Turret network binding requires the guarded base World/);
  assert.equal(signedProofs(), 0);
});

test("gate binding uses the gate ABI and requires both exact finalized approvals at the current travel revision", async () => {
  const travelOrigin = id(657);
  const { service, intent, objects, transactions, approvals, addGrant, setMarker, sourceIds, destinationIds, storageIds,
    terms, signedProofs, expiresAtMs } = fixture("gate", travelOrigin);
  const currentIntent = { ...intent, storage: { ...intent.storage, chainRelocationRevision: 2, destinationGateId: "77" } };
  const gate = objects.get(storageIds.objectId).json;
  gate.status.status["@variant"] = "NULL";
  gate.location.location_hash = assemblyLocationHash(currentIntent.storage);
  gate.linked_gate_id = id(77);
  setMarker(storageIds.objectId, "gate::TravelRelocationKey", { released: false, revision: "2" }, travelOrigin);
  setMarker(storageIds.objectId, "gate::TravelStatusKey", { status: { "@variant": "OFFLINE" } }, travelOrigin);
  const currentTerms = { ...terms, location_revision: 2 };
  const sourceApproval = addGrant(intent.source, sourceIds, 14, sourceIds.capId, currentTerms);
  const destApproval = addGrant(intent.destination, destinationIds, 15, destinationIds.capId, currentTerms);
  const wrongCap = addGrant(intent.destination, destinationIds, 16, id(903), currentTerms);
  await assert.rejects(service.buildBindingTransaction(currentIntent, [sourceApproval]), /each|every affected Network Node owner/);
  await assert.rejects(service.buildBindingTransaction(currentIntent, approvals), /exact binding terms/);
  await assert.rejects(service.buildBindingTransaction(currentIntent, [sourceApproval, wrongCap]), /no live canonical OwnerCap authority/);
  const finalized = transactions.get(destApproval.digest);
  finalized.checkpoint = null;
  await assert.rejects(service.buildBindingTransaction(currentIntent, [sourceApproval, destApproval]), /successful finalized checkpoint/);
  assert.equal(signedProofs(), 0);
  finalized.checkpoint = "23";

  const grant = await service.buildGrantTransaction(currentIntent, intent.destination.itemId, expiresAtMs);
  assert.equal(grant.sender, destinationIds.address);
  assert.equal(grant.tx.getData().commands.at(-1).MoveCall?.module, "gate");
  const { tx } = await service.buildBindingTransaction(currentIntent, [sourceApproval, destApproval]);
  const calls = tx.getData().commands.map(command => command.MoveCall);
  assert.deepEqual(calls.map(call => `${call?.module}::${call?.function}`), [
    "gate::authorize_network_binding_change", "gate::authorize_network_binding_change", "character::borrow_owner_cap",
    "gate::relink_network_node", "character::return_owner_cap",
  ]);
  assert.deepEqual(calls[2]?.typeArguments, [type("gate", "Gate")]);
  assert.equal(signedProofs(), 2);
});

test("gate binding refuses release in progress and mismatched travel status", async () => {
  const { service, intent, objects, setMarker, storageIds } = fixture("gate");
  const moved = { ...intent.storage, chainRelocationRevision: 1 };
  const gate = objects.get(storageIds.objectId).json;
  gate.status.status["@variant"] = "NULL";
  setMarker(storageIds.objectId, "gate::TravelRelocationKey", { released: true, revision: "1" });
  await assert.rejects(service.readTopology(moved, [intent.source]), /inconsistent travel relocation state/);
  setMarker(storageIds.objectId, "gate::TravelStatusKey", { status: { "@variant": "NULL" } });
  await assert.rejects(service.readTopology(moved, [intent.source]), /not anchored in the required state/);
  const catapult = { ...intent.storage, typeId: 95627 };
  await assert.rejects(service.readTopology(catapult, [intent.source]), /does not support Network Node binding/);
});

test("gate delink reads the gate power binding revision without changing its travel partner", async () => {
  const { service, intent, objects, transactions, setMarker, storageIds, sourceIds, addGrant, terms } = fixture("gate");
  const delink = { ...intent, destination: null };
  const approval = addGrant(intent.source, sourceIds, 14, sourceIds.capId, { ...terms, destination: null });
  const { tx } = await service.buildBindingTransaction(delink, [approval]);
  assert.ok(tx.getData().commands.some(command => command.MoveCall?.module === "gate" && command.MoveCall.function === "delink_network_node"));

  const txDigest = digest(29);
  transactions.set(txDigest, { digest: txDigest, checkpoint: "27", status: { success: true },
    transaction: { sender: storageIds.address }, events: [{ eventType: type("storage_unit", "NetworkBindingChangedEvent"), sender: storageIds.address,
      bcs: changeEventCodec.serialize({ operation_id: operation, storage_unit_id: storageIds.objectId, requester: storageIds.owner,
        source_node_id: sourceIds.objectId, destination_node_id: null, revision: 1 }).toBytes() }],
  });
  const gate = objects.get(storageIds.objectId).json;
  gate.energy_source_id = null;
  gate.linked_gate_id = id(77);
  objects.get(sourceIds.objectId).json.connected_assembly_ids = [];
  setMarker(storageIds.objectId, "gate::NetworkBindingKey", { revision: "1" });
  assert.deepEqual(await service.confirmBinding(delink, txDigest), {
    revision: 1, nodeId: null, members: { [intent.source.itemId]: false },
  });
  assert.equal(gate.linked_gate_id, id(77));
});

test("industry waits for both exact finalized Network Node caps and builds only base Assembly binding calls", async () => {
  const { service, intent, approvals, transactions, addGrant, setMarker, objects, storageIds, sourceIds, destinationIds,
    terms, expiresAtMs, signedProofs } = fixture("industry");
  const relocated = { ...intent, storage: { ...intent.storage, chainRelocationRevision: 2 } };
  objects.get(storageIds.objectId).json.location.location_hash = assemblyLocationHash(relocated.storage);
  setMarker(storageIds.objectId, "location::RelocationKey", { released: false, revision: "2" });
  const liveTerms = { ...terms, location_revision: 2 };
  const source = addGrant(intent.source, sourceIds, 14, sourceIds.capId, liveTerms);
  const destination = addGrant(intent.destination, destinationIds, 15, destinationIds.capId, liveTerms);
  const duplicate = addGrant(intent.destination, destinationIds, 16, id(903), liveTerms);
  await assert.rejects(service.buildBindingTransaction(relocated, [source]), /every affected Network Node owner/);
  await assert.rejects(service.buildBindingTransaction(relocated, approvals), /exact binding terms/);
  await assert.rejects(service.buildBindingTransaction(relocated, [source, duplicate]), /no live canonical OwnerCap authority/);
  const pending = transactions.get(destination.digest);
  pending.checkpoint = null;
  await assert.rejects(service.buildBindingTransaction(relocated, [source, destination]), /successful finalized checkpoint/);
  assert.equal(signedProofs(), 0);
  pending.checkpoint = "23";

  const grant = await service.buildGrantTransaction(relocated, intent.destination.itemId, expiresAtMs);
  assert.equal(grant.sender, destinationIds.address);
  assert.equal(grant.tx.getData().commands.at(-1).MoveCall?.module, "assembly");
  const { tx } = await service.buildBindingTransaction(relocated, [source, destination]);
  const calls = tx.getData().commands.map(command => command.MoveCall);
  assert.deepEqual(calls.map(call => `${call?.module}::${call?.function}`), [
    "assembly::authorize_network_binding_change", "assembly::authorize_network_binding_change", "character::borrow_owner_cap",
    "assembly::relink_network_node", "character::return_owner_cap",
  ]);
  assert.deepEqual(calls[2]?.typeArguments, [type("assembly", "Assembly")]);
  assert.deepEqual(calls[4]?.typeArguments, [type("assembly", "Assembly")]);
  assert.equal(signedProofs(), 2);
});

test("industry delink confirms against the native Assembly power revision key", async () => {
  const { service, intent, objects, transactions, setMarker, storageIds, sourceIds, addGrant, terms } = fixture("industry");
  const delink = { ...intent, destination: null };
  const approval = addGrant(intent.source, sourceIds, 14, sourceIds.capId, { ...terms, destination: null });
  const { tx } = await service.buildBindingTransaction(delink, [approval]);
  assert.ok(tx.getData().commands.some(command => command.MoveCall?.module === "assembly" && command.MoveCall.function === "delink_network_node"));

  const txDigest = digest(29);
  transactions.set(txDigest, { digest: txDigest, checkpoint: "27", status: { success: true },
    transaction: { sender: storageIds.address }, events: [{ eventType: type("storage_unit", "NetworkBindingChangedEvent"), sender: storageIds.address,
      bcs: changeEventCodec.serialize({ operation_id: operation, storage_unit_id: storageIds.objectId, requester: storageIds.owner,
        source_node_id: sourceIds.objectId, destination_node_id: null, revision: 1 }).toBytes() }],
  });
  objects.get(storageIds.objectId).json.energy_source_id = null;
  objects.get(sourceIds.objectId).json.connected_assembly_ids = [];
  setMarker(storageIds.objectId, "storage_unit::NetworkBindingKey", { revision: "1" });
  await assert.rejects(service.confirmBinding(delink, txDigest), /fresh reciprocal chain topology/);
  setMarker(storageIds.objectId, "assembly::NetworkBindingKey", { revision: "1" });
  assert.deepEqual(await service.confirmBinding(delink, txDigest), {
    revision: 1, nodeId: null, members: { [intent.source.itemId]: false },
  });
});

test("industry reserves binding for authored facilities with independently guarded World support", async () => {
  const { service, intent, approvals, disableGuard, signedProofs } = fixture("industry");
  const otherAssembly = { ...intent, storage: { ...intent.storage, typeId: 90184 } };
  await assert.rejects(service.buildBindingTransaction(otherAssembly, approvals), /does not support Network Node binding/);
  disableGuard("industry");
  assert.equal(await service.supported(), true);
  assert.equal(await service.supported("industry"), false);
  await assert.rejects(service.buildBindingTransaction(intent, approvals), /Smart Industry network binding requires the guarded base World/);
  assert.equal(signedProofs(), 0);
});
