import assert = require("node:assert/strict");
import { test } from "node:test";
import { buildSuiAssemblySnapshot, SuiAssemblySnapshotInput } from "../src/services/frontier/suiAssemblySnapshot";
import { clearAssemblyEnergyConfig, setAssemblyEnergyConfig } from "../src/services/frontier/networkNodeEnergyConfig";
import { STORAGE_NETWORK_BINDING_KEY } from "../src/services/frontier/storageNetworkBindingState";
import { buildSuiIndustrySnapshot } from "../src/services/frontier/suiIndustrySnapshot";

const OWNER = 140000005;
function assembly(itemID: string | number, typeID = 88092, options: Record<string, any> = {}) {
  const { status = 1, ownerID = OWNER, system = 30000004, position = { x: 0, y: 0, z: 0 },
    destinationGateID = 0, targetSolarSystemID = 0, fuel, energy, storageBinding, ...rest } = options;
  return {
    itemID, typeID, ownerID, locationID: system, itemName: `Assembly ${itemID}`,
    spaceState: { position },
    customInfo: JSON.stringify({
      evejsFrontierConstruction: { assemblyTypeID: typeID, assemblyStatus: status, ownerID, solarSystemID: system,
        destinationGateID, targetSolarSystemID },
      ...(fuel === undefined ? {} : { evejsFrontierNetworkNodeFuel: fuel }),
      ...(energy === undefined ? {} : { evejsFrontierEnergy: energy }),
      ...(storageBinding === undefined ? {} : { [STORAGE_NETWORK_BINDING_KEY]: storageBinding }),
    }),
    ...rest,
  };
}
function fixture(items: any[] = []): SuiAssemblySnapshotInput {
  return {
    items,
    characters: {
      [OWNER]: { accountId: 5, characterName: "Pilot" },
      [OWNER + 1]: { accountId: 6, characterName: "Visitor" },
    },
    components: { types: [
      { typeID: 88092, smartDeployable: { createOnChain: 1 }, smartAnchor: { fuelMaxCapacity: 1000, fuelBurnRateInSeconds: 3000, maxEnergyCapacity: 777 } },
      { typeID: 77917, smartDeployable: { createOnChain: 1 }, smartStorageUnit: { storageCapacity: 1000, personalCapacity: 1 } },
      { typeID: 88086, smartDeployable: { createOnChain: 1 }, smartGate: { range: 65 } },
      { typeID: 95627, smartDeployable: { createOnChain: 1 }, smartGate: { range: 65 } },
      { typeID: 92279, smartDeployable: { createOnChain: 1 }, smartTurret: {} },
      { typeID: 87119, smartDeployable: { createOnChain: 1 } },
      { typeID: 90184, smartDeployable: { createOnChain: 1 } },
      { typeID: 99999, smartDeployable: { createOnChain: 0 } },
    ] },
    itemTypes: { types: [
      { typeID: 77818, volume: 0.28 },
      { typeID: 34, volume: 0.0002 },
      { typeID: 35, volume: 1.5 },
    ] },
    solarSystems: { solarSystems: [
      { solarSystemID: 30000004, position: { x: 0, y: 0, z: 0 } },
      { solarSystemID: 30000005, position: { x: 9_460_730_472_580_800, y: 0, z: 0 } },
    ] },
  };
}

test("empty or unfinished local worlds create no chain work or owner provisioning", () => {
  assert.deepEqual(buildSuiAssemblySnapshot(fixture()), { assemblies: [], characters: [], errors: [] });
  const source = fixture([assembly(1, 88092, { status: 5 }), assembly(2, 99999), { itemID: 3, customInfo: "legacy text" }]);
  assert.deepEqual(buildSuiAssemblySnapshot(source), { assemblies: [], characters: [], errors: [] });
});

test("normalizes decimal u64 IDs and exact fractional volumes without changing input", () => {
  const nodeId = "9007199254740993";
  const source = fixture([
    assembly("9007199254740995", 77917, { status: 2, position: { x: 10, y: 0, z: 0 } }),
    assembly(nodeId, 88092, { status: 2, fuel: { typeID: 77818, quantity: 3571 } }),
    { itemID: "9007199254740998", typeID: 34, locationID: "9007199254740995", ownerID: OWNER + 1, flagID: 66, stacksize: 5000 },
    { itemID: "9007199254740997", typeID: 35, locationID: "9007199254740995", ownerID: OWNER, flagID: 66, stacksize: 50, singleton: 1 },
  ]);
  const original = structuredClone(source);
  const result = buildSuiAssemblySnapshot(source);
  assert.deepEqual(result.errors, []);
  assert.deepEqual(source, original);
  assert.deepEqual(result.characters.map((row) => row.gameCharacterId), [OWNER, OWNER + 1]);
  const [node, storage] = result.assemblies;
  assert.equal(node.itemId, nodeId);
  assert.equal(node.kind, "network_node");
  assert.equal(node.status, 2);
  assert.deepEqual(node.fuel, { typeId: 77818, quantity: 3571, unitVolume: "280000" });
  assert.equal(node.fuelCapacity, "1000000000");
  assert.equal(node.burnRateMs, "3000000");
  assert.equal(node.maxEnergy, "777");
  assert.equal(storage.networkNodeId, nodeId);
  assert.equal(storage.storageCapacity, "1000000000");
  assert.deepEqual(storage.inventory.map((row) => [row.quantity, row.unitVolume]), [[1, "1500000"], [5000, "200"]]);
});

test("encodes 3712181 storage materials with fractional micro-m³ unit volumes", () => {
  const materials = [
    { typeID: 98214, volume: 0.0012450738733125926, quantity: 177 },
    { typeID: 98211, volume: 0.006232886962501732, quantity: 192 },
    { typeID: 91376, volume: 1, quantity: 1000 },
  ];
  const input = fixture([
    assembly(1), assembly(2, 77917),
    ...materials.map(({ typeID, quantity }, index) => ({
      itemID: index + 3, typeID, quantity, ownerID: OWNER, locationID: 2, flagID: 66,
    })),
  ]);
  (input.components as { types: any[] }).types[1].smartStorageUnit.storageCapacity = 20000;
  input.itemTypes = materials;
  const snapshot = buildSuiAssemblySnapshot(input);
  assert.deepEqual(snapshot.errors, []);
  assert.deepEqual(snapshot.assemblies.find(row => row.itemId === "2")?.inventory
    .map(({ typeId, unitVolume, quantity }) => [typeId, unitVolume, quantity]), [
    [98214, "1246", 177], [98211, "6233", 192], [91376, "1000000", 1000],
  ]);
});

test("projects same-type modules by physical ID and shares capacity with ordinary stacks", () => {
  const properties = { 142: 25002.75, 234: 360.28 };
  const items = [
    assembly(1), assembly(2, 77917),
    { itemID: 3, typeID: 34, locationID: 2, ownerID: OWNER, flagID: 66, quantity: 100 },
    ...[4, 5].map(itemID => ({ itemID, typeID: 35, categoryID: 7, locationID: 2, ownerID: OWNER, flagID: 66,
      singleton: 1, chemistryVariant: { quantity: 1, properties } })),
  ];
  const input = fixture(items);
  input.getStorageSingletonUnitVolume = () => 20;
  const result = buildSuiAssemblySnapshot(input);
  assert.deepEqual(result.errors, []);
  const storage = result.assemblies.find(row => row.itemId === "2")!;
  assert.deepEqual(storage.inventory.map(row => row.itemId), ["3"]);
  assert.equal(storage.singletonCapacity, "1000000000000");
  assert.deepEqual(storage.singletons?.map(row => [row.itemId, row.unitVolume, row.properties]), [
    ["4", "20000000000", properties], ["5", "20000000000", properties],
  ]);
  assert.equal(storage.singletons?.[0].variantId, storage.singletons?.[1].variantId);

  (input.components as { types: any[] }).types[1].smartStorageUnit.storageCapacity = 40;
  assert.equal(buildSuiAssemblySnapshot(input).errors[0].code, "STORAGE_CAPACITY_EXCEEDED");
});

test("binds the nearest completed node with matching owner and system independent of input ordering", () => {
  const source = fixture([
    assembly(10, 90184, { position: { x: 1, y: 0, z: 0 } }),
    assembly(4, 88092, { ownerID: OWNER + 1, position: { x: 1, y: 0, z: 0 } }),
    assembly(3, 88092, { system: 30000005, position: { x: 1, y: 0, z: 0 } }),
    assembly(2, 88092, { position: { x: 50, y: 0, z: 0 } }),
    assembly(1),
  ]);
  const first = buildSuiAssemblySnapshot(source);
  const reversed = buildSuiAssemblySnapshot({ ...source, items: [...source.items as any[]].reverse() });
  assert.deepEqual(first, reversed);
  assert.equal(first.assemblies.find((row) => row.itemId === "10")?.networkNodeId, "1");
});

test("preserves verified bindings when a nearer node appears and never silently rebinds", () => {
  const source = fixture([
    assembly(1), assembly(2, 88092, { position: { x: 9, y: 0, z: 0 } }),
    assembly(3, 90184, { position: { x: 10, y: 0, z: 0 } }),
  ]);
  source.networkNodeBindings = { "3": "1" };
  const stable = buildSuiAssemblySnapshot(source);
  assert.deepEqual(stable.errors, []);
  assert.equal(stable.assemblies.find((row) => row.itemId === "3")?.networkNodeId, "1");
  const removed = buildSuiAssemblySnapshot({ ...source, items: (source.items as any[]).slice(1) });
  assert.equal(removed.errors[0].code, "MISSING_NETWORK_NODE");
  assert.equal(removed.assemblies.some((row) => row.itemId === "3"), false);
  const wrongOwner = buildSuiAssemblySnapshot({ ...source, items: [assembly(1, 88092, { ownerID: OWNER + 1 }), ...(source.items as any[]).slice(1)] });
  assert.equal(wrongOwner.errors[0].code, "INVALID_NETWORK_NODE_BINDING");
});

test("breaks equal-distance ties by item ID and rejects missing nodes and invalid owners", () => {
  const tied = buildSuiAssemblySnapshot(fixture([
    assembly(1, 88092, { position: { x: -1, y: 0, z: 0 } }),
    assembly(2, 88092, { position: { x: 1, y: 0, z: 0 } }),
    assembly(3, 92279),
  ]));
  assert.deepEqual(tied.errors, []);
  assert.equal(tied.assemblies.find(row => row.itemId === "3")?.networkNodeId, "1");
  const missing = buildSuiAssemblySnapshot(fixture([assembly(3, 90184)]));
  assert.equal(missing.errors[0].code, "MISSING_NETWORK_NODE");
  assert.deepEqual(missing.characters, []);
  const owner = buildSuiAssemblySnapshot(fixture([assembly(1, 88092, { ownerID: 99 })]));
  assert.equal(owner.errors[0].code, "MISSING_OWNER");
  assert.equal(owner.assemblies.length, 0);
});

test("energy bindings honor the node radius, explicit choice and persistent chain constraints", () => {
  const source = fixture([
    assembly(1), assembly(2, 88092, { position: { x: 79_000, y: 0, z: 0 } }),
    assembly(3, 90184, { energy: { networkNodeID: 2, autoConnect: false } }),
    assembly(4, 90184, { energy: { networkNodeID: 0, autoConnect: false } }),
    assembly(5, 90184, { position: { x: -80_000, y: 0, z: 0 } }),
    assembly(6, 90184, { position: { x: -80_001, y: 0, z: 0 } }),
  ]);
  const result = buildSuiAssemblySnapshot(source);
  assert.equal(result.assemblies.find(row => row.itemId === "3")?.networkNodeId, "2");
  assert.equal(result.assemblies.some(row => row.itemId === "4"), false);
  assert.equal(result.assemblies.find(row => row.itemId === "5")?.networkNodeId, "1");
  assert.deepEqual(result.errors.map(row => [row.itemId, row.code]), [["6", "MISSING_NETWORK_NODE"]]);
  const locked = buildSuiAssemblySnapshot({ ...source, networkNodeBindings: { "3": "1", "4": "1", "6": "1" } });
  assert.deepEqual(locked.errors.map(row => row.code), ["NETWORK_NODE_BINDING_LOCKED", "NETWORK_NODE_BINDING_LOCKED", "NETWORK_NODE_OUT_OF_RANGE"]);
});

test("completed Storage Unit bindings survive an old tracker and distinguish detach from a first anchor", () => {
  const deploymentKey = "chain:package:registry";
  const receipt = { deploymentKey, assemblyOwnerID: OWNER, revision: 2, operationID: "e98e35f8-9f19-43d7-a5a1-7cff485f8656" };
  const source = fixture([
    assembly(1),
    assembly(2, 88092, { ownerID: OWNER + 1, position: { x: 80_000, y: 0, z: 0 } }),
    assembly(3, 77917, { storageBinding: { ...receipt, networkNodeID: 2, networkNodeOwnerID: OWNER + 1 },
      energy: { networkNodeID: 1, autoConnect: true } }),
    assembly(4, 77917, { storageBinding: { ...receipt, networkNodeID: null, networkNodeOwnerID: null } }),
    assembly(5, 77917),
    { itemID: 6, typeID: 34, locationID: 4, ownerID: OWNER, flagID: 66, stacksize: 3 },
  ]);
  source.storageNetworkBindingDeploymentKey = deploymentKey;
  source.networkNodeBindings = { "3": "1", "4": "1" };
  const snapshot = buildSuiAssemblySnapshot(source);
  assert.deepEqual(snapshot.errors, []);
  assert.deepEqual(snapshot.assemblies.filter(row => row.kind === "storage_unit")
    .map(row => [row.itemId, row.networkNodeId, row.networkBindingRevision]),
  [["3", "2", 2], ["4", null, 2], ["5", "1", undefined]]);
  assert.equal(snapshot.assemblies.find(row => row.itemId === "4")?.inventory[0]?.quantity, 3);

  const stale = buildSuiAssemblySnapshot({ ...source, storageNetworkBindingDeploymentKey: "different" });
  assert.deepEqual(stale.errors.map(row => [row.itemId, row.code]),
    [["3", "INVALID_NETWORK_NODE_BINDING"], ["4", "INVALID_NETWORK_NODE_BINDING"]]);
  const wrongNodeOwner = buildSuiAssemblySnapshot({ ...source, items: [
    assembly(2, 88092), ...(source.items as any[]).filter(item => item.itemID !== 2),
  ] });
  assert.deepEqual(wrongNodeOwner.errors.map(row => [row.itemId, row.code]), [["3", "INVALID_NETWORK_NODE_BINDING"]]);
  assert.equal(wrongNodeOwner.assemblies.some(row => row.itemId === "3"), false);
});

test("confirmed Smart Turret bindings require the Turret deployment guard and retain a detach", () => {
  const deploymentKey = "chain:package:registry";
  const receipt = { deploymentKey, assemblyKind: "turret", assemblyOwnerID: OWNER, revision: 2,
    operationID: "e98e35f8-9f19-43d7-a5a1-7cff485f8656" };
  const source = fixture([
    assembly(1),
    assembly(2, 88092, { ownerID: OWNER + 1 }),
    assembly(3, 92279, { storageBinding: { ...receipt, networkNodeID: 2, networkNodeOwnerID: OWNER + 1 } }),
    assembly(4, 92279, { storageBinding: { ...receipt, networkNodeID: null, networkNodeOwnerID: null } }),
    assembly(5, 92279, { storageBinding: { ...receipt, assemblyKind: "storage_unit", networkNodeID: null, networkNodeOwnerID: null } }),
  ]);
  source.storageNetworkBindingDeploymentKey = deploymentKey;
  source.networkNodeBindings = { "3": "1", "4": "1" };
  const unsupported = buildSuiAssemblySnapshot(source);
  assert.deepEqual(unsupported.errors.map(row => [row.itemId, row.code]), [
    ["3", "INVALID_NETWORK_NODE_BINDING"], ["4", "INVALID_NETWORK_NODE_BINDING"], ["5", "INVALID_NETWORK_NODE_BINDING"],
  ]);

  const supported = buildSuiAssemblySnapshot({ ...source, turretNetworkBindingDeploymentKey: deploymentKey });
  assert.deepEqual(supported.errors.map(row => [row.itemId, row.code]), [["5", "INVALID_NETWORK_NODE_BINDING"]]);
  assert.deepEqual(supported.assemblies.filter(row => row.kind === "turret")
    .map(row => [row.itemId, row.networkNodeId, row.networkBindingRevision, row.status]),
  [["3", "2", 2, 1], ["4", null, 2, 1]]);
});

test("snapshots use the current chain energy table including zero for unconfigured types", () => {
  try {
    setAssemblyEnergyConfig([{ typeID: 90184, energyRequired: 1 }]);
    const result = buildSuiAssemblySnapshot(fixture([assembly(1), assembly(2, 90184), assembly(3, 92279)]));
    assert.equal(result.assemblies.find(row => row.itemId === "2")?.energyRequired, 1);
    assert.equal(result.assemblies.find(row => row.itemId === "3")?.energyRequired, 0);
  } finally { clearAssemblyEnergyConfig(); }
});

test("does not manufacture fuel or online dependency state", () => {
  const offline = buildSuiAssemblySnapshot(fixture([assembly(1)]));
  assert.deepEqual(offline.assemblies[0].fuel, { typeId: 0, quantity: 0, unitVolume: "0" });
  const online = buildSuiAssemblySnapshot(fixture([assembly(1, 88092, { status: 2 })]));
  assert.equal(online.errors[0].code, "MISSING_FUEL");
  assert.equal(online.assemblies.length, 0);
  const child = buildSuiAssemblySnapshot(fixture([assembly(1), assembly(2, 90184, { status: 2 })]));
  assert.equal(child.errors[0].code, "OFFLINE_NETWORK_NODE");
});

test("checks authored fuel and per-character inventory capacities with exact arithmetic", () => {
  const overfuel = buildSuiAssemblySnapshot(fixture([assembly(1, 88092, { fuel: { typeID: 77818, quantity: 3572 } })]));
  assert.equal(overfuel.errors[0].code, "FUEL_CAPACITY_EXCEEDED");
  const overPersonal = buildSuiAssemblySnapshot(fixture([
    assembly(1), assembly(2, 77917),
    { itemID: 3, typeID: 34, locationID: 2, ownerID: OWNER + 1, flagID: 66, quantity: 5001 },
  ]));
  assert.equal(overPersonal.errors[0].code, "STORAGE_CAPACITY_EXCEEDED");
  assert.deepEqual(overPersonal.characters.map((row) => row.gameCharacterId), [OWNER]);
});

test("validates reciprocal gates and calculates range and system distance in meters", () => {
  const source = fixture([
    assembly(1), assembly(2, 88092, { system: 30000005 }),
    assembly(3, 88086, { destinationGateID: 4 }),
    assembly(4, 88086, { system: 30000005, destinationGateID: 3 }),
  ]);
  const result = buildSuiAssemblySnapshot(source);
  assert.deepEqual(result.errors, []);
  for (const gate of result.assemblies.filter((row) => row.kind === "gate")) {
    assert.equal(gate.gateDistanceMeters, "9460730472580800");
    assert.equal(gate.gateMaxDistanceMeters, "614947480717752000");
  }
  const invalid = buildSuiAssemblySnapshot({ ...source, solarSystems: undefined });
  assert.equal(invalid.assemblies.filter((row) => row.kind === "gate").length, 0);
  assert.ok(invalid.errors.some((row) => row.code === "INVALID_POSITION"));
});

test("Smart Gate power detach and foreign relink preserve the reciprocal travel route", () => {
  const deploymentKey = "chain:package:registry";
  const receipt = { deploymentKey, assemblyKind: "gate", assemblyOwnerID: OWNER, revision: 2,
    operationID: "e98e35f8-9f19-43d7-a5a1-7cff485f8656" };
  const source = fixture([
    assembly(1),
    assembly(2, 88092, { system: 30000005 }),
    assembly(5, 88092, { ownerID: OWNER + 1, position: { x: 1000, y: 0, z: 0 } }),
    assembly(4, 88086, { system: 30000005, destinationGateID: 3 }),
  ]);
  source.networkNodeBindings = { "3": "1", "4": "2" };
  for (const networkNodeID of [null, 5]) {
    const gate = assembly(3, 88086, { destinationGateID: 4, storageBinding: { ...receipt, networkNodeID,
      networkNodeOwnerID: networkNodeID === null ? null : OWNER + 1 } });
    const items = [...source.items as any[], gate];
    const supported = buildSuiAssemblySnapshot({ ...source, items, gateNetworkBindingDeploymentKey: deploymentKey });
    assert.deepEqual(supported.errors, []);
    assert.deepEqual(supported.assemblies.filter(row => row.kind === "gate")
      .map(row => [row.itemId, row.networkNodeId, row.networkBindingRevision, row.destinationGateId, row.gateDistanceMeters, row.status]),
    [["3", networkNodeID === null ? null : String(networkNodeID), 2, "4", "9460730472580800", 1],
      ["4", "2", undefined, "3", "9460730472580800", 1]]);
    const unsupported = buildSuiAssemblySnapshot({ ...source, items, turretNetworkBindingDeploymentKey: deploymentKey });
    assert.ok(unsupported.errors.some(row => row.itemId === "3" && row.code === "INVALID_NETWORK_NODE_BINDING"));
  }

  const catapult = assembly(6, 95627, { storageBinding: { ...receipt, networkNodeID: null, networkNodeOwnerID: null } });
  const unsupported = buildSuiAssemblySnapshot({ ...source, items: [assembly(1), catapult], gateNetworkBindingDeploymentKey: deploymentKey });
  assert.deepEqual(unsupported.errors.map(row => [row.itemId, row.code]), [["6", "INVALID_NETWORK_NODE_BINDING"]]);
});

test("an Industry binding projection preserves the native Assembly, blueprint, job, and both escrow partitions", () => {
  const deploymentKey = "chain:package:registry";
  const receipt = { deploymentKey, assemblyKind: "industry", assemblyOwnerID: OWNER, revision: 3,
    operationID: "e98e35f8-9f19-43d7-a5a1-7cff485f8656" };
  const host = assembly(3, 87119);
  const metadata = JSON.parse(host.customInfo);
  metadata.evejsFrontierIndustry = { version: 1, blueprintID: 1026, production: {
    version: 1, jobID: 17, state: "STOPPED", requestedRuns: 2, completedRuns: 2,
    runStartedAtMs: 1000, runEndAtMs: 4000, stopReason: "COMPLETED",
  } };
  host.customInfo = JSON.stringify(metadata);
  const rows = [
    { itemID: 4, typeID: 77803, locationID: 3, ownerID: OWNER, flagID: 20000, stacksize: 45 },
    { itemID: 5, typeID: 83895, locationID: 3, ownerID: OWNER, flagID: 20001, stacksize: 2 },
  ];
  const before = buildSuiIndustrySnapshot([host, ...rows]);
  assert.deepEqual(before.errors, []);
  const [facility] = before.facilities;
  assert.equal(facility.production?.job_id, "17");
  assert.deepEqual(facility.snapshot.inputs, [{ type_id: "77803", quantity: "45" }]);
  assert.deepEqual(facility.snapshot.outputs, [{ type_id: "83895", quantity: "2" }]);

  for (const networkNodeID of [null, 2]) {
    const confirmed = { ...host, customInfo: JSON.stringify({ ...metadata, [STORAGE_NETWORK_BINDING_KEY]: {
      ...receipt, networkNodeID, networkNodeOwnerID: networkNodeID === null ? null : OWNER + 1,
    } }) };
    const items = [assembly(1), assembly(2, 88092, { ownerID: OWNER + 1 }), confirmed, ...rows];
    const source = fixture(items);
    source.networkNodeBindings = { "3": "1" };
    const snapshot = buildSuiAssemblySnapshot({ ...source, industryNetworkBindingDeploymentKey: deploymentKey });
    assert.deepEqual(snapshot.errors, []);
    const power = snapshot.assemblies.find(row => row.itemId === "3")!;
    assert.deepEqual([power.kind, power.status, power.networkNodeId, power.networkBindingRevision],
      ["assembly", 1, networkNodeID === null ? null : "2", 3]);
    assert.deepEqual(buildSuiIndustrySnapshot(items), before);
    const wrongDeployment = buildSuiAssemblySnapshot({ ...source, gateNetworkBindingDeploymentKey: deploymentKey });
    assert.ok(wrongDeployment.errors.some(row => row.itemId === "3" && row.code === "INVALID_NETWORK_NODE_BINDING"));
  }
});

test("normalizes a one-way Smart Catapult route without requiring a destination gate", () => {
  const result = buildSuiAssemblySnapshot(fixture([
    assembly(1),
    assembly(2, 95627, { targetSolarSystemID: 30000005 }),
  ]));
  assert.deepEqual(result.errors, []);
  const catapult = result.assemblies.find((row) => row.itemId === "2")!;
  assert.equal(catapult.kind, "gate");
  assert.equal(catapult.isCatapult, true);
  assert.equal(catapult.destinationGateId, null);
  assert.equal(catapult.destinationSolarSystemId, 30000005);
  assert.equal(catapult.gateDistanceMeters, "9460730472580800");
  assert.equal(catapult.gateMaxDistanceMeters, "614947480717752000");
  assert.equal(result.assemblies.filter((row) => row.kind === "gate").length, 1);
});

test("rejects unsafe IDs, duplicate records, invalid coordinates, and lossy volumes", () => {
  const unsafe = buildSuiAssemblySnapshot(fixture([assembly(Number.MAX_SAFE_INTEGER + 1)]));
  assert.equal(unsafe.errors[0].code, "INVALID_ID");
  const duplicate = buildSuiAssemblySnapshot(fixture([assembly(1), assembly(1)]));
  assert.equal(duplicate.errors[0].code, "DUPLICATE_ITEM");
  assert.equal(duplicate.assemblies.length, 0);
  const position = buildSuiAssemblySnapshot(fixture([assembly(1, 88092, { position: { x: NaN, y: 0, z: 0 } })]));
  assert.equal(position.errors[0].code, "INVALID_POSITION");
  const source = fixture([assembly(1, 88092, { fuel: { typeID: 77818, quantity: 1 } })]);
  source.itemTypes = [{ typeID: 77818, volume: "0.0000001" }];
  const precision = buildSuiAssemblySnapshot(source);
  assert.equal(precision.errors[0].code, "INVALID_PRECISION");
});

test("accepts keyed item/static maps and uses only the explicit missing-energy fallback", () => {
  const source = fixture();
  const node = assembly(1);
  delete node.itemID;
  source.items = { "1": node };
  source.components = { "88092": { smartDeployable: { createOnChain: 1 }, smartAnchor: { fuelMaxCapacity: "1000", fuelBurnRateInSeconds: "0.5" } } };
  const result = buildSuiAssemblySnapshot(source);
  assert.deepEqual(result.errors, []);
  assert.equal(result.assemblies[0].itemId, "1");
  assert.equal(result.assemblies[0].maxEnergy, "1000");
  assert.equal(result.assemblies[0].burnRateMs, "500");
  source.components["88092"].smartAnchor.maxEnergyCapacity = -1;
  assert.equal(buildSuiAssemblySnapshot(source).assemblies.length, 0);
});

test("refuses ambiguous inventory IDs and aggregate quantities that overflow chain inventory", () => {
  const item = { itemID: 3, typeID: 34, locationID: 2, ownerID: OWNER, flagID: 66, quantity: 1 };
  const duplicated = buildSuiAssemblySnapshot(fixture([assembly(1), assembly(2, 77917), item, item]));
  assert.equal(duplicated.errors[0].code, "DUPLICATE_ITEM");
  assert.equal(duplicated.assemblies.some((row) => row.itemId === "2"), false);
  const source = fixture([
    assembly(1), assembly(2, 77917), { ...item, quantity: 0xffffffff }, { ...item, itemID: 4 },
  ]);
  source.itemTypes = [{ typeID: 34, volume: 0 }];
  const overflow = buildSuiAssemblySnapshot(source);
  assert.equal(overflow.errors[0].code, "INVENTORY_QUANTITY_EXCEEDED");
});
