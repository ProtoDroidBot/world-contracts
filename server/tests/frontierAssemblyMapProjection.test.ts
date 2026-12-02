import assert from "node:assert/strict";
import test from "node:test";

const reference = require("../src/services/_shared/referenceData");
const OWNER = 140000003;
const LOCAL = 30000004;
const REMOTE = 30000005;
const NODE = 88092;
const ASSEMBLY = 77917;
const LOCAL_ASSEMBLY = 87566;
const GATE = 84955;
const CATAPULT = 95627;
const TURRET = 92279;
const INDUSTRY = 87119;
const { SUPPLEMENTAL_NETWORK_BINDING_KEY, readSupplementalNetworkBinding } =
  require("../src/services/frontier/supplementalNetworkBindingState");
const { STORAGE_NETWORK_BINDING_KEY } = require("../src/services/frontier/storageNetworkBindingState");

const originalStaticRows = reference.readStaticRows;
test.mock.method(reference, "readStaticRows", table => {
  if (table === reference.TABLE.SPACE_COMPONENTS_BY_TYPE) {
    return [NODE, ASSEMBLY, GATE, CATAPULT, TURRET, INDUSTRY, LOCAL_ASSEMBLY].map(typeID => ({
      typeID, smartDeployable: { createOnChain: typeID === LOCAL_ASSEMBLY ? 0 : 1, constructionCost: { 34: 1 }, constructionSite: 91712 },
      ...(typeID === ASSEMBLY ? { smartStorageUnit: { storageCapacity: 100 } } : {}),
      ...(typeID === GATE || typeID === CATAPULT ? { smartGate: { range: 2 } } : {}),
      ...(typeID === TURRET ? { smartTurret: {} } : {}),
    }));
  }
  if (table === reference.TABLE.SOLAR_SYSTEMS) {
    return [LOCAL, REMOTE].map((solarSystemID, index) => ({
      solarSystemID, position: { x: index * 9_460_730_472_580_800, y: 0, z: 0 },
    }));
  }
  return originalStaticRows(table);
});

const { getOwnedAssemblyMapProjection }: typeof import("../src/services/frontier/assemblyMapProjection") =
  require("../src/services/frontier/assemblyMapProjection");
const itemStore = require("../src/services/inventory/itemStore");
const deployment = require("../src/services/frontier/deploymentRuntime");
const config = require("../src/config");
const fuel = require("../src/services/frontier/networkNodeFuelRuntime");
const energy = require("../src/services/frontier/networkNodeEnergyRuntime");
const energyConfig = require("../src/services/frontier/networkNodeEnergyConfig");
const { readSmartAssemblyNetworkScene } = require("../src/services/frontier/smartAssemblyWeb");
const { createTableRepository } = require("../src/gameStore/tableRepository");
const { getTribeAssemblyMapScope, setTribeAssemblyMapShare }: typeof import("../src/services/frontier/assemblyMapTribe") =
  require("../src/services/frontier/assemblyMapTribe");

function fixture(t: import("node:test").TestContext, clientBuild = 3712181) {
  const rows = new Map<number, any>();
  deployment._testing.clearBuildDefinitionCache();
  t.after(() => deployment._testing.clearBuildDefinitionCache());
  t.mock.property(config, "clientBuild", clientBuild);
  t.mock.property(config, "clientCompatibilityProfile", "frontier");
  t.mock.method(itemStore, "getItemMetadata", typeID => ({
    typeID, categoryID: typeID === 34 ? 4 : 22, groupID: 1, volume: 1, name: String(typeID),
  }));
  t.mock.method(itemStore, "listOwnedItems", (id, options) => {
    assert.equal(options.readOnly, true);
    return [...rows.values()].filter(item => item.ownerID === id);
  });
  t.mock.method(itemStore, "listContainerItems", (id, location, flag, options) => {
    assert.equal(options.readOnly, true);
    return [...rows.values()].filter(item => (id === null || item.ownerID === id) && item.locationID === location && item.flagID === flag);
  });
  t.mock.method(itemStore, "findItemById", (id, options) => {
    assert.equal(options.readOnly, true);
    return rows.get(id) ?? null;
  });
  t.mock.method(itemStore, "updateInventoryItem", () => assert.fail("map read must not update inventory"));
  t.mock.method(fuel, "settleNetworkNodeFuel", () => assert.fail("map read must not settle fuel"));
  t.mock.method(energy, "reconcileNetworkNodeEnergy", () => assert.fail("map read must not reconcile power"));
  return (itemID: number, typeID: number, options: Record<string, any> = {}) => {
    const { ownerID = OWNER, systemID = LOCAL, status = 1, categoryID = 22, binding, quantity = 10,
      relocation, primaryBinding, supplementalBinding, x = itemID, ...route } = options;
    rows.set(itemID, {
      itemID, typeID, ownerID, categoryID, locationID: systemID, flagID: 0,
      spaceState: { systemID, mode: "STOP", position: { x, y: 0, z: 0 } },
      customInfo: JSON.stringify({
        evejsFrontierConstruction: { ownerID, solarSystemID: systemID, assemblyTypeID: typeID, assemblyStatus: status, ...route },
        ...(typeID === NODE ? { evejsFrontierNetworkNodeFuel: { typeID: 88335, quantity, burnUpdatedAtMs: Date.now() } } : {}),
        ...(binding === undefined ? {} : { evejsFrontierEnergy: { networkNodeID: binding, autoConnect: false } }),
        ...(primaryBinding ? { [STORAGE_NETWORK_BINDING_KEY]: primaryBinding } : {}),
        ...(supplementalBinding ? { [SUPPLEMENTAL_NETWORK_BINDING_KEY]: supplementalBinding } : {}),
        ...(relocation ? { evejsFrontierAssemblyRelocation: relocation } : {}),
      }),
    });
  };
}

test("owned map projection reads confirmed power without connecting candidate nodes", t => {
  const put = fixture(t);
  put(1, NODE, { status: 2, quantity: 0 });
  put(2, ASSEMBLY, { status: 2, binding: 1 });
  put(3, ASSEMBLY, { status: 2 });
  put(4, NODE, { status: 2, ownerID: OWNER + 1 });
  put(5, ASSEMBLY, { status: 5 });
  put(6, ASSEMBLY, { relocation: { phase: "unanchored", revision: 1 } });
  put(7, ASSEMBLY, { categoryID: 6 });
  const result = getOwnedAssemblyMapProjection(OWNER, [LOCAL], systemID => systemID === LOCAL);
  assert.deepEqual(result.assets.map(({ itemID, category, status, position }) => [itemID, category, status, position?.x]), [
    [1, "node", "offline", 1], [2, "assembly", "offline", 2], [3, "assembly", "unknown", 3],
    [6, "assembly", "unanchored", undefined],
  ]);
  assert.deepEqual(result.links, [{
    id: "power:1:2", kind: "power", sourceItemID: 1, sourceSystemID: LOCAL,
    destinationItemID: 2, destinationSystemID: LOCAL, status: "inactive",
  }]);
});

test("Flight Deck projects current visible commitments with their effective power status", t => {
  const put = fixture(t, 3767371);
  assert.equal(energyConfig.getAssemblyEnergyRequirements(reference.readStaticRows(reference.TABLE.SPACE_COMPONENTS_BY_TYPE))
    .find(row => row.typeID === ASSEMBLY)?.energyRequired, 0);

  const ship = { itemID: 99, typeID: 82430, categoryID: 6 };
  put(ship.itemID, ship.typeID, { categoryID: ship.categoryID });
  put(1, NODE, { status: 2 });
  put(2, NODE, { status: 2, quantity: 0 });
  put(3, NODE, { status: 2, x: 100_000 });
  put(4, NODE, { status: 2, ownerID: OWNER + 1 });
  put(5, NODE, { status: 2 });
  put(10, ASSEMBLY, { status: 2, binding: 1 });
  put(11, ASSEMBLY, { status: 2, binding: 2 });
  put(12, ASSEMBLY, { status: 1, binding: 1 });
  put(13, ASSEMBLY, { binding: 3 });
  put(14, ASSEMBLY, { binding: 0 });
  put(15, ASSEMBLY, { status: 2, binding: 5 });
  put(16, ASSEMBLY, { status: 2, binding: 4, ownerID: OWNER + 1 });
  put(17, ASSEMBLY, { status: 2, binding: 1, systemID: REMOTE });
  put(18, ASSEMBLY, { status: 2, binding: 1 });
  put(19, ASSEMBLY, { status: 5 });
  const released = { phase: "unanchored", revision: 2 };
  put(20, ASSEMBLY, { status: 2, relocation: { ...released, retainedPowerNodeID: 1 } });
  put(21, ASSEMBLY, { status: 2, binding: 2, relocation: { ...released, retainedPowerNodeID: 2 } });
  put(22, ASSEMBLY, { binding: 1, relocation: released });
  put(23, ASSEMBLY, { status: 2, binding: 1,
    relocation: { phase: "unanchoring", revision: 1, retainedPowerNodeID: 1 } });
  put(24, ASSEMBLY, { status: 2, binding: 2, relocation: { ...released, retainedPowerNodeID: 1 } });
  put(25, ASSEMBLY, { status: 2, binding: 3, relocation: { ...released, retainedPowerNodeID: 3 } });
  put(26, ASSEMBLY, { status: 2, binding: 0, relocation: { ...released, retainedPowerNodeID: 1 } });
  put(27, LOCAL_ASSEMBLY, { status: 2, relocation: { ...released, retainedPowerNodeID: 2 } });
  put(28, LOCAL_ASSEMBLY, { relocation: released });
  const entities = [1, 2, 3, 4, 10, 11, 12, 13, 14, 15, 16, 17, 19, 20, 21, 22, 23, 24, 25, 26].map(itemID => ({
    itemID, typeID: itemID < 10 ? NODE : ASSEMBLY, categoryID: 22,
  }));
  entities.push({ itemID: 18, typeID: GATE, categoryID: 22 });
  entities.push(...[27, 28].map(itemID => ({ itemID, typeID: LOCAL_ASSEMBLY, categoryID: 22 })));
  const session = { characterID: OWNER, _space: { shipID: ship.itemID, systemID: LOCAL } };
  const scene = { getShipEntityForSession: () => ship };
  const read = () => readSmartAssemblyNetworkScene(session, scene, entities);
  const link = (sourceItemID, targetItemID, status) => ({ sourceItemID, targetItemID, kind: "power", status });
  const marker = (itemID, status) => ({ itemID, status });
  assert.deepEqual(read(), {
    networkLinks: [link("10", "1", "online"), link("11", "2", "offline"), link("12", "1", "offline"),
      link("13", "3", "invalid"), link("14", null, "invalid"), link("20", "1", "online"),
      link("21", "2", "offline"), link("22", null, "invalid"), link("25", "3", "invalid"), link("27", "2", "offline")],
    assemblyMarkerStatuses: [marker("1", "online"), marker("2", "offline"), marker("3", "online"),
      marker("10", "online"), marker("11", "offline"), marker("12", "offline"), marker("13", "invalid"),
      marker("14", "invalid"), marker("15", "online"), marker("20", "unanchored-linked"),
      marker("21", "unanchored-linked"), marker("22", "invalid"), marker("25", "invalid"), marker("27", "unanchored-linked")],
  });

  // Missing chain observations leave the color unknown instead of reporting an invalid link.
  const sync = require("../src/services/frontier/suiAssemblySync");
  const { registerSuiAssemblyStateRunner } = require("../src/services/frontier/suiAssemblyState");
  t.after(registerSuiAssemblyStateRunner(async () => assert.fail("scene reads must not fetch chain state")));
  t.mock.method(sync, "getSuiAssemblyRelocationDeploymentKey", () => "current");
  t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", id => ({ "10": "1", "12": "1", "20": "1", "21": "2", "24": "2" })[id] ?? null);
  put(2, NODE, { status: 1 });
  const chainReleased = { ...released, chainDeploymentKey: "current", chainRevision: 1 };
  put(20, ASSEMBLY, { status: 2, relocation: { ...chainReleased, retainedPowerNodeID: 1 } });
  put(21, ASSEMBLY, { status: 2, binding: 2, relocation: { ...chainReleased, retainedPowerNodeID: 2 } });
  put(22, ASSEMBLY, { binding: 1, relocation: chainReleased });
  put(24, ASSEMBLY, { status: 2, binding: 2, relocation: { ...chainReleased, retainedPowerNodeID: 1 } });
  assert.deepEqual(read(), {
    networkLinks: [link("12", "1", "offline"), link("14", null, "invalid"), link("21", "2", "offline"),
      link("22", null, "invalid"), link("27", "2", "offline")],
    assemblyMarkerStatuses: [marker("2", "offline"), marker("12", "offline"), marker("14", "invalid"),
      marker("20", "unanchored-linked"), marker("21", "unanchored-linked"), marker("22", "invalid"), marker("27", "unanchored-linked")],
  });
});

test("map and Flight Deck project each committed link to an authorized node", t => {
  const put = fixture(t, 3767371);
  const ship = { itemID: 99, typeID: 82430, categoryID: 6 };
  put(ship.itemID, ship.typeID, { categoryID: ship.categoryID });
  for (const itemID of [1, 2, 3, 5]) put(itemID, NODE);
  put(4, NODE, { ownerID: OWNER + 1 });
  put(10, ASSEMBLY);
  put(20, ASSEMBLY, { ownerID: OWNER + 1 });

  type EnergyLink = import("../src/services/frontier/networkNodeEnergyRuntime").AssemblyMapEnergyLink;
  const energyLinks = new Map<number, EnergyLink[]>([
    [10, [
      { kind: "power", nodeID: 1, online: true },
      { kind: "creation", nodeID: 2, online: true },
      { kind: "creation", nodeID: 3, online: false },
      { kind: "creation", nodeID: 4, online: true },
      { kind: "creation", nodeID: 5, online: true },
    ]],
    [20, [
      { kind: "creation", nodeID: 2, online: true },
      { kind: "creation", nodeID: 4, online: true },
    ]],
  ]);
  t.mock.method(energy, "readAssemblyMapEnergy", (items: readonly { itemID: number }[]) => new Map(
    items.map(({ itemID }) => [itemID, { online: true, links: energyLinks.get(itemID) ?? [] }]),
  ));

  const map = getOwnedAssemblyMapProjection(OWNER, [LOCAL], systemID => systemID === LOCAL);
  assert.deepEqual(map.links.map(({ id, status }) => [id, status]), [
    ["power:1:10", "active"], ["creation:2:10", "active"], ["creation:3:10", "inactive"], ["creation:5:10", "active"],
  ]);

  const entities = [1, 2, 3, 4, 10, 20].map(itemID => ({ itemID, typeID: itemID < 10 ? NODE : ASSEMBLY, categoryID: 22 }));
  const session = { characterID: OWNER, _space: { shipID: ship.itemID, systemID: LOCAL } };
  const scene = { getShipEntityForSession: () => ship };
  const deck = readSmartAssemblyNetworkScene(session, scene, entities);
  assert.deepEqual(deck.networkLinks.map(({ sourceItemID, targetItemID, kind, status }) => [sourceItemID, targetItemID, kind, status]), [
    ["10", "1", "power", "online"], ["10", "2", "creation", "online"], ["10", "3", "creation", "offline"],
    ["10", "4", "creation", "online"], ["20", "2", "creation", "online"],
  ]);
  assert.deepEqual(deck.assemblyMarkerStatuses.filter(({ itemID }) => itemID === "10" || itemID === "20"), [
    { itemID: "10", status: "online" },
  ]);
});

test("persisted additional links appear only for their confirmed endpoints and never replace power", t => {
  const put = fixture(t, 3767371);
  const sync = require("../src/services/frontier/suiAssemblySync");
  const { registerSuiAssemblyStateRunner } = require("../src/services/frontier/suiAssemblyState");
  t.after(registerSuiAssemblyStateRunner(async () => assert.fail("map reads must not fetch chain state")));
  t.mock.method(sync, "getSuiStorageNetworkBindingDeploymentKey", () => "current");
  const supported = t.mock.method(sync, "getSuiSupplementalNetworkBindingDeploymentKey", () => "current");
  t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", id => id === "10" ? "1" : null);

  const ship = { itemID: 99, typeID: 82430, categoryID: 6 };
  put(ship.itemID, ship.typeID, { categoryID: ship.categoryID });
  put(1, NODE);
  put(2, NODE, { x: 80_010 });
  put(3, NODE, { ownerID: OWNER + 1 });
  put(4, NODE, { ownerID: OWNER + 2 });
  put(5, NODE, { x: 80_011 });
  const operationID = id => `6d9aa79d-95ed-486a-b516-00000000000${id}`;
  const primaryBinding = { deploymentKey: "current", assemblyOwnerID: OWNER, networkNodeID: 1,
    networkNodeOwnerID: OWNER, revision: 4, operationID: operationID(4) };
  const links = [2, 3, 4, 5].map((networkNodeID, index) => ({ networkNodeID,
    networkNodeOwnerID: networkNodeID === 3 ? OWNER + 1 : OWNER, revision: index + 1, operationID: operationID(index + 1) }));
  const supplementalBinding = { deploymentKey: "current", assemblyOwnerID: OWNER, revision: 4, links };
  put(10, ASSEMBLY, { primaryBinding, supplementalBinding });
  const readMap = () => getOwnedAssemblyMapProjection(OWNER, [LOCAL], () => true).links.map(({ id, status }) => [id, status]);
  assert.deepEqual(readMap(), [["power:1:10", "inactive"], ["network:2:10", "active"]]);

  const entities = [1, 2, 3, 4, 5, 10].map(itemID => ({ itemID, typeID: itemID === 10 ? ASSEMBLY : NODE, categoryID: 22 }));
  const session = { characterID: OWNER, _space: { shipID: ship.itemID, systemID: LOCAL } };
  const deck = readSmartAssemblyNetworkScene(session, { getShipEntityForSession: () => ship }, entities);
  assert.deepEqual(deck.networkLinks.map(({ targetItemID, kind, status }) => [targetItemID, kind, status]), [
    ["1", "power", "offline"], ["2", "network", "online"], ["3", "network", "online"],
  ]);
  for (const itemID of [1, 2, 10]) {
    assert.equal(energy.hasSupplementalNetworkBindingDependencies(itemStore.findItemById(itemID, { readOnly: true })), true);
  }

  put(10, ASSEMBLY, { primaryBinding, supplementalBinding: { ...supplementalBinding, links: [...links, links[0]] } });
  assert.equal(readSupplementalNetworkBinding(itemStore.findItemById(10, { readOnly: true }), "current").kind, "invalid");
  assert.deepEqual(readMap(), [["power:1:10", "inactive"]]);
  put(10, ASSEMBLY, { primaryBinding, supplementalBinding: { ...supplementalBinding, links: [] } });
  for (const itemID of [1, 2, 10]) {
    assert.equal(energy.hasSupplementalNetworkBindingDependencies(itemStore.findItemById(itemID, { readOnly: true })), false);
  }
  put(10, ASSEMBLY, { primaryBinding, supplementalBinding });
  supported.mock.mockImplementation(() => "different");
  assert.deepEqual(readMap(), [["power:1:10", "inactive"]]);
});

test("additional bindings respect family readiness and keep primary and Gate travel links", t => {
  const put = fixture(t, 3767371);
  const sync = require("../src/services/frontier/suiAssemblySync");
  const { registerSuiAssemblyStateRunner } = require("../src/services/frontier/suiAssemblyState");
  t.after(registerSuiAssemblyStateRunner(async () => assert.fail("map reads must not fetch chain state")));
  t.mock.method(sync, "getSuiStorageNetworkBindingDeploymentKey", kind => `${kind}-world`);
  const supported = new Set(["turret", "gate", "industry"]);
  const readiness = t.mock.method(sync, "getSuiSupplementalNetworkBindingDeploymentKey", kind => supported.has(kind) ? `${kind}-world` : null);
  const tracked = t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", id => ({
    101: "11", 102: "12", 103: "13", 104: "12", 106: "11",
  }[id] ?? null));
  const operationID = "6d9aa79d-95ed-486a-b516-000000000001";
  const binding = (assemblyKind, networkNodeID, extraNodeID) => {
    const deploymentKey = `${assemblyKind}-world`;
    return {
      primaryBinding: { assemblyKind, deploymentKey, assemblyOwnerID: OWNER, networkNodeID,
        networkNodeOwnerID: OWNER, revision: 1, operationID },
      supplementalBinding: { deploymentKey, assemblyOwnerID: OWNER, revision: 1,
        links: [{ networkNodeID: extraNodeID, networkNodeOwnerID: OWNER, revision: 1, operationID }] },
    };
  };
  for (const nodeID of [11, 12, 13, 21, 22, 23, 24]) put(nodeID, NODE);
  put(101, TURRET, binding("turret", 11, 21));
  put(102, GATE, { ...binding("gate", 12, 22), destinationGateID: 105, targetSolarSystemID: REMOTE });
  put(103, INDUSTRY, binding("industry", 13, 23));
  put(104, CATAPULT, { ...binding("gate", 12, 24), targetSolarSystemID: REMOTE });
  put(105, GATE, { systemID: REMOTE, destinationGateID: 102, targetSolarSystemID: LOCAL });
  put(106, TURRET, binding("turret", 11, 21));

  const readLinks = kind => getOwnedAssemblyMapProjection(OWNER, null, () => true).links
    .filter(link => link.kind === kind).map(link => link.id);
  assert.deepEqual(readLinks("network"), ["network:21:101", "network:22:102", "network:23:103", "network:21:106"]);
  assert.deepEqual(readiness.mock.calls.map(call => call.arguments[0]), ["turret", "gate", "industry"]);
  assert.deepEqual(readLinks("power").filter(id => !id.endsWith(":104")), ["power:11:101", "power:12:102", "power:13:103", "power:11:106"]);
  assert.deepEqual(readLinks("gate"), ["gate:102:105"]);
  supported.delete("gate");
  assert.deepEqual(readLinks("network"), ["network:21:101", "network:23:103", "network:21:106"]);
  assert.deepEqual(readLinks("gate"), ["gate:102:105"]);

  tracked.mock.mockImplementation(() => null);
  for (const itemID of [11, 12, 13, 21, 22, 23, 101, 102, 103]) {
    assert.equal(energy.hasSupplementalNetworkBindingDependencies(itemStore.findItemById(itemID, { readOnly: true })), true,
      `durable dependencies block movement of ${itemID} even while the sync worker has no tracked primary`);
  }
});

test("owned map validates reciprocal travel and strips hidden endpoints before returning it", t => {
  const put = fixture(t);
  put(1, GATE, { destinationGateID: 2, targetSolarSystemID: REMOTE });
  put(2, GATE, { systemID: REMOTE, destinationGateID: 1, targetSolarSystemID: LOCAL });
  put(3, CATAPULT, { targetSolarSystemID: REMOTE });
  put(4, GATE, { destinationGateID: 5, targetSolarSystemID: REMOTE });
  put(5, GATE, { ownerID: OWNER + 1, systemID: REMOTE, destinationGateID: 4, targetSolarSystemID: LOCAL });

  const visible = getOwnedAssemblyMapProjection(OWNER, null, () => true);
  assert.deepEqual(visible.links.map(link => [link.kind, link.sourceItemID, link.destinationItemID, link.destinationSystemID, link.status]), [
    ["gate", 1, 2, REMOTE, "inactive"], ["catapult", 3, null, REMOTE, "inactive"],
  ]);
  const reverse = getOwnedAssemblyMapProjection(OWNER, [REMOTE], () => true);
  assert.deepEqual(reverse.links.map(link => [link.id, link.sourceItemID, link.destinationItemID]), [["gate:1:2", 2, 1]]);
  const hidden = getOwnedAssemblyMapProjection(OWNER, null, systemID => systemID === LOCAL);
  assert.deepEqual(hidden.assets.map(asset => asset.itemID), [1, 3, 4]);
  assert.deepEqual(hidden.links.map(link => [link.id, link.destinationItemID, link.destinationSystemID, link.status]), [
    ["gate:1", null, null, "unknown"], ["catapult:3", null, null, "unknown"],
  ]);
});

test("personal System View projects confirmed storage and logistics alongside last anchored positions", t => {
  const put = fixture(t, 3767371);
  const chemistry = require("../src/services/frontier/digitalChemistry3712181Runtime");
  const production = require("../src/services/frontier/smartAssemblyProductionActivity");
  const logistics = require("../src/services/frontier/smartAssemblyRequestRuntime");
  const destruction = require("../src/services/frontier/smartAssemblyMapDestructionStore");
  const now = 1_795_000_000_000;
  t.mock.method(Date, "now", () => now);
  put(1, NODE, { status: 2 });
  put(2, ASSEMBLY, { status: 2, binding: 1 });
  put(3, ASSEMBLY, { status: 1 });
  put(4, ASSEMBLY, { status: 2, binding: 1 });
  put(5, ASSEMBLY, { ownerID: OWNER + 1 });
  put(6, ASSEMBLY, { relocation: { phase: "unanchored", revision: 1, lastAnchoredPosition: { x: 7, y: 8, z: 9 } } });
  t.mock.method(chemistry, "isDigitalChemistryFacilityType", typeID => typeID === ASSEMBLY);
  t.mock.method(production, "readSmartAssemblyProductionActivity", item => ({
    activeLaneCount: item.itemID === 2 ? 1 : 0, nextRefreshAtMs: item.itemID === 2 ? now + 450 : null,
    continuousHeat: item.itemID === 2 ? 10 : 0, activeModuleIDs: new Set(),
  }));
  t.mock.method(chemistry, "readDigitalChemistryMapStorageAssignments", (item, characterID) => {
    assert.equal(characterID, OWNER);
    return item.itemID === 2 ? [
      { sourceIDs: [3, 5], destinationID: 4, active: false },
      { sourceIDs: [3], destinationID: 4, active: true },
    ] : [];
  });
  t.mock.method(logistics, "readPersonalMapLogistics", (_characterID, endpoints) => {
    assert.equal(endpoints.has(5), false);
    assert.equal(endpoints.has(6), false);
    return [{ supplierID: 3, requesterID: 2, active: false, nextRefreshAtMs: now + 900 }];
  });
  t.mock.method(destruction, "listPersonalAssemblyDestructions", (characterID, systemID) => {
    assert.deepEqual([characterID, systemID], [OWNER, LOCAL]);
    return [
      { itemID: 7, typeID: ASSEMBLY, ownerID: OWNER, solarSystemID: LOCAL, destroyedAtMs: now - 5 },
      { itemID: 8, typeID: ASSEMBLY, ownerID: OWNER + 1, solarSystemID: LOCAL, destroyedAtMs: now - 5 },
    ];
  });
  const result = getOwnedAssemblyMapProjection(OWNER, [LOCAL], id => id === LOCAL, true);
  assert.deepEqual([result.serverNowMs, result.nextRefreshAtMs], [now, now + 450]);
  assert.deepEqual(result.assets.map(({ itemID, status, position, lastAnchored, activeLaneCount }) =>
    [itemID, status, position?.x, lastAnchored, activeLaneCount]), [
    [1, "online", 1, undefined, undefined], [2, "producing", 2, undefined, 1],
    [3, "offline", 3, undefined, undefined], [4, "productionIdle", 4, undefined, undefined],
    [6, "unanchored", 7, true, undefined], [7, "destroyed", undefined, undefined, undefined],
  ]);
  assert.deepEqual(result.links.filter(link => link.kind === "production").map(link => [link.id, link.status]), [
    ["production:3:2", "active"], ["production:2:4", "active"],
  ]);
  assert.equal(getOwnedAssemblyMapProjection(OWNER, [LOCAL], id => id === LOCAL).links.some(link => link.kind === "production"), false);
});

function tribeFixture(t: import("node:test").TestContext, world: string) {
  const tribe = 98_001_000;
  const pilot = OWNER + 1;
  const outsider = OWNER + 2;
  const characterRepo = createTableRepository("service:character");
  const corporationRepo = createTableRepository("service:corporation");
  const write = (repo, table, path, data) => {
    const before = repo.read(table, path);
    assert.equal(repo.write(table, path, data).success, true);
    t.after(() => {
      if (before.success) repo.write(table, path, before.data);
      else repo.remove(table, path);
    });
  };
  write(corporationRepo, "corporations", `/records/${tribe}`, {
    corporationID: tribe, isNPC: false, creatorID: OWNER, createdAt: "134000000000010000",
  });
  const member = (id: number, corporationID = tribe, startDateTime = "134000000000010001") => ({
    accountId: id + 10, corporationID, startDateTime, suiTribeId: 100,
  });
  write(characterRepo, "characters", `/${OWNER}`, member(OWNER));
  write(characterRepo, "characters", `/${pilot}`, member(pilot));
  write(characterRepo, "characters", `/${outsider}`, member(outsider, 1_000_044));
  return {
    tribe, pilot, outsider,
    scope: (id = pilot, worldKey = world) => getTribeAssemblyMapScope(id, worldKey),
    share: (id: number, itemID: number, shared: boolean) =>
      setTribeAssemblyMapShare({ characterID: id, itemID, shared, worldKey: world }),
    join: (id: number, corporationID: number, startDate: string) => {
      assert.equal(characterRepo.write("characters", `/${id}`, member(id, corporationID, startDate)).success, true);
    },
  };
}

test("Tribe map uses current gameplay affiliation and grants explicit to this asset, world and membership", t => {
  const put = fixture(t);
  const { tribe, pilot, outsider, scope, share, join } = tribeFixture(t, "world-for-matched-tribe");
  put(1, NODE);
  put(2, NODE, { ownerID: tribe });
  put(3, NODE, { ownerID: pilot });
  const visible = () => scope()?.project(null, () => true).assets.map(row => row.itemID);
  const changed = (shared: boolean) => {
    const result = share(OWNER, 1, shared);
    assert.ok(result.success);
    return result.changed;
  };
  assert.equal(scope(outsider), null);
  assert.equal(share(outsider, 1, true).success, false);
  assert.equal(share(pilot, 1, true).success, false);
  assert.deepEqual(visible(), [2]);

  assert.deepEqual(share(OWNER, 1, true), { success: true, shared: true, changed: true, corporationID: tribe });
  assert.equal(changed(true), false);
  assert.deepEqual(visible(), [1, 2]);
  assert.equal(scope().canSeeAsTribeAsset(1), true);
  assert.equal(scope(OWNER).isSharedOwnedAsset(1), true);
  assert.equal(scope(OWNER).canSeeAsTribeAsset(1), false);
  assert.equal(scope(pilot, "another-world").canSeeAsTribeAsset(1), false);

  join(pilot, 1_000_044, "134000000000020000");
  assert.equal(scope(), null);
  join(pilot, tribe, "134000000000020001");
  assert.deepEqual(visible(), [1, 2]);
  join(OWNER, 1_000_044, "134000000000020002");
  assert.deepEqual(visible(), [2]);
  join(OWNER, tribe, "134000000000020003");
  assert.deepEqual(visible(), [2]);
  assert.equal(scope(OWNER).isSharedOwnedAsset(1), false);
  assert.equal(changed(true), true);
  assert.deepEqual(visible(), [1, 2]);
  assert.equal(changed(false), true);
  assert.equal(changed(false), false);
  assert.deepEqual(visible(), [2]);
});

test("Tribe map redacts an unshared Gate endpoint and omits unrelated context assets", t => {
  const put = fixture(t);
  const { pilot, scope, share } = tribeFixture(t, "world-for-tribe-route");
  put(1, GATE, { destinationGateID: 2, targetSolarSystemID: REMOTE });
  put(2, GATE, { systemID: REMOTE, destinationGateID: 1, targetSolarSystemID: LOCAL });
  put(3, NODE, { ownerID: pilot });
  assert.equal(share(OWNER, 1, true).success, true);
  const redacted = scope().project([LOCAL], () => true);
  assert.deepEqual(redacted.assets.map(row => row.itemID), [1]);
  assert.deepEqual(redacted.links, [{
    id: "gate:1", kind: "gate", sourceItemID: 1, sourceSystemID: LOCAL,
    destinationItemID: null, destinationSystemID: null, status: "unknown",
  }]);
  put(2, GATE, { systemID: REMOTE, destinationGateID: 0, targetSolarSystemID: 0 });
  assert.deepEqual(scope().project([LOCAL], () => true), redacted);
  put(2, GATE, { systemID: REMOTE, destinationGateID: 1, targetSolarSystemID: LOCAL });
  assert.equal(share(OWNER, 2, true).success, true);
  assert.deepEqual(scope().project([REMOTE], () => true).links.map(link => [link.id, link.sourceItemID, link.destinationItemID]), [
    ["gate:1:2", 2, 1],
  ]);
  assert.equal(scope().project(null, () => true).links.length, 1);
});
