import assert from "node:assert/strict";
import test from "node:test";

const reference = require("../src/services/_shared/referenceData");
const OWNER = 140000003;
const LOCAL = 30000004;
const REMOTE = 30000005;
const NODE = 88092;
const ASSEMBLY = 77917;
const GATE = 84955;
const CATAPULT = 95627;

const originalStaticRows = reference.readStaticRows;
test.mock.method(reference, "readStaticRows", table => {
  if (table === reference.TABLE.SPACE_COMPONENTS_BY_TYPE) {
    return [NODE, ASSEMBLY, GATE, CATAPULT].map(typeID => ({
      typeID, smartDeployable: { createOnChain: 1, constructionCost: { 34: 1 }, constructionSite: 91712 },
      ...(typeID === GATE || typeID === CATAPULT ? { smartGate: { range: 2 } } : {}),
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

function fixture(t: import("node:test").TestContext) {
  const rows = new Map<number, any>();
  deployment._testing.clearBuildDefinitionCache();
  t.after(() => deployment._testing.clearBuildDefinitionCache());
  t.mock.property(config, "clientBuild", 3712181);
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
    return [...rows.values()].filter(item => item.ownerID === id && item.locationID === location && item.flagID === flag);
  });
  t.mock.method(itemStore, "findItemById", (id, options) => {
    assert.equal(options.readOnly, true);
    return rows.get(id) ?? null;
  });
  t.mock.method(itemStore, "updateInventoryItem", () => assert.fail("map read must not update inventory"));
  t.mock.method(fuel, "settleNetworkNodeFuel", () => assert.fail("map read must not settle fuel"));
  t.mock.method(energy, "reconcileNetworkNodeEnergy", () => assert.fail("map read must not reconcile power"));
  return (itemID: number, typeID: number, options: Record<string, any> = {}) => {
    const { ownerID = OWNER, systemID = LOCAL, status = 1, categoryID = 22, binding, quantity = 10, relocation, ...route } = options;
    rows.set(itemID, {
      itemID, typeID, ownerID, categoryID, locationID: systemID, flagID: 0,
      spaceState: { systemID, mode: "STOP", position: { x: itemID, y: 0, z: 0 } },
      customInfo: JSON.stringify({
        evejsFrontierConstruction: { ownerID, solarSystemID: systemID, assemblyTypeID: typeID, assemblyStatus: status, ...route },
        ...(typeID === NODE ? { evejsFrontierNetworkNodeFuel: { typeID: 88335, quantity, burnUpdatedAtMs: Date.now() } } : {}),
        ...(binding ? { evejsFrontierEnergy: { networkNodeID: binding, autoConnect: false } } : {}),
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
