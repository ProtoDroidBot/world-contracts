"use strict";

// Run with EVEJS_TEST_3712181_SMART_ASSEMBLY_CATALOG=1 through the isolated
// test runner against the exact 3712181 generated seed.
const assert = require("node:assert/strict");
const test = require("node:test");

const OWNER = 990371101;
const GUEST = 990371102;
const SYSTEM = 30000004;
const START = 1700000000000;
const SHIP = 82430;
const BERTH = 88070;
const BERTH_SITE = 91706;
const NETWORK_NODE = 88092;
const HEDGEHOG = 87033;
const LEGACY_REFUGE = 87097;
const LARGE_CRUDE_SILO = 88097;
const FIELD_STORAGE = 87566;
const TRANSPORT_SITE = 91713;
const DEFILED_CRUDE_MATTER = 89794;
const WRONG_MATERIAL = 84182;
const FALLBACK_IDS = [HEDGEHOG, LEGACY_REFUGE, 87568, 88084, 88095, 88096, LARGE_CRUDE_SILO, 88102, 88103, 88104];
const PORTABLE_SITES = new Map([[87160, 91751], [87161, 91752], [87162, 91753], [FIELD_STORAGE, 91756]]);
const HYBRID_TYPES = new Set([NETWORK_NODE, ...PORTABLE_SITES.keys()]);
const NODE_BUILD_RADIUS = 80_000;
const WRONG_TYPES = [84216, 87484, BERTH_SITE];
const ORIGIN = { x: 100_000_000_000, y: 200_000_000_000, z: 300_000_000_000 };
const ZERO_ROTATION = [0, 0, 0];

function ok(result, detail = "") {
  assert.equal(result.success, true, `${detail} ${result.errorMsg ?? ""} ${JSON.stringify(result.diagnostics ?? [])}`.trim());
  return result.data;
}

test("3712181 preserves Smart Assembly costs, ownership and identity across both placement modes", {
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
  const BeyonceService = require("../src/services/ship/beyonceService");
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
    for (const characterID of [OWNER, GUEST]) {
      for (const item of inventory.listOwnedItems(characterID)) inventory.removeInventoryItem(item.itemID, { removeContents: true });
      database.remove("characters", String(characterID));
    }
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
      construction_site_type_id: typeID === NETWORK_NODE ? TRANSPORT_SITE : Number(row.smartDeployable.constructionSite),
      construction_cost: row.smartDeployable.constructionCost,
      build_enabled: true,
      ...(HYBRID_TYPES.has(typeID) ? { uses_network_node_placement_mode: true } : {}),
    });
  }
  for (const typeID of FALLBACK_IDS) {
    assert.equal(rawRows.get(typeID).smartDeployable, undefined);
    expected.set(typeID, {
      type_id: typeID,
      construction_site_type_id: TRANSPORT_SITE,
      construction_cost: { [DEFILED_CRUDE_MATTER]: 1 },
      build_enabled: true,
    });
  }

  const scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  function attachPilot(characterID, position) {
    ok(database.write("characters", String(characterID), {
      characterID, accountId: 1, characterName: `Isolated Smart Assembly pilot ${characterID}`,
      corporationID: 1000442, solarSystemID: SYSTEM, stationID: null,
    }, { transient: true }));
    const ship = ok(inventory.createSpaceItemForCharacter(characterID, SYSTEM, SHIP, { position }));
    ok(inventory.setActiveShipForCharacter(characterID, ship.itemID));
    const session = {
      characterID, charid: characterID, clientID: characterID, accountID: 1, corporationID: 1000442,
      solarsystemid: SYSTEM, solarsystemid2: SYSTEM, shipid: ship.itemID, shipID: ship.itemID, shipTypeID: SHIP,
      compatibilityProfile: "frontier", clientBuild: 3712181, socket: { destroyed: false },
      sendNotification() { return true; }, sendSessionChange() { return true; },
    };
    assert.ok(scene.attachSession(session, ship, {
      broadcast: false, initialStateSent: true, initialBallparkVisualsSent: true,
      initialBallparkClockSynced: true, beyonceBound: true, emitSimClockRebase: false, spawnAsteroidBeltRats: false,
    }));
    return session;
  }
  const session = attachPilot(OWNER, ORIGIN);
  const guest = attachPilot(GUEST, { ...ORIGIN, z: ORIGIN.z + 1000 });
  const rpc = new DeploymentMgr();
  const beyonce = new BeyonceService();
  const find = itemID => inventory.findItemById(itemID);
  const ownedType = (typeID: number, pilot = session) =>
    inventory.listOwnedItems(pilot.characterID).filter(item => item.typeID === typeID);
  const catalog = () => rpc.Handle_get_local_smart_assembly_build_catalog([], session);
  const catalogRows = () => catalog().items.map(row => unwrapMarshalValue(row));
  const place = (typeID, coordinates, pilot = session) =>
    rpc.Handle_build_deployable([typeID, coordinates, ZERO_ROTATION], pilot);
  const siteDetails = (itemID, pilot = session) => rpc.Handle_get_local_construction_site_details([itemID], pilot);
  const siteRpc = (itemID, method, args = [], pilot = session) =>
    beyonce.Handle_CallComponentFromClient([itemID, "assemblyConstruction", method, args], pilot, {});
  const deposit = (itemID, cost, pilot = session) => siteRpc(itemID, "deposit_items", [pilot.shipID, cost], pilot);
  const cargo = (pilot = session) => inventory.listContainerItems(pilot.characterID, pilot.shipID, CARGO_HOLD);
  const grantCargo = (typeID, quantity, pilot = session) => ok(inventory.grantItemToCharacterLocation(
    pilot.characterID, pilot.shipID, CARGO_HOLD, typeID, quantity, { singleton: 0 },
  )).items[0];
  const grantCost = (cost, pilot = session) =>
    Object.entries<number>(cost).map(([typeID, quantity]) => grantCargo(Number(typeID), quantity, pilot));
  function assertRejected(operation, expectedMessage) {
    assert.throws(operation, error => {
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
  for (const row of rows) {
    assert.equal(inventory.getItemMetadata(row.type_id).categoryID, 22);
    assert.ok(row.construction_site_type_id > 0);
    assert.equal(inventory.getItemMetadata(row.construction_site_type_id).groupID, 5021);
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
  for (const typeID of [NETWORK_NODE, ...PORTABLE_SITES.keys()]) {
    const placement = ok(deployment.previewDeployablePlacement(session, typeID, [1800, 0, 0], ZERO_ROTATION));
    assert.equal(placement.directPlacement, true, `older profile deployment ${typeID}`);
  }
  config.clientBuild = session.clientBuild = 3712181;
  assert.deepEqual(catalogRows(), rows);
  for (const typeID of WRONG_TYPES) {
    assert.ok(!expected.has(typeID));
    assertRejected(() => place(typeID, [4000, 0, 0]), "This assembly cannot be deployed by the local Frontier server yet.");
  }

  const principal = templates.playerPrincipal(session);
  const template = ok(templates.saveConstructionTemplate(principal, {
    name: "Mixed Smart Assembly deployment",
    nodes: [
      { nodeID: "fallback", assemblyTypeID: HEDGEHOG, position: { x: 2400, y: 0, z: 0 }, placementMode: "constructionSite" },
      { nodeID: "berth", assemblyTypeID: BERTH, position: { x: 0, y: 1800, z: 0 }, placementMode: "constructionSite" },
      { nodeID: "field-storage", assemblyTypeID: FIELD_STORAGE, position: { x: -2300, y: 0, z: 0 }, placementMode: "auto" },
    ],
  }));
  t.after(() => templates.deleteConstructionTemplate(principal, template.templateID));

  const claimStock = grantCargo(DEFILED_CRUDE_MATTER, 1);
  const wrongStock = grantCargo(WRONG_MATERIAL, 1);
  const packRequirements = { [HEDGEHOG]: 11 };
  config.frontierClaimsPolicy = { buildingPackRequirements: packRequirements };
  assert.deepEqual(catalogRows().filter(row => !row.build_enabled).map(row => row.type_id), [HEDGEHOG]);
  assertRejected(() => place(HEDGEHOG, [2400, 0, 0]), "The required building pack has not been claimed.");
  const deniedTemplate = templates.previewConstructionTemplate(session, template.templateID, ORIGIN);
  assert.equal(deniedTemplate.success, false);
  assert.ok(deniedTemplate.diagnostics.some(row => row.code === "ASSEMBLY_TYPE_NOT_SUPPORTED" && row.nodeID === "fallback"));
  assert.equal(find(claimStock.itemID).stacksize, 1);
  assert.deepEqual(ownedType(TRANSPORT_SITE), []);

  config.frontierClaimsPolicy = { buildingPackRequirements: packRequirements, packEntitlements: { [OWNER]: [11] } };
  assert.deepEqual(catalogRows(), rows);
  const preview = ok(templates.previewConstructionTemplate(session, template.templateID, ORIGIN));
  assert.deepEqual(Object.fromEntries(preview.nodes.map(node => [
    node.nodeID, [node.resolvedPlacementMode, node.constructionCost],
  ])), {
    fallback: ["constructionSite", { [DEFILED_CRUDE_MATTER]: 1 }],
    berth: ["constructionSite", expected.get(BERTH).construction_cost],
    "field-storage": ["directAssembly", expected.get(FIELD_STORAGE).construction_cost],
  });
  t.after(() => templates._testing.previewTokens.delete(preview.previewToken));

  function constructSite(typeID, coordinates, { materialsReady = false, checkShortage = false } = {}) {
    const { construction_site_type_id: siteTypeID, construction_cost: cost } = expected.get(typeID);
    const raw = rawRows.get(typeID);
    const chain = raw.smartDeployable?.createOnChain === 1;
    if (!materialsReady && !checkShortage) grantCost(cost);
    const placement = ok(deployment.previewDeployablePlacement(session, typeID, coordinates, ZERO_ROTATION), String(typeID));
    assert.equal(placement.directPlacement, false);
    assert.equal(placement.definition.constructionSiteTypeID, siteTypeID);
    assert.equal(placement.definition.createOnChain, chain);
    assert.equal(placement.definition.durationSeconds, raw.activate.durationSeconds);
    assert.deepEqual(placement.definition.constructionCost, cost);

    const existingAssemblyCount = ownedType(typeID).length;
    const beforePlacement = cargo();
    assert.equal(place(typeID, coordinates), null);
    assert.deepEqual(cargo(), beforePlacement);
    assert.equal(ownedType(typeID).length, existingAssemblyCount);
    const [site] = ownedType(siteTypeID);
    assert.ok(site, `persisted construction site for ${typeID}`);
    assert.equal(site.locationID, SYSTEM);
    const siteEntity = scene.getEntityByID(site.itemID);
    assert.equal(siteEntity.typeID, siteTypeID);
    const persistedSite = ok(database.read("items", String(site.itemID)));
    assert.equal(persistedSite.typeID, siteTypeID);
    if (siteTypeID === TRANSPORT_SITE) {
      const target = inventory.getItemMetadata(typeID);
      assert.equal(site.itemName, target.name);
      assert.equal(siteEntity.graphicID, target.graphicID);
    }
    if (typeID === NETWORK_NODE) {
      const publicRender = rpc.Handle_get_local_construction_site_render_types([[site.itemID]], guest);
      assert.deepEqual(unwrapMarshalValue(publicRender), { [site.itemID]: NETWORK_NODE });
    }
    const state = deployment.readConstructionState(persistedSite);
    assert.equal(state.assemblyTypeID, typeID);
    assert.equal(state.assemblyStatus, deployment.ASSEMBLY_STATUS_UNDER_CONSTRUCTION);
    assert.equal(state.constructionSiteTypeID, siteTypeID);
    assert.equal(state.activationCompleteAtMs, 0);
    assert.deepEqual(state.constructionCost, cost);
    assert.deepEqual(unwrapMarshalValue(siteDetails(site.itemID)), {
      assembly_type_id: typeID,
      construction_site_type_id: siteTypeID,
      construction_cost: cost,
    });
    assert.equal(siteDetails(site.itemID, guest), null);
    assert.equal(siteDetails(site.itemID, { ...session, solarsystemid: SYSTEM + 1, solarsystemid2: SYSTEM + 1 }), null);
    assert.deepEqual(unwrapMarshalValue(siteRpc(site.itemID, "get_deposited_items_by_type")), {});
    assert.equal(deployment.completeConstruction(site.itemID).errorMsg, "CONSTRUCTION_MATERIALS_INCOMPLETE");
    assertRejected(() => deposit(site.itemID, cost, guest), "Construction deposit failed: CONSTRUCTION_SITE_ACCESS_DENIED");
    assertRejected(() => deposit(site.itemID, { [WRONG_MATERIAL]: 1 }),
      "Construction deposit failed: INVALID_CONSTRUCTION_MATERIAL");
    assert.deepEqual(cargo(), beforePlacement);
    assert.deepEqual(inventory.listContainerItems(OWNER, site.itemID), []);
    if (checkShortage) {
      assertRejected(() => deposit(site.itemID, cost), "Construction deposit failed: INSUFFICIENT_CONSTRUCTION_MATERIAL");
      assert.deepEqual(inventory.listContainerItems(OWNER, site.itemID), []);
      assert.deepEqual(cargo(), beforePlacement);
      grantCost(cost);
    }

    const materials = cargo().filter(item => Object.hasOwn(cost, item.typeID));
    assert.deepEqual(Object.fromEntries(materials.map(item => [item.typeID, item.stacksize])), cost);
    assert.equal(deposit(site.itemID, cost), null);
    assert.ok(materials.every(item => find(item.itemID) === null));
    assert.deepEqual(find(wrongStock.itemID), wrongStock);
    assert.equal(find(site.itemID).typeID, typeID);
    assert.equal(scene.getEntityByID(site.itemID).typeID, typeID);
    assert.equal(ownedType(typeID).length, existingAssemblyCount + 1);
    assert.deepEqual(ownedType(siteTypeID), []);
    assert.deepEqual(inventory.listContainerItems(OWNER, site.itemID), []);
    assert.equal(siteDetails(site.itemID), null);
    const built = deployment.readConstructionState(find(site.itemID));
    assert.equal(built.assemblyStatus, deployment.ASSEMBLY_STATUS_OFFLINE);
    assert.equal(built.completedAtMs, Date.now());
    assert.equal(built.activationCompleteAtMs, Date.now() + raw.activate.durationSeconds * 1000);
    return { itemID: site.itemID, activationTime: built.activationCompleteAtMs, chain };
  }

  function activate({ itemID, activationTime, chain }) {
    assert.equal(ok(deployment.completeAssemblyActivation(itemID, { session })).pending, true);
    const deadline = activationTime;
    t.mock.timers.setTime(deadline);
    scene.advanceClock(deadline);
    ok(deployment.completeAssemblyActivation(itemID, { session }));
    const state = deployment.readConstructionState(find(itemID));
    assert.equal(state.assemblyStatus, chain ? deployment.ASSEMBLY_STATUS_OFFLINE : deployment.ASSEMBLY_STATUS_ONLINE);
    assert.equal(state.activationCompleteAtMs, 0);
    assert.equal(ok(deployment.completeAssemblyActivation(itemID, { session })).alreadyComplete, true);
  }

  function constructDirect(typeID, coordinates, pilot = session) {
    const { construction_site_type_id: siteTypeID, construction_cost: cost } = expected.get(typeID);
    const raw = rawRows.get(typeID);
    const chain = raw.smartDeployable?.createOnChain === 1;
    const materials = grantCost(cost, pilot);
    const existingIDs = new Set(ownedType(typeID, pilot).map(item => item.itemID));
    const preview = ok(deployment.previewDeployablePlacement(pilot, typeID, coordinates, ZERO_ROTATION), String(typeID));
    assert.equal(preview.directPlacement, true);
    assert.deepEqual(preview.definition.constructionCost, cost);
    assert.equal(place(typeID, coordinates, pilot), null);
    assert.ok(materials.every(item => find(item.itemID) === null));
    assert.deepEqual(ownedType(siteTypeID, pilot), []);
    const created = ownedType(typeID, pilot).filter(item => !existingIDs.has(item.itemID));
    assert.equal(created.length, 1);
    const [assembly] = created;
    assert.equal(scene.getEntityByID(assembly.itemID).typeID, typeID);
    assert.equal(siteDetails(assembly.itemID, pilot), null);
    assert.deepEqual(inventory.listContainerItems(pilot.characterID, assembly.itemID), []);
    const state = deployment.readConstructionState(assembly);
    assert.equal(state.assemblyTypeID, typeID);
    assert.equal(state.assemblyStatus, deployment.ASSEMBLY_STATUS_OFFLINE);
    assert.equal(state.constructionSiteTypeID, 0);
    assert.deepEqual(state.constructionCost, cost);
    assert.equal(state.completedAtMs, Date.now());
    assert.equal(state.activationCompleteAtMs, Date.now() + raw.activate.durationSeconds * 1000);
    return { itemID: assembly.itemID, activationTime: state.activationCompleteAtMs, chain };
  }

  assert.deepEqual(ownedType(NETWORK_NODE), []);
  assertRejected(() => place(NETWORK_NODE, [0, -1800, 0]),
    "You do not have the required placement materials in your ship cargo or personal inventory.");
  assert.deepEqual(ownedType(TRANSPORT_SITE), []);
  const node = constructDirect(NETWORK_NODE, [0, -1800, 0]);
  assert.equal(node.chain, true);
  activate(node);

  const coveredPreview = ok(templates.previewConstructionTemplate(session, template.templateID, ORIGIN));
  assert.equal(coveredPreview.nodes.find(node => node.nodeID === "field-storage").resolvedPlacementMode, "constructionSite");
  t.after(() => templates._testing.previewTokens.delete(coveredPreview.previewToken));
  assert.deepEqual(ownedType(NETWORK_NODE, guest), []);
  constructDirect(FIELD_STORAGE, [1000, 1000, 0], guest);

  const secondNode = constructSite(NETWORK_NODE, [-10_000, 0, 0]);
  assert.equal(secondNode.chain, true);
  const built = new Map<number, ReturnType<typeof constructSite>>();
  const insideTypes = [...FALLBACK_IDS, ...PORTABLE_SITES.keys()]
    .filter(typeID => typeID !== FIELD_STORAGE && typeID !== LEGACY_REFUGE);
  for (const [index, typeID] of insideTypes.entries()) {
    built.set(typeID, constructSite(typeID, [(index + 1) * 4000, 0, 0], {
      materialsReady: typeID === HEDGEHOG,
    }));
  }
  for (const [typeID, siteTypeID] of PORTABLE_SITES) assert.equal(expected.get(typeID).construction_site_type_id, siteTypeID);

  assert.equal(config.frontierLocalShipyardEnabled, false);
  const berthCost = { 89088: 1, 89089: 20 };
  assert.deepEqual(expected.get(BERTH), {
    type_id: BERTH, construction_site_type_id: BERTH_SITE, construction_cost: berthCost, build_enabled: true,
  });
  assert.equal(constructSite(BERTH, [0, 1800, 0]).chain, true);

  const anchorPosition = find(node.itemID).spaceState.position;
  const inclusiveEdge = { ...anchorPosition, x: anchorPosition.x + NODE_BUILD_RADIUS };
  const outsideEdge = { ...anchorPosition, x: anchorPosition.x - NODE_BUILD_RADIUS - 1 };
  function approachBoundary(point) {
    ok(space.teleportSessionShipToPoint(session, { ...point, z: point.z + 1000 }, {
      direction: { x: 1, y: 0, z: 0 }, refreshOwnerSession: false,
    }));
  }
  // Use opposite sides of the same node so the two boundary sites do not overlap.
  approachBoundary(inclusiveEdge);
  const insideStorage = constructSite(FIELD_STORAGE, inclusiveEdge);
  approachBoundary(outsideEdge);
  constructDirect(FIELD_STORAGE, outsideEdge);
  constructSite(LEGACY_REFUGE, { ...outsideEdge, x: outsideEdge.x - 1500 }, { checkShortage: true });
  const secondDirectPosition = { ...outsideEdge, x: outsideEdge.x - 4500 };
  approachBoundary(secondDirectPosition);
  const secondDirectNode = constructDirect(NETWORK_NODE, secondDirectPosition);
  assert.equal(secondDirectNode.chain, true);
  const otherFieldTypes = [...PORTABLE_SITES.keys()].filter(typeID => typeID !== FIELD_STORAGE);
  for (const [index, typeID] of otherFieldTypes.entries()) {
    const uncoveredPosition = { ...outsideEdge, x: outsideEdge.x - 9000 - index * 4000 };
    approachBoundary(uncoveredPosition);
    constructDirect(typeID, uncoveredPosition);
  }
  for (const assembly of [built.get(HEDGEHOG), insideStorage, built.get(LARGE_CRUDE_SILO)]) {
    assert.equal(assembly.chain, false);
    activate(assembly);
  }

  const oldRefuge = ok(inventory.createSpaceItemForCharacter(OWNER, SYSTEM, LEGACY_REFUGE, {
    position: { ...ORIGIN, x: ORIGIN.x - 5500 },
    customInfo: deployment._testing.writeConstructionState(null, {
      assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE, assemblyTypeID: LEGACY_REFUGE,
      constructionCost: { [DEFILED_CRUDE_MATTER]: 1 }, constructionSiteTypeID: 0,
      ownerID: OWNER, solarSystemID: SYSTEM, completedAtMs: START, durationSeconds: 10,
    }),
  }));
  ok(space.spawnDynamicInventoryEntity(SYSTEM, oldRefuge.itemID, { broadcast: false }));
  const record = deployment.getAssemblyRecord(oldRefuge.itemID);
  assert.equal(record.assemblyTypeID, LEGACY_REFUGE);
  assert.equal(record.constructionSiteTypeID, 0);
  assert.equal(record.assemblyStatus, deployment.ASSEMBLY_STATUS_ONLINE);
  assert.equal(scene.getEntityByID(oldRefuge.itemID).typeID, LEGACY_REFUGE);
  assert.equal(ok(deployment.completeAssemblyActivation(oldRefuge.itemID, { session })).alreadyComplete, true);
  assert.equal(siteDetails(oldRefuge.itemID), null);
  assertRejected(() => deposit(oldRefuge.itemID, { [DEFILED_CRUDE_MATTER]: 1 }),
    "Construction deposit failed: CONSTRUCTION_ALREADY_COMPLETE");
});
