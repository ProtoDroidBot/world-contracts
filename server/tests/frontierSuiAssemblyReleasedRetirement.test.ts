import assert = require("node:assert/strict");
import { createHash } from "node:crypto";
import test = require("node:test");
import { bcs } from "@mysten/sui/bcs";
import { ObjectError } from "@mysten/sui/client";
import { deriveDynamicFieldID, normalizeSuiAddress } from "@mysten/sui/utils";
import { createSuiAssemblyChain, type SuiAssemblyWorld } from "../src/services/frontier/suiAssemblyChain";
import type { AssemblySnapshot } from "../src/services/frontier/suiAssemblySnapshot";
import { createAssemblyGrpcFixture } from "./suiAssemblyGrpcFixture";

const address = (value: number | string) => normalizeSuiAddress(`0x${BigInt(value).toString(16)}`);
const world: SuiAssemblyWorld = {
  packageId: address(80), objectRegistryId: address(81), adminAclId: address(82),
  energyConfigId: address(83), fuelConfigId: address(84), locationRegistryId: address(85),
  relocation: { packageId: address(86), typeOrigin: address(87), travelTypeOrigin: address(88) },
};
const retirementPackage = address(89);
const assemblyID = address(50001);
const nodeID = address(50002);
const linkedGateID = address(50003);
const capID = address(50004);
const characterID = address(140001);
const guestID = address(140002);
const terminalID = address(90001);
const relocationID = address(90002);
const travelStatusID = address(90003);
const bindingID = address(90004);
const revision = 3;
const releasedHash = createHash("sha256").update("evejs:assembly-transit:v1")
  .update(Buffer.from(assemblyID.slice(2), "hex")).update(bcs.u64().serialize(revision).toBytes()).digest("base64");
const retirementKey = bcs.vector(bcs.u8()).serialize([
  ...Buffer.from("evejs:assembly-retirement:v1"), ...Buffer.from(assemblyID.slice(2), "hex"),
]).toBytes();
const kinds = { assembly: "Assembly", gate: "Gate", network_node: "NetworkNode", storage_unit: "StorageUnit", turret: "Turret" };

function fixture(kind: AssemblySnapshot["kind"], { linked = false, detached = false } = {}) {
  const snapshot: AssemblySnapshot = {
    itemId: "50001", typeId: 88092, ownerId: 140001, name: "Retired hull", kind, status: 1,
    solarSystemId: 30002479, position: { x: 0, y: 0, z: 0 },
    networkNodeId: kind === "network_node" || detached ? null : "50002", destinationGateId: null,
    gateDistanceMeters: null, gateMaxDistanceMeters: null,
    fuel: { typeId: 0, quantity: 0, unitVolume: "0" }, fuelCapacity: "100", burnRateMs: "1000",
    maxEnergy: "500", storageCapacity: "1000", inventory: [],
    ...(detached ? { networkBindingRevision: 1 } : {}),
  };
  const fields = {
    key: { id: snapshot.itemId, tenant: "dev" }, type_id: String(snapshot.typeId),
    owner_cap_id: capID, status: { status: { variant: "NULL" } }, location: { location_hash: releasedHash },
    energy_source_id: { vec: snapshot.networkNodeId ? [nodeID] : [] },
    linked_gate_id: { vec: linked ? [linkedGateID] : [] }, extension: { vec: [] }, inventory_keys: [capID, guestID],
    fuel: { max_capacity: snapshot.fuelCapacity, burn_rate_in_ms: snapshot.burnRateMs, quantity: "0", is_burning: false },
    energy_source: { max_energy_production: snapshot.maxEnergy, current_energy_production: "0", total_reserved_energy: "0" },
    connected_assembly_ids: [] as string[],
  };
  const linkedFields = { owner_cap_id: address(50100), status: { status: { variant: "OFFLINE" } },
    location: { location_hash: Buffer.alloc(32).toString("base64") }, linked_gate_id: { vec: [assemblyID] } };
  const nodeFields = { owner_cap_id: address(50101), status: { status: { variant: "NULL" } },
    location: { location_hash: Buffer.alloc(32).toString("base64") }, connected_assembly_ids: [assemblyID],
    fuel: { is_burning: false }, energy_source: { current_energy_production: "0", total_reserved_energy: "0" },
  };
  const cap = { owner: { AddressOwner: characterID }, content: { fields: { authorized_object_id: assemblyID } } };
  const inventory = { max_capacity: snapshot.storageCapacity, used_capacity: "0", items: { contents: [] as unknown[] } };
  const guestInventory = { ...inventory, items: { contents: [] as unknown[] } };
  const executed: Array<{ label: string; tx: ReturnType<import("@mysten/sui/transactions").Transaction["getData"]>; gasPayerOwnerID?: number }> = [];
  let terminal: number | null = null;
  let destroyed = true;
  let exists = true;
  let claimed = true;
  let confirm = true;
  let markerRevision = revision;
  let loseResponse = false;
  let invalidateBeforeSubmit = false;
  const claimedID = deriveDynamicFieldID(world.objectRegistryId, "0x2::derived_object::Claimed",
    bcs.Address.serialize(assemblyID).toBytes());
  const moveObject = (objKind: AssemblySnapshot["kind"], fields) => ({
    data: { type: `${world.packageId}::${objKind}::${kinds[objKind]}`, content: { fields } },
  });
  const missing = { error: { code: "notExists" } };
  const baseClient = createAssemblyGrpcFixture({
    async objectRecord({ id }) {
      if (id === assemblyID) return exists ? moveObject(kind, fields) : missing;
      if (id === nodeID) return moveObject("network_node", nodeFields);
      if (id === linkedGateID) return moveObject("gate", linkedFields);
      if (id === capID) return { data: cap };
      if (id === claimedID && claimed) return { data: { content: { fields: { value: true } } } };
      if (id === terminalID && terminal !== null) return { data: { content: { fields: { value: String(terminal) } } } };
      if (id === relocationID) return { data: { content: { fields: { value: { revision: String(markerRevision), released: true } } } } };
      if (id === travelStatusID) return { data: { content: { fields: { value: { status: { variant: "NULL" } } } } } };
      if (id === bindingID) return { data: { content: { fields: { value: { revision: "1" } } } } };
      return missing;
    },
    async dynamicRecord({ parentId, name }) {
      assert.equal(parentId, assemblyID);
      assert.equal(name.type, "0x2::object::ID");
      assert.ok([capID, guestID].includes(name.value));
      return { data: { content: { fields: { value: name.value === capID ? inventory : guestInventory } } } };
    },
  });
  const client = {
    ...baseClient,
    async getDynamicField(input) {
      if (input.name.type === "0x2::object::ID") return baseClient.getDynamicField(input);
      if (input.name.type === "vector<u8>") {
        assert.equal(input.parentId, world.locationRegistryId);
        assert.deepEqual(input.name.bcs, retirementKey);
        if (terminal === null) throw new ObjectError("notExists", "Retirement marker is missing", { objectId: terminalID, reason: "notFound" });
        return { dynamicField: { fieldId: terminalID } };
      }
      assert.equal(input.parentId, assemblyID);
      assert.deepEqual(input.name.bcs, Uint8Array.of(0));
      if (input.name.type === `${world.relocation.travelTypeOrigin}::gate::TravelStatusKey`) {
        return { dynamicField: { fieldId: travelStatusID } };
      }
      if (detached && input.name.type === `${world.packageId}::${kind}::NetworkBindingKey`) {
        return { dynamicField: { fieldId: bindingID } };
      }
      assert.equal(input.name.type, kind === "gate" ? `${world.relocation.travelTypeOrigin}::gate::TravelRelocationKey`
        : `${world.relocation.typeOrigin}::location::RelocationKey`);
      return { dynamicField: { fieldId: relocationID } };
    },
  };
  const chain = createSuiAssemblyChain({ client: client as any, world, tenant: "dev", deriveId: address,
    async execute(label, tx, ownerID, assertStillDestroyed, gasPayerOwnerID) {
      assert.equal(ownerID, undefined, "released retirement uses the admin execution path");
      if (invalidateBeforeSubmit) destroyed = false;
      assertStillDestroyed();
      executed.push({ label, tx: tx.getData(), gasPayerOwnerID });
      if (confirm) {
        exists = false;
        terminal = revision;
      }
      if (loseResponse) throw new Error("lost released retirement response");
    },
  });
  return { snapshot, fields, linkedFields, cap, guestInventory, executed, nodeFields,
    retire: (expected = revision, callPackage = retirementPackage) => chain.retireReleasedAssembly(snapshot, expected, callPackage,
      () => { assert.equal(destroyed, true, "local root is still destroyed"); }),
    setMarkerRevision: (value: number) => { markerRevision = value; },
    setNeverCreated: () => { exists = false; claimed = false; },
    setUnknownDeletion: () => { exists = false; },
    setUnconfirmed: () => { confirm = false; },
    setLostResponse: () => { loseResponse = true; },
    setInvalidated: () => { invalidateBeforeSubmit = true; },
  };
}

function assertRetirementCall(f: ReturnType<typeof fixture>, kind: AssemblySnapshot["kind"], bound: boolean, linked = false) {
  assert.equal(f.executed.length, 1);
  const { label, tx, gasPayerOwnerID } = f.executed[0];
  assert.equal(label, `assembly:${f.snapshot.itemId}:retire-released:${revision}`);
  assert.equal(gasPayerOwnerID, f.snapshot.ownerId);
  assert.equal(tx.commands.length, linked ? 2 : 1);
  function input(arg) {
    assert.equal(arg.$kind, "Input");
    return tx.inputs[arg.Input];
  }
  if (linked) {
    const unlink = tx.commands[0].MoveCall;
    assert.deepEqual([unlink.package, unlink.module, unlink.function], [retirementPackage, "gate", "unlink_gates_by_admin"]);
    assert.deepEqual(unlink.arguments.map(arg => input(arg).UnresolvedObject.objectId), [assemblyID, linkedGateID, world.adminAclId]);
  }
  const call = tx.commands.at(-1).MoveCall;
  assert.deepEqual([call.package, call.module, call.function],
    [retirementPackage, kind, bound ? "retire_released_with_node" : "retire_released"]);
  assert.deepEqual(call.arguments.slice(0, -1).map(arg => input(arg).UnresolvedObject.objectId),
    [assemblyID, ...(bound ? [nodeID] : []), world.locationRegistryId, world.adminAclId]);
  assert.equal(bcs.u64().fromBase64(input(call.arguments.at(-1)).Pure.bytes), String(revision));
}

test("released bound hulls use only the retirement package and verify the durable marker before acknowledging", async () => {
  for (const kind of ["assembly", "storage_unit", "turret"] as const) {
    const f = fixture(kind);
    assert.equal(await f.retire(), "retired");
    assertRetirementCall(f, kind, true);
    assert.equal(await f.retire(), "retired");
    assert.equal(f.executed.length, 1);
  }
});

test("a verified detached hull no longer needs a Network Node to retire", async () => {
  const f = fixture("turret", { detached: true });
  assert.equal(await f.retire(), "retired");
  assertRetirementCall(f, "turret", false);
});

test("released Gate retirement clears a reciprocal link in the same sponsored transaction", async () => {
  const f = fixture("gate", { linked: true });
  assert.equal(await f.retire(), "retired");
  assertRetirementCall(f, "gate", true, true);
  const broken = fixture("gate", { linked: true });
  broken.linkedFields.linked_gate_id = { vec: [guestID] };
  await assert.rejects(broken.retire(), { code: "CHAIN_ASSEMBLY_RETIREMENT_BLOCKED" });
  assert.deepEqual(broken.executed, []);
});

test("retirement keeps custody if any guest storage, fuel, energy or dependents remain", async () => {
  const storage = fixture("storage_unit");
  storage.guestInventory.items.contents.push({ key: "17", value: "1" });
  await assert.rejects(storage.retire(), { code: "CHAIN_ASSEMBLY_RETIREMENT_BLOCKED" });
  assert.deepEqual(storage.executed, []);
  const turret = fixture("turret");
  turret.fields.extension.vec.push("active_extension");
  await assert.rejects(turret.retire(), /active or unverified extension/);
  assert.deepEqual(turret.executed, []);
  const node = fixture("network_node");
  node.fields.fuel.quantity = "1";
  await assert.rejects(node.retire(), /still contains fuel/);
  node.fields.fuel.quantity = "0";
  node.fields.energy_source.total_reserved_energy = "1";
  await assert.rejects(node.retire(), /active fuel or energy/);
  node.fields.energy_source.total_reserved_energy = "0";
  node.fields.connected_assembly_ids.push(capID);
  await assert.rejects(node.retire(), /connected assemblies/);
  assert.deepEqual(node.executed, []);
  node.fields.connected_assembly_ids.pop();
  assert.equal(await node.retire(), "retired");
  assertRetirementCall(node, "network_node", false);
});

test("unclaimed, unconfirmed and lost-response retirement distinguish chain outcomes safely", async () => {
  const unclaimed = fixture("network_node");
  unclaimed.setNeverCreated();
  assert.equal(await unclaimed.retire(0), "never-created");
  await assert.rejects(unclaimed.retire(), /Previously released/);
  const noProof = fixture("network_node");
  noProof.setUnknownDeletion();
  await assert.rejects(noProof.retire(), /without a released retirement proof/);
  assert.deepEqual(noProof.executed, []);
  const unconfirmed = fixture("network_node");
  unconfirmed.setUnconfirmed();
  await assert.rejects(unconfirmed.retire(), /not yet confirmed/);
  const lost = fixture("network_node");
  lost.setLostResponse();
  await assert.rejects(lost.retire(), /lost released retirement response/);
  assert.equal(await lost.retire(), "retired");
  await assert.rejects(lost.retire(revision + 2), /different terminal retirement revision/);
  assert.equal(lost.executed.length, 1);
});

test("released retirement rejects unverified phase, OwnerCap, parent membership and stale local destruction before submission", async () => {
  const f = fixture("assembly");
  f.setMarkerRevision(revision + 1);
  await assert.rejects(f.retire(), /recorded released phase or revision/);
  f.setMarkerRevision(revision);
  f.cap.content.fields.authorized_object_id = linkedGateID;
  await assert.rejects(f.retire(), /no longer authorizes/);
  f.cap.content.fields.authorized_object_id = assemblyID;
  f.nodeFields.connected_assembly_ids = [];
  await assert.rejects(f.retire(), /membership is unverified/);
  f.nodeFields.connected_assembly_ids = [assemblyID];
  f.nodeFields.fuel.is_burning = true;
  await assert.rejects(f.retire(), /attached to a released Network Node with active fuel or energy/);
  f.nodeFields.fuel.is_burning = false;
  f.setInvalidated();
  await assert.rejects(f.retire(), /root is still destroyed/);
  assert.deepEqual(f.executed, []);
});
