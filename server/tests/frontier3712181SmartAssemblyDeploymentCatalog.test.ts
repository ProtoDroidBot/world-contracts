"use strict";

// Run with EVEJS_TEST_3712181_SMART_ASSEMBLY_CATALOG=1 through the isolated
// test runner against the exact 3712181 generated seed.
const assert = require("node:assert/strict");
const test = require("node:test");

const OWNER = 990371101;
const SYSTEM = 30000004;
const START = 1700000000000;
const SHIP = 82430;
const BERTH = 88070;
const BERTH_SITE = 91706;
const NETWORK_NODE = 88092;
const HEDGEHOG = 87033;
const LARGE_CRUDE_SILO = 88097;
const DEFILED_CRUDE_MATTER = 89794;
const FALLBACK_IDS = [HEDGEHOG, 87097, 87568, 88084, 88095, 88096, LARGE_CRUDE_SILO, 88102, 88103, 88104];
const DIRECT_IDS = new Set([NETWORK_NODE, 87160, 87161, 87162, 87566, ...FALLBACK_IDS]);
const WRONG_TYPES = [84216, 87484, BERTH_SITE];
const ORIGIN = { x: 100_000_000_000, y: 200_000_000_000, z: 300_000_000_000 };
const ZERO_ROTATION = [0, 0, 0];

function ok(result, detail = "") {
  assert.equal(result.success, true, `${detail} ${result.errorMsg ?? ""} ${JSON.stringify(result.diagnostics ?? [])}`.trim());
  return result.data;
}

test("3712181 exposes 49 approved Smart Assembly deployments with stock and local construction costs", {
  skip: process.env.EVEJS_TEST_3712181_SMART_ASSEMBLY_CATALOG !== "1",
}, t => {
  t.mock.timers.enable({ apis: ["Date"], now: START });
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const space = require("../src/space/runtime");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const templates = require("../src/services/frontier/smartAssemblyConstructionTemplateRuntime");
  const DeploymentMgr = require("../src/services/frontier/deploymentMgrService");
  const { TABLE, readStaticRows } = require("../src/services/_shared/referenceData");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const { CARGO_HOLD } = inventory.ITEM_FLAGS;
  const previousScene = space.scenes.get(SYSTEM);
  const previousConfig = {
    clientBuild: config.clientBuild,
    clientCompatibilityProfile: config.clientCompatibilityProfile,
    frontierClaimsPolicy: config.frontierClaimsPolicy,
    frontierLocalShipyardEnabled: config.frontierLocalShipyardEnabled,
  };
  Object.assign(config, {
    clientBuild: 3712181,
    clientCompatibilityProfile: "frontier",
    frontierClaimsPolicy: {},
    frontierLocalShipyardEnabled: false,
  });
  t.after(() => {
    deployment._testing.clearCompletionTimers();
    deployment._testing.clearPendingAssemblyTransitions();
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    for (const item of inventory.listOwnedItems(OWNER)) inventory.removeInventoryItem(item.itemID, { removeContents: true });
    database.remove("characters", String(OWNER));
    Object.assign(config, previousConfig);
  });

  const rawRows = new Map<number, any>(readStaticRows(TABLE.SPACE_COMPONENTS_BY_TYPE)
    .map(row => [Number(row.typeID ?? row._key), row]));
  const authored = [...rawRows].filter(([, row]) => Object.keys(row.smartDeployable?.constructionCost ?? {}).length);
  assert.equal(authored.length, 39);
  const expected = new Map<number, any>();
  for (const [typeID, row] of authored) {
    expected.set(typeID, {
      type_id: typeID,
      construction_site_type_id: DIRECT_IDS.has(typeID) ? 0 : Number(row.smartDeployable.constructionSite),
      construction_cost: row.smartDeployable.constructionCost,
      build_enabled: true,
    });
  }
  for (const typeID of FALLBACK_IDS) {
    assert.equal(rawRows.get(typeID).smartDeployable, undefined);
    expected.set(typeID, {
      type_id: typeID,
      construction_site_type_id: 0,
      construction_cost: { [DEFILED_CRUDE_MATTER]: 1 },
      build_enabled: true,
    });
  }

  ok(database.write("characters", String(OWNER), {
    characterID: OWNER, accountId: 1, characterName: "Isolated Smart Assembly catalog",
    corporationID: 1000442, solarSystemID: SYSTEM, stationID: null,
  }, { transient: true }));
  const ship = ok(inventory.createSpaceItemForCharacter(OWNER, SYSTEM, SHIP, { position: ORIGIN }));
  ok(inventory.setActiveShipForCharacter(OWNER, ship.itemID));
  // The completed player-owned node lets the direct placements spread beyond
  // the portable build radius without overlapping their footprints.
  ok(inventory.createSpaceItemForCharacter(OWNER, SYSTEM, NETWORK_NODE, {
    position: { ...ORIGIN, y: ORIGIN.y - 10_000 },
    customInfo: deployment._testing.writeConstructionState(null, {
      assemblyStatus: deployment.ASSEMBLY_STATUS_OFFLINE, assemblyTypeID: NETWORK_NODE,
      ownerID: OWNER, solarSystemID: SYSTEM, completedAtMs: START,
    }),
  }));
  const scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  const session = {
    characterID: OWNER, charid: OWNER, clientID: OWNER, accountID: 1, corporationID: 1000442,
    solarsystemid: SYSTEM, solarsystemid2: SYSTEM, shipid: ship.itemID, shipID: ship.itemID, shipTypeID: SHIP,
    compatibilityProfile: "frontier", clientBuild: 3712181, socket: { destroyed: false },
    sendNotification() { return true; }, sendSessionChange() { return true; },
  };
  assert.ok(scene.attachSession(session, ship, {
    broadcast: false, initialStateSent: true, initialBallparkVisualsSent: true,
    initialBallparkClockSynced: true, beyonceBound: true, emitSimClockRebase: false, spawnAsteroidBeltRats: false,
  }));
  const rpc = new DeploymentMgr();
  const find = itemID => inventory.findItemById(itemID);
  const ownedType = (typeID: number) => inventory.listOwnedItems(OWNER).filter(item => item.typeID === typeID);
  const catalog = () => rpc.Handle_get_local_smart_assembly_build_catalog([], session);
  const catalogRows = () => catalog().items.map(row => unwrapMarshalValue(row));
  const place = (typeID, offset) => rpc.Handle_build_deployable([typeID, offset, ZERO_ROTATION], session);
  const grantCargo = (typeID, quantity) => ok(inventory.grantItemToCharacterLocation(
    OWNER, ship.itemID, CARGO_HOLD, typeID, quantity, { singleton: 0 },
  )).items[0];
  function assertPlacementRejected(typeID, offset, expectedMessage) {
    assert.throws(() => place(typeID, offset), error => {
      const [code, payload] = error?.machoErrorResponse?.payload?.header?.[1] ?? [];
      assert.equal(code, "CustomNotify");
      assert.equal(unwrapMarshalValue(payload).notify, expectedMessage);
      return true;
    });
  }

  assert.equal(rpc.Handle_get_local_smart_assembly_build_catalog([], {}), null);
  const rows = catalogRows();
  assert.equal(rows.length, 49);
  assert.deepEqual(new Map(rows.map(row => [row.type_id, row])), expected);
  assert.deepEqual(new Set(rows.filter(row => row.construction_site_type_id === 0).map(row => row.type_id)), DIRECT_IDS);
  assert.equal(rows.filter(row => row.construction_site_type_id > 0).length, 34);
  for (const row of rows) {
    assert.equal(inventory.getItemMetadata(row.type_id).categoryID, 22);
    for (const [id, quantity] of Object.entries<number>(row.construction_cost)) {
      assert.equal(inventory.getItemMetadata(Number(id)).published, true);
      assert.ok(Number.isSafeInteger(quantity) && quantity > 0);
    }
  }

  config.clientBuild = session.clientBuild = 3693609;
  assert.equal(catalog(), null);
  for (const typeID of FALLBACK_IDS) {
    assert.ok(!deployment.getBuildDefinition(typeID), `older profile fallback ${typeID}`);
    assert.equal(deployment.previewDeployablePlacement(session, typeID, [4000, 0, 0], ZERO_ROTATION).errorMsg,
      "ASSEMBLY_TYPE_NOT_SUPPORTED");
  }
  config.clientBuild = session.clientBuild = 3712181;
  assert.deepEqual(catalogRows(), rows);
  for (const typeID of WRONG_TYPES) {
    assert.ok(!expected.has(typeID));
    assertPlacementRejected(typeID, [4000, 0, 0], "This assembly cannot be deployed by the local Frontier server yet.");
  }

  const principal = templates.playerPrincipal(session);
  const template = ok(templates.saveConstructionTemplate(principal, {
    name: "Mixed Smart Assembly deployment",
    nodes: [
      { nodeID: "direct", assemblyTypeID: HEDGEHOG, position: { x: 4000, y: 0, z: 0 }, placementMode: "directAssembly" },
      { nodeID: "site", assemblyTypeID: BERTH, position: { x: 0, y: 1800, z: 0 }, placementMode: "constructionSite" },
    ],
  }));
  t.after(() => templates.deleteConstructionTemplate(principal, template.templateID));

  const stock = grantCargo(DEFILED_CRUDE_MATTER, FALLBACK_IDS.length);
  const packRequirements = { [HEDGEHOG]: 11 };
  config.frontierClaimsPolicy = { buildingPackRequirements: packRequirements };
  assert.deepEqual(catalogRows().filter(row => !row.build_enabled).map(row => row.type_id), [HEDGEHOG]);
  assertPlacementRejected(HEDGEHOG, [4000, 0, 0], "The required building pack has not been claimed.");
  const deniedTemplate = templates.previewConstructionTemplate(session, template.templateID, ORIGIN);
  assert.equal(deniedTemplate.success, false);
  assert.ok(deniedTemplate.diagnostics.some(row => row.code === "ASSEMBLY_TYPE_NOT_SUPPORTED" && row.nodeID === "direct"));
  assert.equal(find(stock.itemID).stacksize, FALLBACK_IDS.length);
  assert.deepEqual(ownedType(HEDGEHOG), []);

  config.frontierClaimsPolicy = { buildingPackRequirements: packRequirements, packEntitlements: { [OWNER]: [11] } };
  assert.deepEqual(catalogRows(), rows);
  const preview = ok(templates.previewConstructionTemplate(session, template.templateID, ORIGIN));
  assert.deepEqual(Object.fromEntries(preview.nodes.map(node => [
    node.nodeID, [node.resolvedPlacementMode, node.constructionCost],
  ])), {
    direct: ["directAssembly", { [DEFILED_CRUDE_MATTER]: 1 }],
    site: ["constructionSite", expected.get(BERTH).construction_cost],
  });
  t.after(() => templates._testing.previewTokens.delete(preview.previewToken));

  const built = new Map<number, number>();
  for (const [index, typeID] of FALLBACK_IDS.entries()) {
    const offset = [(index + 1) * 4000, 0, 0];
    const placement = ok(deployment.previewDeployablePlacement(session, typeID, offset, ZERO_ROTATION), String(typeID));
    assert.equal(placement.directPlacement, true);
    assert.equal(placement.definition.createOnChain, false);
    assert.equal(placement.definition.durationSeconds, rawRows.get(typeID).activate.durationSeconds);
    assert.deepEqual(placement.definition.constructionCost, { [DEFILED_CRUDE_MATTER]: 1 });
    assert.equal(find(stock.itemID).stacksize, FALLBACK_IDS.length - index);
    assert.equal(place(typeID, offset), null);
    assert.equal(find(stock.itemID)?.stacksize ?? 0, FALLBACK_IDS.length - index - 1);
    const owned = ownedType(typeID);
    assert.equal(owned.length, 1);
    const [assembly] = owned;
    built.set(typeID, assembly.itemID);
    assert.equal(scene.getEntityByID(assembly.itemID).typeID, typeID);
    assert.equal(assembly.locationID, SYSTEM);
    const state = deployment.readConstructionState(assembly);
    assert.equal(state.assemblyTypeID, typeID);
    assert.equal(state.constructionSiteTypeID, 0);
    assert.deepEqual(state.constructionCost, { [DEFILED_CRUDE_MATTER]: 1 });
    assert.equal(state.assemblyStatus, deployment.ASSEMBLY_STATUS_OFFLINE);
    assert.equal(state.activationCompleteAtMs, START + rawRows.get(typeID).activate.durationSeconds * 1000);
  }
  assert.equal(find(stock.itemID), null);
  assertPlacementRejected(HEDGEHOG, [-4000, 0, 0],
    "You do not have the required placement materials in your ship cargo or personal inventory.");
  assert.equal(ownedType(HEDGEHOG).length, 1);

  for (const typeID of [HEDGEHOG, LARGE_CRUDE_SILO]) {
    const itemID = built.get(typeID);
    const deadline = deployment.readConstructionState(find(itemID)).activationCompleteAtMs;
    assert.equal(ok(deployment.completeAssemblyActivation(itemID, { session })).pending, true);
    t.mock.timers.setTime(deadline);
    scene.advanceClock(deadline);
    ok(deployment.completeAssemblyActivation(itemID, { session }));
    const state = deployment.readConstructionState(find(itemID));
    assert.equal(state.assemblyStatus, deployment.ASSEMBLY_STATUS_ONLINE);
    assert.equal(state.activationCompleteAtMs, 0);
    assert.equal(ok(deployment.completeAssemblyActivation(itemID, { session })).alreadyComplete, true);
  }

  assert.equal(config.frontierLocalShipyardEnabled, false);
  const berthCost = { 89088: 1, 89089: 20 };
  assert.deepEqual(expected.get(BERTH), {
    type_id: BERTH, construction_site_type_id: BERTH_SITE, construction_cost: berthCost, build_enabled: true,
  });
  assert.equal(place(BERTH, [0, 1800, 0]), null);
  const [site] = ownedType(BERTH_SITE);
  assert.ok(site);
  assert.equal(deployment.readConstructionState(site).assemblyStatus, deployment.ASSEMBLY_STATUS_UNDER_CONSTRUCTION);
  assert.deepEqual(deployment.readConstructionState(site).constructionCost, berthCost);
  for (const [materialID, quantity] of Object.entries(berthCost)) grantCargo(Number(materialID), quantity);
  assert.deepEqual(ok(deployment.depositItems(session, site.itemID, ship.itemID, berthCost)), berthCost);
  assert.equal(find(site.itemID).typeID, BERTH);
});
