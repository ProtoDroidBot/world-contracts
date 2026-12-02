"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const reference = require("../src/services/_shared/referenceData");
const originalRows = reference.readStaticRows;
const COMPONENTS = [88092, 77917, 88082, 92404, 88086, 87119, 90184].map(typeID => ({
  typeID, smartDeployable: { createOnChain: 1, constructionCost: { 34: 1 } },
  ...(typeID === 88092 ? { smartAnchor: { maxEnergyCapacity: 1000 } } : {}),
  ...(typeID === 77917 ? { smartStorageUnit: {} } : {}),
  ...(typeID === 88082 ? { smartGate: {} } : {}),
  ...(typeID === 92404 ? { smartTurret: {} } : {}),
}));
test.mock.method(reference, "readStaticRows", table => table === reference.TABLE.SPACE_COMPONENTS_BY_TYPE ? COMPONENTS : originalRows(table));
const itemStore = require("../src/services/inventory/itemStore");
const config = require("../src/services/frontier/networkNodeEnergyConfig");
const energy = require("../src/services/frontier/networkNodeEnergyRuntime");
const energyHolds = require("../src/services/frontier/networkNodeEnergyHoldRuntime");
const resourcePreview = require("../src/services/frontier/smartAssemblyResourcePreview");
const deployment = require("../src/services/frontier/deploymentRuntime");
const fuel = require("../src/services/frontier/networkNodeFuelRuntime");
const sync = require("../src/services/frontier/suiAssemblySync");
const requests = require("../src/services/frontier/smartAssemblyRequestRuntime");
const { STORAGE_NETWORK_BINDING_KEY } = require("../src/services/frontier/storageNetworkBindingState");
const { SUPPLEMENTAL_NETWORK_BINDING_KEY } = require("../src/services/frontier/supplementalNetworkBindingState");
const { ASSEMBLY_RELOCATION_KEY } = require("../src/services/frontier/smartAssemblyRelocationState");
const NOW = 1700000000000;
const OWNER = 140000003;
const SYSTEM = 30000004;
const SESSION = { characterID: OWNER, solarsystemid2: SYSTEM };
const SIGNATURE = Buffer.alloc(66, 7).toString("base64");
const BINDING_DEPLOYMENT = "chain:package:registry";
let items = new Map<number, any>();
let heldEnergy = 0;

function assembly(itemID, typeID = 88092, options: Record<string, any> = {}) {
  const { ownerID = OWNER, systemID = SYSTEM, status = typeID === 88092 ? 2 : 1,
    x = 0, y = 0, z = 0, quantity = 100, binding, industry, storageBinding, supplementalBinding, relocation, ...rest } = options;
  const item = { itemID, typeID, itemName: `Assembly ${itemID}`, ownerID, locationID: systemID,
    spaceState: { position: { x, y, z } },
    customInfo: JSON.stringify({
      evejsFrontierConstruction: { assemblyTypeID: typeID, assemblyStatus: status, ownerID, solarSystemID: systemID },
      ...(typeID === 88092 ? { evejsFrontierNetworkNodeFuel: { typeID: 88335, quantity, burnUpdatedAtMs: NOW } } : {}),
      ...(binding ? { [energy.ENERGY_INFO_KEY]: binding } : {}),
      ...(storageBinding ? { [STORAGE_NETWORK_BINDING_KEY]: storageBinding } : {}),
      ...(supplementalBinding ? { [SUPPLEMENTAL_NETWORK_BINDING_KEY]: supplementalBinding } : {}),
      ...(relocation ? { [ASSEMBLY_RELOCATION_KEY]: relocation } : {}),
      ...(industry ? { evejsFrontierIndustry: industry } : {}),
    }), ...rest };
  items.set(itemID, item);
  return item;
}
function state(id) { return deployment.readConstructionState(items.get(id)).assemblyStatus; }
function updateStatus(id, status) {
  const item = items.get(id);
  const info = JSON.parse(item.customInfo);
  info.evejsFrontierConstruction.assemblyStatus = status;
  items.set(id, { ...item, customInfo: JSON.stringify(info) });
}
function status(id = 1, includeCreationResourcePreview = false) {
  const result = energy.getNetworkNodeEnergyStatus(OWNER, id, { includeCreationResourcePreview });
  assert.equal(result.success, true, result.errorMsg);
  return result.data;
}
test.beforeEach(t => {
  items = new Map();
  heldEnergy = 0;
  t.mock.method(Date, "now", () => NOW);
  t.mock.method(itemStore, "getAllItems", () => Object.fromEntries(items));
  t.mock.method(itemStore, "findItemById", id => items.get(Number(id)) || null);
  t.mock.method(itemStore, "listSystemSpaceItems", id => [...items.values()].filter(item => item.locationID === Number(id)));
  t.mock.method(energyHolds, "getNetworkNodeHeldEnergy", () => heldEnergy);
  t.mock.method(itemStore, "updateInventoryItem", (id, updater) => {
    const previousData = items.get(Number(id));
    if (!previousData) return { success: false, errorMsg: "ITEM_NOT_FOUND" };
    const data = typeof updater === "function" ? updater(structuredClone(previousData)) : updater;
    items.set(Number(id), data);
    return { success: true, data, previousData };
  });
  if (sync.getTrackedSuiAssemblyNetworkNodeID) t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", () => null);
  config.setAssemblyEnergyConfig([{ typeID: 87119, energyRequired: 100 }, { typeID: 90184, energyRequired: 100 }, { typeID: 77917, energyRequired: 500 }, { typeID: 88082, energyRequired: 50 }, { typeID: 92404, energyRequired: 40 }], { energyConfigID: "0x1" });
  deployment._testing.clearBuildDefinitionCache();
  deployment._testing.clearPendingAssemblyTransitions();
});
test.afterEach(() => { config.clearAssemblyEnergyConfig(); energy.clearSuiNetworkNodeEnergy(); });

function useChainEnergy(t, observation = { maxEnergy: 1000, currentEnergyProduction: 1000, energyUsed: 750, observedAtMs: NOW }) {
  t.after(require("../src/services/frontier/suiAssemblyState").registerSuiAssemblyStateRunner(async (_id, operation) => operation()));
  t.mock.method(fuel, "settleNetworkNodeFuel", () => {});
  energy.projectSuiNetworkNodeEnergy(1, observation);
}

function fittedResourcePreview(powerOutput: number, powerLoad: number, cpuOutput: number, cpuLoad: number,
    liveAvailable = true) {
  const resources = { power_output_mw: powerOutput, power_load_mw: powerLoad, cpu_output_tf: cpuOutput, cpu_load_tf: cpuLoad };
  return { status: "available", mode: "fitted", ...resources,
    live: liveAvailable ? { status: "available", ...resources } : { status: "unavailable" } };
}

function anchored(x: number) {
  return { flagID: 0, spaceState: { systemID: SYSTEM, mode: "STOP", position: { x, y: 0, z: 0 } } };
}

function enableCreationResourcePilot(t) {
  const clientConfig = require("../src/config");
  t.mock.property(clientConfig, "clientBuild", 3712181);
  t.mock.property(clientConfig, "clientCompatibilityProfile", "frontier");
  const key = "EVEJS_FRONTIER_SMART_NETWORK_RESOURCE_PILOT";
  const previous = process.env[key];
  process.env[key] = "1";
  t.after(() => {
    if (previous === undefined) delete process.env[key];
    else process.env[key] = previous;
  });
}

test("smart network visualization shows valid, detached, and other-node links without changing grid state", t => {
  enableCreationResourcePilot(t);
  assembly(1, 88092, { ...anchored(100), status: 1 });
  assembly(2, 88092, anchored(50_000));
  assembly(3, 87119, { ...anchored(120), binding: { networkNodeID: 1, autoConnect: true } });
  assembly(4, 87119, anchored(130));
  assembly(5, 87119, { ...anchored(140), binding: { networkNodeID: 0, autoConnect: false } });
  assembly(6, 87119, { ...anchored(51_000), binding: { networkNodeID: 2, autoConnect: false } });
  assembly(7, 88082, { x: 100, z: 80_000, binding: { networkNodeID: 1, autoConnect: true } });
  assembly(8, 88082, { x: 100, z: 80_000.01 });
  assembly(9, 88082, { x: 110, ownerID: OWNER + 1 });
  assembly(10, 88082, { x: 110, systemID: SYSTEM + 1 });
  assembly(11, 88082, { x: 110, status: 5 });
  assembly(12, 88082, { x: 135, relocation: { phase: "unanchored", revision: 1, retainedPowerNodeID: 1 } });
  t.mock.method(itemStore, "updateInventoryItem", () => assert.fail("visualization must not write bindings"));
  t.mock.method(fuel, "settleNetworkNodeFuel", () => assert.fail("visualization must not settle fuel"));
  t.mock.method(requests, "publishAssemblyStatusSignal", () => assert.fail("visualization must not publish signals"));

  const result = energy.getSmartNetworkLinks(OWNER, 1, SYSTEM);
  assert.equal(result.success, true, result.errorMsg);
  assert.equal(result.data.networkNodeID, 1);
  assert.equal(result.data.radiusMeters, 80_000);
  const assets = [...result.data.assets].sort((left, right) => left.itemID - right.itemID);
  assert.deepEqual(assets.map(asset => [
    asset.itemID, asset.assemblyLink, asset.creationLink, asset.networkNodeID, asset.linkStatus,
  ]), [
    [3, "valid", "valid", 1, "offline"],
    [4, "valid", "disconnected", 1, "offline"],
    [5, "disconnected", "disconnected", null, "disconnected"],
    [6, "other_node", "other_node", 2, "disconnected"],
    [7, "valid", null, 1, "offline"],
    [12, "valid", null, 1, "offline"],
  ]);
  assert.equal(assets[0].assemblyStatus, 1, "a valid link can be offline");
  assert.equal(assets[4].distanceMeters, 80_000);
  assert.deepEqual(assets[4].relativePosition, { x: 0, y: 0, z: 80_000 });
  assert.equal("ownerID" in assets[4], false);
  assert.equal("position" in assets[4], false);
});

test("tactical link status tracks the assembly and node independently of the connection", () => {
  assembly(1);
  assembly(2, 88082, { x: 10, status: 2, binding: { networkNodeID: 1 } });
  assembly(3, 88082, { x: 20, binding: { networkNodeID: 1 } });
  assembly(4, 88082, { x: 30, status: 2, binding: { autoConnect: false } });
  assembly(5, 88082, { x: 40, status: 2, relocation: { phase: "unanchored", revision: 1, retainedPowerNodeID: 1 } });
  const read = () => {
    const result = energy.getSmartNetworkLinks(OWNER, 1, SYSTEM);
    assert.equal(result.success, true, result.errorMsg);
    return result.data.assets.map(asset => [asset.itemID, asset.linkStatus]);
  };
  assert.deepEqual(read(), [[2, "online"], [3, "offline"], [4, "disconnected"], [5, "online"]]);
  updateStatus(1, 1);
  assert.deepEqual(read(), [[2, "offline"], [3, "offline"], [4, "disconnected"], [5, "offline"]]);
  assembly(1, 88092, { quantity: 0 });
  assert.deepEqual(read(), [[2, "offline"], [3, "offline"], [4, "disconnected"], [5, "offline"]]);
});

test("smart network visualization requires the node owner in the current solar system", () => {
  assembly(1);
  assert.equal(energy.getSmartNetworkLinks(OWNER + 1, 1, SYSTEM).errorMsg, "ASSEMBLY_ACCESS_DENIED");
  assert.equal(energy.getSmartNetworkLinks(OWNER, 1, SYSTEM + 1).errorMsg, "ASSEMBLY_NOT_IN_CURRENT_SYSTEM");
});

test("smart network visualization includes only verified supplemental links to the requested node", t => {
  const { registerSuiAssemblyStateRunner } = require("../src/services/frontier/suiAssemblyState");
  t.after(registerSuiAssemblyStateRunner(async () => assert.fail("visualization must not fetch chain state")));
  t.mock.method(sync, "getSuiStorageNetworkBindingDeploymentKey", () => BINDING_DEPLOYMENT);
  const readiness = t.mock.method(sync, "getSuiSupplementalNetworkBindingDeploymentKey", () => BINDING_DEPLOYMENT);
  t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", id => id === "10" ? "1" : null);

  assembly(1, 88092, anchored(0));
  assembly(2, 88092, anchored(10));
  assembly(3, 88092, { ...anchored(20), ownerID: OWNER + 1 });
  assembly(4, 88092, { ...anchored(30), ownerID: OWNER + 1 });
  const operationID = id => `6d9aa79d-95ed-486a-b516-00000000000${id}`;
  const storageBinding = { deploymentKey: BINDING_DEPLOYMENT, assemblyOwnerID: OWNER, networkNodeID: 1,
    networkNodeOwnerID: OWNER, revision: 3, operationID: operationID(3) };
  const supplementalBinding = { deploymentKey: BINDING_DEPLOYMENT, assemblyOwnerID: OWNER, revision: 3, links: [
    { networkNodeID: 2, networkNodeOwnerID: OWNER, revision: 1, operationID: operationID(1) },
    { networkNodeID: 3, networkNodeOwnerID: OWNER + 1, revision: 2, operationID: operationID(2) },
    { networkNodeID: 4, networkNodeOwnerID: OWNER, revision: 3, operationID: operationID(3) },
  ] };
  assembly(10, 77917, { ...anchored(40), status: 2, storageBinding, supplementalBinding });
  energy.projectSuiNetworkNodeEnergy(2, { maxEnergy: 1000, currentEnergyProduction: 1000, energyUsed: 0, observedAtMs: NOW });

  const read = (nodeID, ownerID = OWNER) => {
    const result = energy.getSmartNetworkLinks(ownerID, nodeID, SYSTEM);
    assert.equal(result.success, true, result.errorMsg);
    return result.data.assets.map(asset => [asset.itemID, asset.assemblyLink, asset.networkNodeID, asset.networkLink, asset.linkStatus]);
  };
  assert.deepEqual(read(1), [[10, "valid", 1, undefined, "offline"]]);
  assert.deepEqual(read(2), [[10, "other_node", 1, "valid", "online"]]);
  assert.equal(energy.getSmartNetworkLinks(OWNER, 3, SYSTEM).errorMsg, "ASSEMBLY_ACCESS_DENIED");
  assert.deepEqual(read(3, OWNER + 1), [[10, "other_node", null, "valid", "offline"]]);
  assert.deepEqual(read(4, OWNER + 1), []);

  readiness.mock.mockImplementation(() => "other-deployment");
  assert.deepEqual(read(2), [[10, "other_node", 1, undefined, "disconnected"]]);
  assert.deepEqual(read(3, OWNER + 1), []);
});

test("native smart network links marshal as a dictionary and use the active ship scene", () => {
  const SmartAssemblyService = require("../src/services/frontier/smartAssemblyService");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const { marshalEncode, marshalDecodeExact } = require("../src/network/tcp/utils/marshal");
  assembly(1);
  assembly(2, 88082, { x: 150 });
  const service = new SmartAssemblyService();
  const session = { charid: OWNER, solarsystemid2: SYSTEM + 1, _space: { systemID: SYSTEM, shipID: 10 } };
  const call = current => service.callMethod("get_smart_network_links", [1], current);
  const profile = { compatibilityProfile: "frontier" };
  const wire = marshalDecodeExact(marshalEncode(call(session), profile), profile);
  assert.equal(wire.type, "dict");
  const assets = wire.entries.find(([key]) => String(key) === "assets")[1];
  assert.equal(assets.type, "list");
  assert.equal(assets.items[0].type, "dict");
  assert.deepEqual(unwrapMarshalValue(wire), {
    networkNodeID: 1,
    radiusMeters: 80_000,
    assets: [{ itemID: 2, typeID: 88082, name: "Assembly 2", assemblyStatus: 1,
      distanceMeters: 150, relativePosition: { x: 150, y: 0, z: 0 }, networkNodeID: 1,
      assemblyLink: "valid", creationLink: null, linkStatus: "offline" }],
  });
  for (const _space of [{ systemID: SYSTEM }, { systemID: SYSTEM + 1, shipID: 10 }]) {
    assert.throws(() => call({ ...session, solarsystemid2: SYSTEM, _space }), { name: "MachoWrappedException" });
  }
});

test("smart network visualization requires fresh reciprocal World evidence for a Creation link", t => {
  enableCreationResourcePilot(t);
  let now = NOW;
  t.mock.method(Date, "now", () => now);
  assembly(1, 88092, { ...anchored(0), status: 1 });
  assembly(2, 87119, { ...anchored(100), binding: { networkNodeID: 1, autoConnect: true } });
  assembly(3, 87119, anchored(200));
  assembly(4, 87119, { ...anchored(300), binding: { networkNodeID: 0, autoConnect: false } });
  t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", itemID => Number(itemID) === 2 ? "1" : null);
  t.mock.method(fuel, "readSuiNetworkNodeFuel", item => item?.itemID === 1
    ? { deploymentKey: BINDING_DEPLOYMENT, quantity: 100, observedAtMs: NOW } : null);
  useChainEnergy(t, { maxEnergy: 1000, currentEnergyProduction: 0, energyUsed: 0, observedAtMs: NOW });

  function readPrinter(itemID = 2) {
    const result = energy.getSmartNetworkLinks(OWNER, 1, SYSTEM);
    assert.equal(result.success, true, result.errorMsg);
    return result.data.assets.find(asset => asset.itemID === itemID);
  }
  function projectNode(connected: string[]) {
    energy.projectSuiCreationResourceObservation({ itemId: "1", kind: "network_node" },
      { id: "0x1", online: false, fields: { connected_assembly_ids: connected } }, BINDING_DEPLOYMENT);
  }
  const mapLinks = () => energy.readAssemblyMapEnergy([items.get(2)], id => items.get(id), now).get(2).links;
  const powerLink = { kind: "power", nodeID: 1, online: false };

  assert.equal(readPrinter().creationLink, "unverified");
  assert.equal(readPrinter(3).assemblyLink, "unverified", "auto-attachment is awaiting World confirmation");
  assert.equal(readPrinter(3).creationLink, "unverified");
  assert.equal(readPrinter(4).assemblyLink, "disconnected", "explicit detach is not pending confirmation");
  assert.equal(readPrinter(4).creationLink, "disconnected");
  projectNode(["0x3"]);
  energy.projectSuiCreationResourceObservation({ itemId: "2", kind: "assembly", networkNodeId: "1" },
    { id: "0x2", online: false, networkNodeId: "0x1", fields: {} }, BINDING_DEPLOYMENT);
  assert.notEqual(readPrinter().creationLink, "valid", "the child pointer must appear in the node's member list");
  assert.deepEqual(mapLinks(), [powerLink]);
  projectNode(["0x2"]);
  assert.equal(readPrinter().creationLink, "valid", "a reciprocally confirmed link can be offline");
  assert.deepEqual(mapLinks(), [powerLink, { kind: "creation", nodeID: 1, online: false }]);
  now += 30_001;
  assert.equal(readPrinter().creationLink, "unverified");
  assert.deepEqual(mapLinks(), [powerLink]);
});

test("projects local Creation resources for a Node and its eligible bound pilot fittings", t => {
  assembly(1);
  assembly(2, 88092, { x: 50_000 });
  assembly(3, 87119, { x: 1, status: 2 });
  assembly(4, 87119, { x: 50_000, status: 2 });
  assembly(5, 87119, { binding: { autoConnect: false } });
  assembly(6, 77917, { x: 1 });
  const node = fittedResourcePreview(15, 0, 20, 0);
  const printer = fittedResourcePreview(0, 1, 0, 5);
  t.mock.method(resourcePreview, "readSmartAssemblyResourcePreview", item => {
    if (item.typeID === 88092) return node;
    if (item.typeID === 87119) return printer;
  });

  assert.equal(Object.hasOwn(status(), "creationResourcePreview"), false);
  const grid = status(1, true);
  assert.equal(grid.energyUsed, 100);
  assert.equal(grid.energyAvailable, 900);
  assert.deepEqual(grid.creationResourcePreview, {
    node,
    members: [{ itemID: 3, preview: printer }],
    live: { status: "available", power_output_mw: 15, power_load_mw: 1, cpu_output_tf: 20, cpu_load_tf: 5 },
  });
});

test("withholds shared live Creation totals when only the Node has fresh World status", t => {
  assembly(1);
  assembly(2, 87119, { status: 2 });
  assembly(3, 87119, { status: 2 });
  useChainEnergy(t);
  t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", itemID => Number(itemID) === 2 ? "1" : null);
  const node = fittedResourcePreview(15, 0, 20, 0);
  const printer = fittedResourcePreview(0, 1, 0, 5, false);
  const observations: [number, boolean | undefined][] = [];
  t.mock.method(resourcePreview, "readSmartAssemblyResourcePreview", (item, observedOnline) => {
    observations.push([item.itemID, observedOnline]);
    return item.typeID === 88092 ? node : printer;
  });

  const grid = status(1, true);
  assert.equal(grid.energyUsed, 750);
  assert.deepEqual(observations, [[1, true], [2, undefined]]);
  assert.deepEqual(grid.creationResourcePreview, {
    node, members: [{ itemID: 2, preview: printer }], live: { status: "unavailable" },
  });
});

test("Creation grants require fresh reciprocal World topology and the current binding revision", t => {
  let now = NOW;
  t.mock.method(Date, "now", () => now);
  const node = assembly(1, 88092, anchored(0));
  const approvedDeployment = "industry-binding:chain:package:registry";
  const approved = { assemblyKind: "industry", deploymentKey: approvedDeployment,
    assemblyOwnerID: OWNER, networkNodeID: 1, networkNodeOwnerID: OWNER,
    operationID: "e98e35f8-9f19-43d7-a5a1-7cff485f8656", revision: 1 };
  assembly(2, 87119, { ...anchored(100), status: 2, storageBinding: approved });
  assembly(3, 87119, { ...anchored(200), status: 2, binding: { networkNodeID: 1, autoConnect: true } });
  t.mock.method(itemStore, "listSystemSpaceItems", () => [...items.values()]);
  t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", itemID => Number(itemID) === 2 ? "1" : null);
  t.mock.method(sync, "getSuiStorageNetworkBindingDeploymentKey", kind => kind === "industry" ? approvedDeployment : null);
  t.mock.method(fuel, "readSuiNetworkNodeFuel", item => item?.itemID === node.itemID
    ? { deploymentKey: BINDING_DEPLOYMENT, quantity: 100, observedAtMs: NOW } : null);
  useChainEnergy(t);

  function projectNode(connected: string[]) {
    energy.projectSuiCreationResourceObservation({ itemId: "1", kind: "network_node" },
      { id: "0x1", online: true, fields: { connected_assembly_ids: connected } }, BINDING_DEPLOYMENT);
  }
  function projectChild(revision: number, networkNodeId = "0x1") {
    energy.projectSuiCreationResourceObservation({
      itemId: "2", kind: "assembly", networkNodeId: "1", networkBindingRevision: revision,
    }, { id: "0x2", online: true, networkNodeId, fields: {} }, BINDING_DEPLOYMENT);
  }
  function members() {
    const grid = energy.getCreationResourceGrid(node.itemID);
    assert.deepEqual(grid.members.map(member => member.item.itemID), [2], "untracked candidates do not enter the grid");
    return grid.members;
  }

  projectNode(["0x3"]);
  projectChild(1);
  assert.equal(energy.getCreationResourceGrid(node.itemID).nodeOnline, true);
  assert.equal(members()[0].online, undefined, "child pointer alone cannot grant power");
  projectNode(["0x2", "0x3"]);
  projectChild(1, "0x4");
  assert.equal(members()[0].online, undefined, "Node membership alone cannot grant power");
  projectChild(1);
  assert.equal(members()[0].online, true);
  const bindingKey = members()[0].bindingKey;
  assert.equal(energy.getCreationResourceNodeBinding(2).bindingKey, bindingKey);

  assembly(2, 87119, { ...anchored(100), status: 2, storageBinding: { ...approved, revision: 2 } });
  assert.notEqual(members()[0].bindingKey, bindingKey);
  assert.equal(members()[0].online, undefined, "previous observations cannot confirm the new binding");
  projectChild(2);
  assert.equal(members()[0].online, true);
  now += 30_001;
  assert.equal(energy.getCreationResourceGrid(node.itemID).nodeOnline, undefined);
  assert.equal(members()[0].online, undefined);
});

test("confirmed node reservations override local assembly sums and later type-cost changes", t => {
  assembly(1); assembly(2, 77917, { status: 2 }); assembly(3, 88082);
  useChainEnergy(t);
  assert.equal(status().energyUsed, 750, "includes chain reservations absent from the local assembly sum");
  assert.equal(status().energyAvailable, 250);
  config.setAssemblyEnergyConfig([{ typeID: 77917, energyRequired: 900 }, { typeID: 88082, energyRequired: 50 }]);
  assert.equal(status().energyUsed, 750, "changing type costs does not rewrite existing chain reservations");
  assert.equal(status().energyAvailable, 250);
  assert.equal(state(2), 2, "a read must not offline confirmed consumers based on the new cost");
  updateStatus(2, 1);
  assert.equal(status().energyUsed, 750, "a local offline value does not release chain energy");
  energy.projectSuiNetworkNodeEnergy(1, { maxEnergy: 1000, currentEnergyProduction: 1000, energyUsed: 200, observedAtMs: NOW + 1 });
  assert.equal(status().energyUsed, 200);
  assert.equal(status().energyAvailable, 800);
});

test("online checks use confirmed available production and do not double charge an online consumer", t => {
  assembly(1); assembly(2, 77917); assembly(3, 88082, { status: 2 });
  useChainEnergy(t);
  assert.equal(energy.validateAssemblyOnline(items.get(2)).errorMsg, "NETWORK_NODE_ENERGY_EXCEEDED");
  assert.equal(energy.validateAssemblyOnline(items.get(3)).success, true);
  energy.projectSuiNetworkNodeEnergy(1, { maxEnergy: 1000, currentEnergyProduction: 600, energyUsed: 150, observedAtMs: NOW });
  assert.equal(status().maxEnergy, 1000);
  assert.equal(status().energyAvailable, 450, "available energy uses production, not maximum capacity");
  assert.equal(energy.validateAssemblyOnline(items.get(2)).errorMsg, "NETWORK_NODE_ENERGY_EXCEEDED");
  energy.projectSuiNetworkNodeEnergy(1, { maxEnergy: 1000, currentEnergyProduction: 1000, energyUsed: 500, observedAtMs: NOW });
  assert.equal(energy.validateAssemblyOnline(items.get(2)).success, true, "exact capacity is allowed");
});

test("temporary scan holds reduce grid headroom without deactivating existing structures", t => {
  assembly(1);
  assembly(2, 77917, { status: 2 });
  assembly(3, 77917, { status: 1 });
  useChainEnergy(t, {
    maxEnergy: 1000,
    currentEnergyProduction: 1000,
    energyUsed: 750,
    observedAtMs: NOW,
  });
  heldEnergy = 100;
  const held = status();
  assert.equal(held.assemblyEnergyUsed, 750);
  assert.equal(held.temporaryEnergyHeld, 100);
  assert.equal(held.energyUsed, 850);
  assert.equal(held.energyAvailable, 150);
  assert.equal(held.powerUsageLevel, "high");
  assert.equal(state(2), 2, "a temporary reservation never offlines an existing structure");
  assert.equal(energy.validateAssemblyOnline(items.get(3)).errorMsg,
    "NETWORK_NODE_ENERGY_EXCEEDED");

  heldEnergy = 0;
  assert.equal(status().energyAvailable, 250);
  assert.equal(state(2), 2);
});

test("resource status classifies fuel and power independently and signals over-limit errors", t => {
  assembly(1, 88092, { quantity: 100 });
  assembly(2, 77917);
  useChainEnergy(t, {
    maxEnergy: 1000,
    currentEnergyProduction: 1000,
    energyUsed: 750,
    observedAtMs: NOW,
  });
  const published: any[] = [];
  t.mock.method(requests, "publishAssemblyStatusSignal", (_nodeID, type, value) => {
    published.push({ type, value });
    return { success: true, changed: true, data: value };
  });

  const current = status();
  assert.equal(current.fuelLevel, "low");
  assert.equal(current.lowFuel, true);
  assert.equal(current.powerUsageLevel, "medium");
  assert.equal(current.overPowerLimit, false);
  assert.deepEqual(current.resourceSignals.activeFlags, ["FUEL_LOW", "POWER_USAGE_MEDIUM"]);

  const denied = energy.validateAssemblyOnline(items.get(2));
  assert.equal(denied.errorMsg, "NETWORK_NODE_ENERGY_EXCEEDED");
  const overload = published.at(-1);
  assert.equal(overload.type, "network_node.resources");
  assert.equal(overload.value.fuel.level, "low", "the fuel dimension remains intact");
  assert.equal(overload.value.power.usageLevel, "over_limit");
  assert.equal(overload.value.power.overLimit, true);
  assert.equal(overload.value.error.code, "NETWORK_NODE_ENERGY_EXCEEDED");
  assert.ok(overload.value.activeFlags.includes("POWER_LIMIT_EXCEEDED"));
});

test("pending local online requests cannot claim energy has already been reserved", t => {
  assembly(1); const item = assembly(2, 77917, { status: 2 });
  item.customInfo = JSON.stringify({ ...JSON.parse(item.customInfo), evejsSuiAssemblyStatusIntent: { id: "pending", targetStatus: 2 } });
  useChainEnergy(t);
  assert.equal(energy.validateAssemblyOnline(item).errorMsg, "NETWORK_NODE_ENERGY_EXCEEDED");
  assert.equal(status().energyUsed, 750);
});

test("competing native commits hold pending demand without changing displayed chain reservations", t => {
  assembly(1); assembly(2, 77917); assembly(3, 77917);
  config.setAssemblyEnergyConfig([{ typeID: 77917, energyRequired: 200 }]);
  useChainEnergy(t);
  const first = deployment.beginAssemblyStateTransition(SESSION, 2, 2);
  const second = deployment.beginAssemblyStateTransition(SESSION, 3, 2);
  assert.equal(first.success, true);
  assert.equal(second.success, true, "pending signatures alone do not hold capacity");
  assert.equal(deployment.commitAssemblyStateTransition(SESSION, 2, first.data.transactionUUID, SIGNATURE, 2).success, true);
  assert.equal(status().energyUsed, 750, "the queued online intent has not reserved chain energy yet");
  assert.equal(status().energyAvailable, 250);
  assert.equal(deployment.commitAssemblyStateTransition(SESSION, 3, second.data.transactionUUID, SIGNATURE, 2).errorMsg,
    "NETWORK_NODE_ENERGY_EXCEEDED");
  assert.equal(state(3), 1);
});

test("connection writes succeed while chain totals await refresh", t => {
  assembly(1); assembly(2, 90184);
  useChainEnergy(t);
  energy.clearSuiNetworkNodeEnergy();
  assert.equal(energy.disconnectAssembly(SESSION, 2, 1).success, true);
  assert.equal(JSON.parse(items.get(2).customInfo)[energy.ENERGY_INFO_KEY].networkNodeID, 0);
  assert.equal(energy.connectAssembly(SESSION, 2, 1).success, true);
  assert.equal(JSON.parse(items.get(2).customInfo)[energy.ENERGY_INFO_KEY].networkNodeID, 1);
});

test("confirmed production stops power even when local node status and fuel still say online", t => {
  assembly(1); assembly(2, 88082); assembly(3, 88086);
  useChainEnergy(t, { maxEnergy: 1000, currentEnergyProduction: 0, energyUsed: 0, observedAtMs: NOW });
  assert.equal(status().online, false);
  assert.equal(status().energyUsed, 0);
  assert.equal(status().energyAvailable, 0);
  assert.equal(energy.validateAssemblyOnline(items.get(2)).errorMsg, "NETWORK_NODE_OFFLINE");
  assert.equal(energy.validateAssemblyOnline(items.get(3)).errorMsg, "NETWORK_NODE_OFFLINE", "zero-cost assemblies still need production");
});

test("missing, cleared, or changed-identity observations cannot fall back to local totals", t => {
  assembly(1); assembly(2, 88082);
  useChainEnergy(t);
  energy.clearSuiNetworkNodeEnergy();
  assert.equal(energy.getNetworkNodeEnergyStatus(OWNER, 1).errorMsg, "NETWORK_NODE_ENERGY_STATE_UNAVAILABLE");
  assert.equal(energy.validateAssemblyOnline(items.get(2)).errorMsg, "NETWORK_NODE_ENERGY_STATE_UNAVAILABLE");
  energy.projectSuiNetworkNodeEnergy(1, { maxEnergy: 1000, currentEnergyProduction: 1000, energyUsed: 0, observedAtMs: NOW });
  items.get(1).spaceState.position.x = 10;
  assert.equal(energy.getNetworkNodeEnergyStatus(OWNER, 1).errorMsg, "NETWORK_NODE_ENERGY_STATE_UNAVAILABLE");
});

test("activation blocks node power, online requests, and connection changes", () => {
  const markPending = id => {
    const item = items.get(id);
    const info = JSON.parse(item.customInfo);
    info.evejsFrontierConstruction.activationCompleteAtMs = NOW - 1;
    items.set(id, { ...item, customInfo: JSON.stringify(info) });
  };
  assembly(1); assembly(2, 77917);
  markPending(1);
  assert.equal(energy.getNetworkNodeEnergyStatus(OWNER, 1).errorMsg, "ASSEMBLY_ACTIVATING");
  assert.equal(energy.validateAssemblyOnline(items.get(2)).errorMsg, "NETWORK_NODE_OFFLINE");
  assert.equal(energy.connectAssembly(SESSION, 2, 1).errorMsg, "ASSEMBLY_ACTIVATING");
  assert.equal(energy.getAssemblyEnergyState(2).energyUsed, 0);
  assembly(1);
  markPending(2);
  assert.equal(energy.validateAssemblyOnline(items.get(2)).errorMsg, "ASSEMBLY_ACTIVATING");
  assert.equal(energy.connectAssembly(SESSION, 2, 1).errorMsg, "ASSEMBLY_ACTIVATING");
  assert.equal(energy.disconnectAssembly(SESSION, 2, 1).errorMsg, "ASSEMBLY_ACTIVATING");
  assembly(2, 77917);
  assert.equal(energy.validateAssemblyOnline(items.get(2)).success, true);
});

test("connects completed owned assemblies within the inclusive 3D 80 km radius", () => {
  assembly(1);
  assembly(2, 88082, { x: 80000 });
  assembly(3, 90184, { z: 80000.01 });
  assembly(4, 88082, { ownerID: OWNER + 1 });
  assembly(5, 88082, { systemID: SYSTEM + 1 });
  assembly(6, 88082, { status: 5 });
  assembly(7, 88082, { spaceState: {} });
  assembly(8, 88082, { x: 60000, y: 60000 });
  assert.deepEqual(status().connectedAssemblies.map(row => row.itemID), [2]);
  assert.equal(energy.connectAssembly(SESSION, 3, 1).errorMsg, "NETWORK_NODE_OUT_OF_RANGE");
  assert.equal(energy.connectAssembly(SESSION, 4, 1).errorMsg, "ASSEMBLY_ACCESS_DENIED");
  assert.equal(energy.connectAssembly(SESSION, 6, 1).errorMsg, "ASSEMBLY_NOT_FOUND");
});

test("radar detects all nearby Smart Assemblies with private relative coordinates, type, links, and active Industry", () => {
  assembly(1, 88092, { x: 1000, y: 2000, z: 3000 });
  assembly(2, 77917, { x: 4000, y: 6000, z: 3000 });
  assembly(3, 87119, {
    ownerID: OWNER + 1, x: 1000, y: 2000, z: 83000,
    industry: {
      version: 1, blueprintID: 1026,
      production: { version: 1, jobID: 77, state: "RUNNING", requestedRuns: 4,
        completedRuns: 1, runStartedAtMs: NOW, runEndAtMs: NOW + 3000, stopReason: null },
    },
  });
  assembly(4, 92404, { ownerID: OWNER + 1, x: 81000.1, y: 2000, z: 3000 });
  assembly(5, 88082, { systemID: SYSTEM + 1 });
  const radar = status().radarAssemblies;
  assert.deepEqual(radar.map(row => row.itemID), [2, 3]);
  assert.deepEqual(radar[0].relativePosition, { x: 3000, y: 4000, z: 0 });
  assert.equal("position" in radar[0], false);
  assert.equal("ownerID" in radar[0], false);
  assert.equal(radar[0].distanceMeters, 5000);
  assert.equal(radar[0].structureType, "storage_unit");
  assert.equal(radar[0].linkedToNode, true);
  assert.equal(radar[0].industry, null);
  assert.equal(radar[1].distanceMeters, 80000);
  assert.equal(radar[1].structureType, "industry");
  assert.equal(radar[1].linkedToNode, false);
  assert.equal(radar[1].industry.state, "RUNNING");
  assert.equal(radar[1].industry.jobID, 77);
  assert.deepEqual(radar[1].industry.products.map(product => [product.typeID, product.quantityPerRun]), [[83895, 1]]);
});

test("uses deployed per-type costs, accounts once while online, and releases offline", () => {
  assembly(1); assembly(2, 77917, { status: 2 }); assembly(3, 88082, { status: 2 });
  assembly(4, 92404); assembly(5, 88086, { status: 2 });
  assert.equal(status().energyUsed, 550);
  assert.equal(status().energyUsed, 550);
  assert.equal(status().energyAvailable, 450);
  assert.equal(status().connectedAssemblies.find(row => row.itemID === 5).energyRequired, 0);
  updateStatus(2, 1);
  assert.equal(status().energyUsed, 50);
  assert.equal(fuel.readNetworkNodeFuelState(items.get(1)).quantity, 100);
});

test("online prepare and commit enforce capacity including competing prepared transactions", () => {
  assembly(1); assembly(2, 77917, { status: 2 }); assembly(3, 77917); assembly(4, 77917);
  const a = deployment.beginAssemblyStateTransition(SESSION, 3, 2);
  const b = deployment.beginAssemblyStateTransition(SESSION, 4, 2);
  assert.equal(a.success, true, a.errorMsg); assert.equal(b.success, true, b.errorMsg);
  const committed = deployment.commitAssemblyStateTransition(SESSION, 3, a.data.transactionUUID, SIGNATURE, 2);
  assert.equal(committed.success, true, committed.errorMsg);
  assert.equal(status().energyUsed, 1000);
  const rejected = deployment.commitAssemblyStateTransition(SESSION, 4, b.data.transactionUUID, SIGNATURE, 2);
  assert.equal(rejected.errorMsg, "NETWORK_NODE_ENERGY_EXCEEDED");
  assert.equal(state(4), 1);
  assert.equal(energy.validateAssemblyOnline(items.get(3)).success, true, "idempotent online excludes its own draw");
});

test("online commit rechecks radius and node fuel after preparation", () => {
  assembly(1); assembly(2, 88082);
  const pending = deployment.beginAssemblyStateTransition(SESSION, 2, 2);
  assert.equal(pending.success, true, pending.errorMsg);
  items.get(2).spaceState.position.x = 80001;
  assert.equal(deployment.commitAssemblyStateTransition(SESSION, 2, pending.data.transactionUUID, SIGNATURE, 2).errorMsg,
    "NETWORK_NODE_CONNECTION_REQUIRED");
  items.get(2).spaceState.position.x = 0;
  const next = deployment.beginAssemblyStateTransition(SESSION, 2, 2);
  assembly(1, 88092, { quantity: 0 });
  assert.equal(deployment.commitAssemblyStateTransition(SESSION, 2, next.data.transactionUUID, SIGNATURE, 2).errorMsg, "NETWORK_NODE_OFFLINE");
});

test("node fuel exhaustion cascades offline to consumers including zero-cost assemblies", () => {
  assembly(1, 88092, { quantity: 1 }); assembly(2, 88082, { status: 2 }); assembly(3, 88086, { status: 2 });
  fuel.settleAllNetworkNodeFuel(NOW + 300000);
  assert.equal(state(1), 1); assert.equal(state(2), 1); assert.equal(state(3), 1);
  assert.equal(status().energyUsed, 0); assert.equal(status().energyAvailable, 0);
});

test("manual node offline cascades without a chain worker and does not auto-online dependents", () => {
  assembly(1); assembly(2, 88082, { status: 2 });
  deployment.offlineAssemblyForFuelDepletion(1);
  assert.equal(state(2), 1);
  updateStatus(1, 2); energy.reconcileNetworkNodeEnergy();
  assert.equal(state(2), 1);
});

test("topology uses nearest node once, persists through reload, and never charges both grids", () => {
  assembly(1, 88092, { x: 1000 }); assembly(2, 88092, { x: -1000 }); assembly(3, 88082, { status: 2 });
  assert.equal(status(1).energyUsed, 50); assert.equal(status(2).energyUsed, 0);
  items.get(2).spaceState.position.x = 0;
  const file = require.resolve("../src/services/frontier/networkNodeEnergyRuntime");
  const cached = require.cache[file];
  try {
    delete require.cache[file];
    const reloaded = require(file);
    assert.equal(reloaded.getAssemblyEnergyState(3).networkNodeID, 1);
  } finally { require.cache[file] = cached; }
});

test("disconnect persists, explicit reconnect restores membership, online changes are rejected", () => {
  assembly(1, 88092, anchored(0));
  assembly(2, 90184, { ...anchored(100), binding: { networkNodeID: 1, autoConnect: true } });
  const first = energy.getCreationResourceNodeBinding(2).bindingKey;
  assert.equal(energy.disconnectAssembly(SESSION, 2, 1).success, true);
  energy.reconcileNetworkNodeEnergy();
  assert.equal(status().connectedAssemblies.length, 0);
  assert.equal(energy.validateAssemblyOnline(items.get(2)).errorMsg, "NETWORK_NODE_CONNECTION_REQUIRED");
  assert.equal(energy.connectAssembly(SESSION, 2, 1).success, true);
  const rebound = energy.getCreationResourceNodeBinding(2).bindingKey;
  assert.notEqual(rebound, first, "reattaching to the same Node requires new Creation claims");
  assert.equal(energy.connectAssembly(SESSION, 2, 1).success, true);
  assert.equal(energy.getCreationResourceNodeBinding(2).bindingKey, rebound, "idempotent connection preserves claims");
  updateStatus(2, 2);
  assert.equal(energy.disconnectAssembly(SESSION, 2, 1).errorMsg, "ASSEMBLY_MUST_BE_OFFLINE");
  assert.equal(status().energyUsed, 100);
});

test("verified blockchain connections cannot detach or migrate to a different grid", t => {
  assembly(1); assembly(2, 88092, { x: 1000 }); assembly(3, 90184);
  t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", id => Number(id) === 3 ? "2" : null);
  assert.equal(status(1).connectedAssemblies.length, 0);
  const connected = status(2).connectedAssemblies[0];
  assert.equal(connected.canDisconnect, false);
  assert.match(connected.disconnectReason, /blockchain/);
  assert.equal(energy.disconnectAssembly(SESSION, 3, 2).errorMsg, "NETWORK_NODE_BINDING_LOCKED");
  assert.equal(energy.connectAssembly(SESSION, 3, 1).errorMsg, "NETWORK_NODE_BINDING_LOCKED");
  assert.equal(energy.getAssemblyEnergyState(3).networkNodeID, 2);
});

test("legacy topology writes require approvals for chain-backed assembly binding families", () => {
  assembly(1); assembly(2, 77917); assembly(3, 92404); assembly(4, 88082); assembly(5, 87119);
  for (const itemID of [2, 3, 4, 5]) {
    const original = items.get(itemID).customInfo;
    assert.equal(energy.connectAssembly(SESSION, itemID, 1).errorMsg, "NETWORK_NODE_OWNER_APPROVAL_REQUIRED");
    assert.equal(energy.disconnectAssembly(SESSION, itemID, 1).errorMsg, "NETWORK_NODE_OWNER_APPROVAL_REQUIRED");
    assert.equal(items.get(itemID).customInfo, original);
    assert.equal(status().connectedAssemblies.find(row => row.itemID === itemID).canDisconnect, false);
  }
});

test("power and topology read the verified foreign binding, preserve detach, and reject stale owner state", t => {
  const receipt = { deploymentKey: BINDING_DEPLOYMENT, assemblyOwnerID: OWNER, revision: 1,
    operationID: "e98e35f8-9f19-43d7-a5a1-7cff485f8656" };
  assembly(1); assembly(2, 88092, { ownerID: OWNER + 1, x: 1000 });
  assembly(3, 77917, { storageBinding: { ...receipt, networkNodeID: 2, networkNodeOwnerID: OWNER + 1 } });
  assembly(4, 77917, { storageBinding: { ...receipt, networkNodeID: null, networkNodeOwnerID: null },
    binding: { networkNodeID: 1, autoConnect: true } });
  t.mock.method(sync, "getSuiStorageNetworkBindingDeploymentKey", () => BINDING_DEPLOYMENT);
  let trackedForeignNode = "1";
  t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", id => Number(id) === 3 ? trackedForeignNode : Number(id) === 4 ? "1" : null);
  useChainEnergy(t);
  energy.projectSuiNetworkNodeEnergy(2, { maxEnergy: 1000, currentEnergyProduction: 1000, energyUsed: 0, observedAtMs: NOW });

  assert.equal(energy.getAssemblyEnergyState(3).networkNodeID, 2);
  assert.equal(energy.validateAssemblyOnline(items.get(3)).success, true);
  assert.equal(energy.getNetworkNodeEnergyStatus(OWNER + 1, 2).data.connectedAssemblies[0].itemID, 3);
  assert.deepEqual(energy.getSmartNetworkLinks(OWNER + 1, 2, SYSTEM).data.assets, []);
  trackedForeignNode = "2";
  const visibleForeignAssets = energy.getSmartNetworkLinks(OWNER + 1, 2, SYSTEM).data.assets;
  assert.deepEqual(visibleForeignAssets.map(asset => [asset.itemID, asset.assemblyLink]), [[3, "valid"]]);
  assert.equal(energy.getAssemblyEnergyState(4).networkNodeID, 0);
  assert.equal(energy.validateAssemblyOnline(items.get(4)).errorMsg, "NETWORK_NODE_CONNECTION_REQUIRED");
  assert.equal(status().connectedAssemblies.length, 0);

  const runtime = require("../src/services/frontier/storageNetworkBindingRuntime");
  const bindingFence = t.mock.method(runtime, "isStorageNetworkBindingFenced", id => id === 3);
  assert.equal(energy.validateAssemblyOnline(items.get(3)).errorMsg, "STORAGE_BINDING_PENDING");
  bindingFence.mock.restore();

  assembly(2, 88092, { ownerID: OWNER + 2, x: 1000 });
  assert.equal(energy.getAssemblyEnergyState(3).networkNodeID, 0);
  assert.deepEqual(energy.getSmartNetworkLinks(OWNER + 2, 2, SYSTEM).data.assets, []);
  assert.equal(energy.validateAssemblyOnline(items.get(3)).errorMsg, "NETWORK_NODE_CONNECTION_REQUIRED");
});

test("connection writes require the owner in the node's solar system", () => {
  assembly(1); assembly(2, 88082);
  assert.equal(energy.disconnectAssembly({ ...SESSION, characterID: OWNER + 1 }, 2, 1).errorMsg, "ASSEMBLY_ACCESS_DENIED");
  assert.equal(energy.disconnectAssembly({ ...SESSION, solarsystemid2: SYSTEM + 1 }, 2, 1).errorMsg, "ASSEMBLY_NOT_IN_CURRENT_SYSTEM");
  assert.equal(energy.getNetworkNodeEnergyStatus(0, 1).errorMsg, "ACCESS_DENIED");
  assert.equal(status().connectedAssemblies.length, 1);
});

test("a removed node or out-of-radius connection cannot leave an assembly powered", () => {
  assembly(1); assembly(2, 88082, { status: 2 }); status();
  items.delete(1); energy.reconcileNetworkNodeEnergy(); assert.equal(state(2), 1);
  assembly(1); updateStatus(2, 2); status();
  items.get(2).spaceState.position.x = 80001;
  energy.reconcileNetworkNodeEnergy(); assert.equal(state(2), 1);
});

test("a refreshed blockchain table updates accounting and sheds overload deterministically", () => {
  assembly(1); assembly(2, 77917, { status: 2 }); assembly(3, 77917, { status: 2 });
  assert.equal(status().energyUsed, 1000);
  config.setAssemblyEnergyConfig([{ typeID: 77917, energyRequired: 600 }]);
  assert.equal(status().energyUsed, 600); assert.equal(state(2), 2); assert.equal(state(3), 1);
});

test("unavailable configuration blocks online without silently substituting free energy", () => {
  assembly(1); assembly(2, 88082); config.clearAssemblyEnergyConfig();
  assert.equal(energy.validateAssemblyOnline(items.get(2)).errorMsg, "NETWORK_NODE_ENERGY_CONFIG_UNAVAILABLE");
  assert.equal(energy.getNetworkNodeEnergyStatus(OWNER, 1).errorMsg, "NETWORK_NODE_ENERGY_CONFIG_UNAVAILABLE");
  assert.throws(() => config.setAssemblyEnergyConfig([{ typeID: 1, energyRequired: -1 }]), /Invalid/);
  assert.equal(config.isAssemblyEnergyConfigLoaded(), false);
});
