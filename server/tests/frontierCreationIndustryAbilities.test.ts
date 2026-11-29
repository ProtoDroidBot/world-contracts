"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const config = require("../src/config");
const database = require("../src/gameStore");
const itemStore = require("../src/services/inventory/itemStore");
const spaceRuntime = require("../src/space/runtime");
const creationRuntime = require("../src/services/frontier/creationRuntime");
const creationAbilityRuntime = require("../src/services/frontier/creationAbilityRuntime");
const industryRuntime = require("../src/services/frontier/industryRuntime");
const industryBlueprints = require("../src/services/frontier/industryBlueprints");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const CreationService = require("../src/services/frontier/creationService");
const {
  registerCreationIndustryAbilityHandlers,
} = require("../src/services/frontier/creationIndustryAbilityHandlers");

const OWNER_ID = 140000003;
const OTHER_OWNER_ID = 140000002;
const SYSTEM_ID = 30000004;
const STATION_ID = 64000001;
const CREATION_TYPE_ID = 95276;
const REFUGE_TYPE_ID = 97521;
const PRINTER_TYPE_ID = 95302;
const PROCESSOR_TYPE_ID = 95486;
const PRINTER_BLUEPRINT_ID = 1510;
const PROCESSOR_BLUEPRINT_ID = 1497;
const CARGO_FLAG = itemStore.ITEM_FLAGS.CARGO_HOLD;

const INDUSTRY_ABILITIES = [
  "industry_load_blueprint",
  "industry_start_production",
  "industry_discontinue_production",
  "industry_deposit_input",
  "industry_withdraw_input",
  "industry_withdraw_output",
  "industry_withdraw_to_jettison_input",
  "industry_withdraw_to_jettison_output",
];

function grant(ownerID, locationID, flagID, typeID, quantity, options = {}) {
  const result = itemStore.grantItemsToCharacterLocation(
    ownerID,
    locationID,
    flagID,
    [{ itemType: typeID, quantity, options }],
  );
  assert.equal(result.success, true, result.errorMsg);
  return result.data.items[0];
}

function totalAt(ownerID, locationID, flagID, typeID) {
  return itemStore.listContainerItems(ownerID, locationID, flagID)
    .filter(item => Number(item.typeID) === Number(typeID))
    .reduce((sum, item) => sum + Number(item.singleton ? 1 : item.stacksize), 0);
}

function invoke(service, fixture, module, ability, kwargs = {}) {
  const result = service.Handle_activate_ability(
    [fixture.ship.itemID, module.itemID, ability],
    fixture.session,
    kwargs,
  );
  return result === false ? false : unwrapMarshalValue(result);
}

function assertCreationError(callback, reason) {
  assert.throws(callback, (error) => {
    const header = error?.machoErrorResponse?.payload?.header;
    assert.equal(
      header?.[0]?.value,
      "frontier.creation.common.errors.CreationError",
    );
    assert.deepEqual(header?.[1], [reason]);
    return true;
  });
}

function fixture(t, { docked = false, keepBuild = false } = {}) {
  registerCreationIndustryAbilityHandlers();
  const locationID = docked ? STATION_ID : SYSTEM_ID;
  const refuge = require("../src/services/frontier/creationStaticData").getCreationTemplate(REFUGE_TYPE_ID);
  const refugeModules = new Set(refuge?.interior_modules?.map(module => module.type_id));
  const shipTypeID = refugeModules.has(PRINTER_TYPE_ID) && refugeModules.has(PROCESSOR_TYPE_ID) ? REFUGE_TYPE_ID : CREATION_TYPE_ID;
  const ship = grant(OWNER_ID, locationID, docked ? itemStore.ITEM_FLAGS.HANGAR : 0,
    shipTypeID, 1, { individualItems: true, singleton: 1 });
  const ensured = creationRuntime.ensureCreationState(ship, OWNER_ID);
  assert.equal(ensured.success, true, ensured.errorMsg);
  const printer = ensured.data.state.modules.find(module => module.typeID === PRINTER_TYPE_ID);
  const processor = ensured.data.state.modules.find(module => module.typeID === PROCESSOR_TYPE_ID);
  assert.ok(printer, "Creation template must contain an Emergency Printer");
  assert.ok(processor, "Creation template must contain a Material Processor");
  for (const module of [printer, processor]) {
    assert.equal(
      creationRuntime.isCreationModuleOnline(itemStore.findItemById(module.itemID)),
      false,
      "template facilities await manual onlining",
    );
    const online = creationRuntime.setCreationModuleOnlineState(
      itemStore.findItemById(ship.itemID), OWNER_ID, module.itemID, true,
    );
    assert.equal(online.success, true, online.errorMsg);
  }
  const notifications: any[] = [];
  const session: Record<string, any> = {
    characterID: OWNER_ID,
    charid: OWNER_ID,
    shipid: ship.itemID,
    locationid: locationID,
    sendNotification(...args) { notifications.push(args); },
    ...(docked ? { stationid: STATION_ID, stationid2: STATION_ID } : {
      solarsystemid: SYSTEM_ID,
      solarsystemid2: SYSTEM_ID,
      _space: { shipID: ship.itemID, systemID: SYSTEM_ID },
    }),
  };
  if (!docked) {
    t.mock.method(spaceRuntime, "getEntity", (_session, itemID) =>
      Number(itemID) === Number(ship.itemID) ? {
        kind: "ship", itemID: ship.itemID, position: { x: 0, y: 0, z: 0 },
      } : null);
  }
  if (!keepBuild) {
    const previous = { clientCompatibilityProfile: config.clientCompatibilityProfile, clientBuild: config.clientBuild };
    Object.assign(config, { clientCompatibilityProfile: "frontier", clientBuild: 3502403 });
    t.after(() => { Object.assign(config, previous); });
  }
  return { ship, printer, processor, session, notifications };
}

function optionalIndustryFixture(t, blueprintID, extra: Record<number, number> = {}) {
  const previousProfile = { clientCompatibilityProfile: config.clientCompatibilityProfile, clientBuild: config.clientBuild };
  Object.assign(config, { clientCompatibilityProfile: "frontier", clientBuild: 3712181 });
  t.after(() => { Object.assign(config, previousProfile); });
  registerCreationIndustryAbilityHandlers();
  // The optional pilot existed only on 3712181. Restore its pre-cutover
  // admission while paying the fixture job, then use the real cutover gate.
  const getBlueprint = industryBlueprints.getBlueprintForFacility;
  const getSelected = industryBlueprints.getSelectedBlueprint;
  const previousPicker = t.mock.method(industryBlueprints, "getBlueprintForFacility", (typeID, id) =>
    typeID === PRINTER_TYPE_ID ? industryBlueprints.getStoredBlueprintForFacility(typeID, id) : getBlueprint(typeID, id));
  const previousSelection = t.mock.method(industryBlueprints, "getSelectedBlueprint", (item, laneID, options) =>
    item.typeID === PRINTER_TYPE_ID ? getSelected(item, laneID) : getSelected(item, laneID, options));
  const cutOver = () => {
    previousPicker.mock.restore();
    previousSelection.mock.restore();
  };
  const blueprint = industryBlueprints.getStoredBlueprintForFacility(PRINTER_TYPE_ID, blueprintID);
  const registry = require("../src/services/inventory/itemTypeRegistry");
  const staticData = require("../src/services/frontier/creationStaticData");
  if (staticData.getCreationTemplate(REFUGE_TYPE_ID)?.interior_modules?.some(module => module.type_id === PRINTER_TYPE_ID)) {
    const f = fixture(t, { docked: true, keepBuild: true });
    const inputs = Object.fromEntries(Object.values<any>(blueprint.inputs).map(slot => {
      const quantity = slot.quantity_per_run + (extra[slot.type_id] ?? 0);
      const stock = grant(OWNER_ID, f.ship.itemID, CARGO_FLAG, slot.type_id, quantity);
      return [stock.itemID, quantity];
    }));
    return { ...f, inputs, blueprint, cutOver };
  }
  const shipTypeID = 95735;
  const shipID = 5000008001;
  const printerID = shipID + 1;
  const layout = { 0: { type_id: 97291, position: [0, 5, 5], rotation: [0, 0, 0, 1] } };
  const catalog = require("../src/services/frontier/data/chemistry3712181.json");
  registry._setEntriesForTests([...catalog.types, { typeID: shipTypeID, categoryID: 6, name: "Fixture Creation" }]);
  const read = database.read.bind(database);
  t.mock.method(database, "read", (table, key, ...args) => {
    if (table === "creationTemplates" && key === "/") {
      return { success: true, data: { templates: [{ typeID: shipTypeID, parts: layout }] } };
    }
    if (table === "creationModules" && key === "/") {
      return { success: true, data: { modules: [{ typeID: PRINTER_TYPE_ID, behavior: "industry" }] } };
    }
    return read(table, key, ...args);
  });
  const tableExists = database.tableExists.bind(database);
  t.mock.method(database, "tableExists", name => ["creationTemplates", "creationModules"].includes(name) || tableExists(name));
  const storage = require("../src/services/frontier/smartStorageUnitRuntime");
  t.mock.method(storage, "getShipCargoCapacity", () => 1000);
  const isOnline = creationRuntime.isCreationModuleOnline;
  t.mock.method(creationRuntime, "isCreationModuleOnline", item => item?.itemID === printerID
    ? item.moduleState?.online === true : isOnline(item));
  staticData.resetCreationStaticDataForTests();
  const previous = itemStore.getAllItems();
  const rows = { ...previous };
  const addItem = options => {
    const item = itemStore.buildInventoryItem({ ownerID: OWNER_ID, ...options });
    rows[item.itemID] = item;
    return item;
  };
  const printer = addItem({ itemID: printerID, typeID: PRINTER_TYPE_ID, locationID: shipID,
    flagID: creationRuntime.CREATION_FITTING_FLAG_ID, singleton: 1, moduleState: { online: true } });
  const ship = addItem({ itemID: shipID, typeID: shipTypeID, locationID: STATION_ID,
    flagID: itemStore.ITEM_FLAGS.HANGAR, singleton: 1, customInfo: JSON.stringify({
      [creationRuntime.CREATION_STATE_KEY]: { templateTypeID: shipTypeID,
        modules: [{ itemID: printerID, typeID: PRINTER_TYPE_ID }],
        interiorPlacements: [{ itemID: printerID, partID: 0, x: 1, y: 6, z: 0 }] },
    }) });
  const inputs = {};
  for (const [index, slot] of Object.values<any>(blueprint.inputs).entries()) {
    const quantity = slot.quantity_per_run + (extra[slot.type_id] ?? 0);
    const item = addItem({ itemID: printerID + index + 1, typeID: slot.type_id,
      locationID: shipID, flagID: CARGO_FLAG, quantity });
    inputs[item.itemID] = quantity;
  }
  assert.equal(itemStore._writeItemsForTest(rows), true);
  t.after(() => {
    itemStore._writeItemsForTest(previous);
    staticData.resetCreationStaticDataForTests();
    registry._setEntriesForTests(null);
  });
  const session = { characterID: OWNER_ID, shipid: shipID, stationid: STATION_ID, locationid: STATION_ID,
    sendNotification() {} };
  return { ship, printer, session, inputs, blueprint, cutOver };
}

function loadPreviousBlueprint(service, fixture, order) {
  const build = config.clientBuild;
  config.clientBuild = 3502403;
  try {
    return invoke(service, fixture, fixture.printer, "industry_load_blueprint", order);
  } finally {
    config.clientBuild = build;
  }
}

test("Creation Industry modules advertise every native modular-facility ability", t => {
  const f = fixture(t);
  for (const module of [f.printer, f.processor]) {
    const abilities = creationRuntime.getCreationModuleAbilities(module.typeID);
    for (const ability of INDUSTRY_ABILITIES) {
      assert.ok(abilities.includes(ability), `${module.typeID} omitted ${ability}`);
      assert.ok(creationAbilityRuntime.resolveCreationAbilityHandler("industry", ability));
    }
  }
});

test("Emergency Printer loads, deposits, starts, discontinues, completes and withdraws through creation.activate_ability", t => {
  const f = fixture(t);
  const service = new CreationService();
  const blueprint = industryBlueprints.getBlueprintForFacility(PRINTER_TYPE_ID, PRINTER_BLUEPRINT_ID);
  assert.ok(blueprint);

  const loaded = invoke(service, f, f.printer, "industry_load_blueprint", {
    blueprint_id: PRINTER_BLUEPRINT_ID,
  });
  assert.notEqual(loaded, false);
  assert.equal(loaded.blueprint.blueprint_id, PRINTER_BLUEPRINT_ID);
  assert.equal(
    industryBlueprints.getSelectedBlueprint(itemStore.findItemById(f.printer.itemID)).blueprint_id,
    PRINTER_BLUEPRINT_ID,
  );

  const [inputTypeID, inputSlot] = Object.entries<any>(blueprint.inputs)[0];
  const [outputTypeID, outputSlot] = Object.entries<any>(blueprint.outputs)[0];
  const cargo = grant(OWNER_ID, f.ship.itemID, CARGO_FLAG, Number(inputTypeID), inputSlot.quantity_per_run);
  const deposited = invoke(service, f, f.printer, "industry_deposit_input", {
    items: { [cargo.itemID]: inputSlot.quantity_per_run },
  });
  assert.notEqual(deposited, false);
  assert.equal(deposited.deposited[Number(inputTypeID)], inputSlot.quantity_per_run);
  assert.equal(totalAt(OWNER_ID, f.printer.itemID, industryRuntime.INDUSTRY_INPUT_FLAG, Number(inputTypeID)),
    inputSlot.quantity_per_run);

  const started = invoke(service, f, f.printer, "industry_start_production", {
    blueprint_id: PRINTER_BLUEPRINT_ID,
    blueprint_hash: blueprint.content_hash,
  });
  assert.notEqual(started, false);
  assert.equal(started.state, "RUNNING");
  assert.equal(totalAt(OWNER_ID, f.printer.itemID, industryRuntime.INDUSTRY_INPUT_FLAG, Number(inputTypeID)), 0);

  const discontinuing = invoke(service, f, f.printer, "industry_discontinue_production");
  assert.notEqual(discontinuing, false);
  assert.equal(discontinuing.state, "DISCONTINUING");
  const progress = industryRuntime.getProduction(itemStore.findItemById(f.printer.itemID));
  const completed = industryRuntime.advanceProduction(f.printer.itemID, { nowMs: progress.runEndAtMs });
  assert.equal(completed.success, true, completed.errorMsg);
  assert.equal(completed.data.production.state, "STOPPED");
  assert.equal(completed.data.production.stopReason, "DISCONTINUED");
  assert.equal(totalAt(OWNER_ID, f.printer.itemID, industryRuntime.INDUSTRY_OUTPUT_FLAG, Number(outputTypeID)),
    outputSlot.quantity_per_run);

  const withdrawn = invoke(service, f, f.printer, "industry_withdraw_output", {
    items: { [outputTypeID]: outputSlot.quantity_per_run },
    inventory_id: f.ship.itemID,
    inventory_flag: CARGO_FLAG,
  });
  assert.notEqual(withdrawn, false);
  assert.equal(withdrawn.withdrawn[Number(outputTypeID)], outputSlot.quantity_per_run);
  assert.equal(totalAt(OWNER_ID, f.ship.itemID, CARGO_FLAG, Number(outputTypeID)), outputSlot.quantity_per_run);
});

test("3712181 fitted Emergency modules settle paid Industry runs and retain escrow after the cutover", t => {
  const f = fixture(t, { docked: true });
  const service = new CreationService();
  const paid = [[f.printer, 1007], [f.processor, PROCESSOR_BLUEPRINT_ID]].map(([module, blueprintID]) => {
    const blueprint = industryBlueprints.getBlueprintForFacility(module.typeID, blueprintID);
    const order = { blueprint_id: blueprintID, blueprint_hash: blueprint.content_hash };
    invoke(service, f, module, "industry_load_blueprint", order);
    const cargo = Object.values<any>(blueprint.inputs).map(slot => ({
      itemID: grant(OWNER_ID, f.ship.itemID, CARGO_FLAG, slot.type_id, slot.quantity_per_run * 2).itemID,
      quantity: slot.quantity_per_run * 2,
    }));
    invoke(service, f, module, "industry_deposit_input", {
      items: Object.fromEntries(cargo.map(({ itemID, quantity }) => [itemID, quantity])),
    });
    assert.equal(invoke(service, f, module, "industry_start_production", order).state, "RUNNING");
    const job = industryRuntime.getProduction(itemStore.findItemById(module.itemID));
    return { module, blueprint, order, job };
  });
  database.flushAllSync();
  itemStore.resetInventoryStoreForTests();
  config.clientBuild = 3712181;
  registerCreationIndustryAbilityHandlers();

  for (const { module, blueprint, order, job } of paid) {
    const facility = () => itemStore.findItemById(module.itemID);
    const context = { creationHost: { creationID: f.ship.itemID, moduleItemID: module.itemID, characterID: OWNER_ID } };
    assert.deepEqual(industryBlueprints.listBlueprintsForFacility(module.typeID), []);
    assert.deepEqual(industryBlueprints.getSelectedBlueprint(facility()), blueprint);
    assert.deepEqual(industryRuntime.getProduction(facility()), job);
    const advanced = industryRuntime.advanceProduction(module.itemID, { nowMs: job.runEndAtMs + blueprint.run_time * 1000 });
    assert.equal(advanced.success, true, advanced.errorMsg);
    assert.deepEqual([advanced.data.production.state, advanced.data.production.completedRuns], ["STOPPED", 1]);
    assert.equal(industryRuntime.loadBlueprint(f.session, module.itemID, blueprint.blueprint_id, context).errorMsg,
      "BLUEPRINT_NOT_FOUND");
    assert.equal(industryRuntime.startProduction(f.session, module.itemID, blueprint.blueprint_id,
      blueprint.content_hash, null, context).errorMsg, "BLUEPRINT_NOT_LOADED");
    assertCreationError(() => invoke(service, f, module, "industry_start_production", order), "CreationError_CannotActivate");

    for (const [side, slots] of Object.entries<Record<string, any>>({ inputs: blueprint.inputs, outputs: blueprint.outputs })) {
      const items = Object.fromEntries(Object.values(slots).map(slot => [slot.type_id, slot.quantity_per_run]));
      const withdrawn = invoke(service, f, module, side === "inputs" ? "industry_withdraw_input" : "industry_withdraw_output",
        { items, inventory_id: f.ship.itemID, inventory_flag: CARGO_FLAG });
      assert.deepEqual(withdrawn.withdrawn, items);
    }
    assert.deepEqual(industryRuntime.getFacilityItems(facility()), { inputs: {}, outputs: {} });
  }
});

test("fitted Emergency Printer settles and withdraws a paid enhanced Hull Repairer after the cutover", t => {
  const service = new CreationService();
  const f = optionalIndustryFixture(t, 1515, { 77801: 4 });
  const kwargs = { blueprint_id: 1515, blueprint_hash: f.blueprint.content_hash };
  const definition = invoke(service, f, f.printer, "industry_get_optional_pilot_blueprint").blueprint;
  assert.equal(definition.blueprint_id, 1515);
  assert.equal(definition.inputs[77801].max_storable_quantity, 1);
  const available = invoke(service, f, f.printer, "industry_get_optional_blueprints").blueprints;
  assert.deepEqual(available.map(blueprint => [blueprint.blueprint_id, blueprint.primary_type_id]).sort(),
    [[1512, 95317], [1515, 95316]]);
  assert.notEqual(loadPreviousBlueprint(service, f, kwargs), false);
  assert.notEqual(invoke(service, f, f.printer, "industry_deposit_input", { items: f.inputs }), false);
  const candidates = invoke(service, f, f.printer, "industry_get_optional_inputs", kwargs).optional_inputs;
  const [{ item_id }] = candidates.choices.find(choice => choice.type_id === 77801).items;
  const selection = { ...kwargs, optional_input_item_id: item_id };
  const beforePreview = itemStore.getAllItems();
  const preview = invoke(service, f, f.printer, "industry_preview_with_optional_inputs", selection);
  assert.deepEqual(preview.optional_input.stat, { name: "Repair amount", base_value: 300, value: 324 });
  assert.deepEqual(itemStore.getAllItems(), beforePreview);
  assert.equal(invoke(service, f, f.printer, "industry_start_production", selection).state, "RUNNING");
  assert.equal(totalAt(OWNER_ID, f.printer.itemID, industryRuntime.INDUSTRY_INPUT_FLAG, 77801), 0);
  f.cutOver();
  assert.deepEqual(invoke(service, f, f.printer, "industry_get_optional_blueprints").blueprints, []);
  const active = industryRuntime.getProduction(itemStore.findItemById(f.printer.itemID));
  assert.equal(industryRuntime.advanceProduction(f.printer.itemID, { nowMs: active.runEndAtMs }).success, true);
  const output = invoke(service, f, f.printer, "industry_get_optional_output_items").items[0];
  assert.equal(output.properties[114], 324);
  assert.deepEqual(output.stat, { name: "Repair amount", value: 324 });
  const withdrawn = invoke(service, f, f.printer, "industry_withdraw_optional_output_items", {
    items: { [output.item_id]: 1 }, inventory_id: f.ship.itemID, inventory_flag: CARGO_FLAG,
  });
  assert.equal(withdrawn.withdrawn[95316], 1);
  const moved = itemStore.findItemById(output.item_id);
  assert.equal(moved.locationID, f.ship.itemID);
  assert.equal(moved.chemistryVariant.properties[114], 324);
  assert.deepEqual(invoke(service, f, f.printer, "industry_get_optional_output_items").items, []);
});

test("fitted Emergency Printer keeps the Cutting Laser's Recycled Mining Lens byproduct standard", t => {
  const service = new CreationService();
  const f = optionalIndustryFixture(t, 1512, { 77803: 2, 95345: 1 });
  const kwargs = { blueprint_id: 1512, blueprint_hash: f.blueprint.content_hash };
  assert.notEqual(loadPreviousBlueprint(service, f, kwargs), false);
  assert.notEqual(invoke(service, f, f.printer, "industry_deposit_input", { items: f.inputs }), false);
  const candidates = invoke(service, f, f.printer, "industry_get_optional_inputs", kwargs).optional_inputs;
  const beforePreview = itemStore.getAllItems();
  for (const [typeID, value] of [[77803, 14.3], [95345, 15.6]]) {
    const [{ item_id }] = candidates.choices.find(choice => choice.type_id === typeID).items;
    const preview = invoke(service, f, f.printer, "industry_preview_with_optional_inputs", {
      ...kwargs, optional_input_item_id: item_id,
    });
    assert.deepEqual(preview.optional_input.stat, { name: "Mining amount", base_value: 13, value });
  }
  assert.deepEqual(itemStore.getAllItems(), beforePreview);
  const [{ item_id }] = candidates.choices.find(choice => choice.type_id === 77803).items;
  assert.equal(invoke(service, f, f.printer, "industry_start_production", {
    ...kwargs, optional_input_item_id: item_id,
  }).state, "RUNNING");
  f.cutOver();
  const paid = industryRuntime.getProduction(itemStore.findItemById(f.printer.itemID));
  const finished = industryRuntime.advanceProduction(f.printer.itemID, { nowMs: paid.runEndAtMs });
  assert.equal(finished.success, true, finished.errorMsg);
  const outputs = itemStore.listContainerItems(OWNER_ID, f.printer.itemID, industryRuntime.INDUSTRY_OUTPUT_FLAG);
  const lens = outputs.find(output => output.typeID === 83463);
  assert.deepEqual([lens.singleton, lens.stacksize, lens.chemistryVariant], [0, 1, undefined]);
  const laser = outputs.find(output => output.typeID === 95317);
  const listed = invoke(service, f, f.printer, "industry_get_optional_output_items").items;
  assert.deepEqual(listed, [{ item_id: laser.itemID, type_id: 95317,
    properties: laser.chemistryVariant.properties, stat: { name: "Mining amount", value: 14.3 } }]);
  const destination = { inventory_id: f.ship.itemID, inventory_flag: CARGO_FLAG };
  assert.deepEqual(invoke(service, f, f.printer, "industry_withdraw_optional_output_items",
    { ...destination, items: { [laser.itemID]: 1 } }).withdrawn, { 95317: 1 });
  assert.equal(itemStore.findItemById(laser.itemID).chemistryVariant.properties[183], 14.3);
  assert.deepEqual(invoke(service, f, f.printer, "industry_withdraw_output",
    { ...destination, items: { 83463: 1 } }).withdrawn, { 83463: 1 });
  assert.deepEqual(industryRuntime.getFacilityItems(itemStore.findItemById(f.printer.itemID)).outputs, {});
});

test("missing or stale optional stock still allows standard production on a fitted Emergency Printer", t => {
  const service = new CreationService();
  const f = optionalIndustryFixture(t, 1515);
  const kwargs = { blueprint_id: 1515, blueprint_hash: f.blueprint.content_hash };
  assert.notEqual(loadPreviousBlueprint(service, f, kwargs), false);
  assert.notEqual(invoke(service, f, f.printer, "industry_deposit_input", { items: f.inputs }), false);
  const silica = itemStore.listContainerItems(OWNER_ID, f.printer.itemID, industryRuntime.INDUSTRY_INPUT_FLAG)
    .find(item => item.typeID === 89259);
  const context = { creationHost: { creationID: f.ship.itemID, moduleItemID: f.printer.itemID, characterID: OWNER_ID } };
  const args = [f.session, f.printer.itemID, 1515, f.blueprint.content_hash, 1];
  const before = itemStore.getAllItems();
  assert.equal(industryRuntime.startProduction(...args, { ...context, optionalInputs: silica.itemID }).errorMsg,
    "INSUFFICIENT_OPTIONAL_INPUT");
  assert.equal(industryRuntime.startProduction(...args, { ...context, optionalInputs: f.ship.itemID }).errorMsg,
    "INVALID_OPTIONAL_INPUT");
  assert.deepEqual(itemStore.getAllItems(), before);
  assert.equal(invoke(service, f, f.printer, "industry_preview_with_optional_inputs", kwargs).optional_input, null);
  assert.equal(invoke(service, f, f.printer, "industry_start_production", kwargs).state, "RUNNING");
  const paid = industryRuntime.getProduction(itemStore.findItemById(f.printer.itemID));
  const finished = industryRuntime.advanceProduction(f.printer.itemID, { nowMs: paid.runEndAtMs });
  assert.equal(finished.success, true, finished.errorMsg);
  const [base] = itemStore.listContainerItems(OWNER_ID, f.printer.itemID, industryRuntime.INDUSTRY_OUTPUT_FLAG);
  assert.deepEqual([base.typeID, base.singleton, base.chemistryVariant], [95316, 0, undefined]);
});

test("Creation-host validation keeps module tabs separate and rejects remote, cargo and foreign spoofing", t => {
  const f = fixture(t, { docked: true });
  const service = new CreationService();
  assert.notEqual(invoke(service, f, f.printer, "industry_load_blueprint", {
    blueprint_id: PRINTER_BLUEPRINT_ID,
  }), false, "the active docked Creation remains manageable");
  assert.notEqual(invoke(service, f, f.processor, "industry_load_blueprint", {
    blueprint_id: PROCESSOR_BLUEPRINT_ID,
  }), false);
  assert.equal(industryBlueprints.getSelectedBlueprint(itemStore.findItemById(f.printer.itemID)).blueprint_id,
    PRINTER_BLUEPRINT_ID);
  assert.equal(industryBlueprints.getSelectedBlueprint(itemStore.findItemById(f.processor.itemID)).blueprint_id,
    PROCESSOR_BLUEPRINT_ID);

  const options = { creationHost: {
    creationID: f.ship.itemID,
    moduleItemID: f.printer.itemID,
    characterID: OWNER_ID,
  } };
  assert.equal(industryRuntime.validateFacility(f.session, f.printer.itemID, options).success, true);
  const fittedPrinter = itemStore.findItemById(f.printer.itemID);
  assert.equal(industryRuntime.getFacilityLaneCount(fittedPrinter), 1);
  assert.deepEqual(industryRuntime.getJobLanes(fittedPrinter, f.session)
    .filter(lane => lane.enabled).map(lane => lane.laneID), [1]);
  assert.equal(industryRuntime.startProduction(
    f.session,
    f.printer.itemID,
    PRINTER_BLUEPRINT_ID,
    "unused-invalid-lane-hash",
    1,
    { ...options, laneID: 2 },
  ).errorMsg, "INVALID_JOB_LANE");
  assert.equal(industryRuntime.validateFacility({ ...f.session, stationid: STATION_ID + 1,
    stationid2: STATION_ID + 1, locationid: STATION_ID + 1 }, f.printer.itemID, options).success, false);
  assert.equal(industryRuntime.validateFacility(f.session, f.processor.itemID, options).success, false,
    "the context cannot substitute another fitted Industry module");

  assert.equal(itemStore.moveItemToLocation(f.printer.itemID, f.ship.itemID, CARGO_FLAG, 1,
    { affectsFitting: true }).success, true);
  assert.equal(industryRuntime.validateFacility(f.session, f.printer.itemID, options).success, false,
    "a removed/cargo module cannot retain facility authority");
  assert.equal(industryRuntime.validateFacility({ ...f.session, characterID: OTHER_OWNER_ID,
    charid: OTHER_OWNER_ID }, f.processor.itemID, { creationHost: {
      creationID: f.ship.itemID, moduleItemID: f.processor.itemID, characterID: OTHER_OWNER_ID,
    } }).success, false);
});

test("offline or unpowered Creation Industry modules cannot start jobs and docked jettison cannot drain escrow", t => {
  const f = fixture(t, { docked: true });
  const service = new CreationService();
  const blueprint = industryBlueprints.getBlueprintForFacility(PROCESSOR_TYPE_ID, PROCESSOR_BLUEPRINT_ID);
  assert.notEqual(invoke(service, f, f.processor, "industry_load_blueprint", {
    blueprint_id: PROCESSOR_BLUEPRINT_ID,
  }), false);
  const [inputTypeID, inputSlot] = Object.entries<any>(blueprint.inputs)[0];
  const cargo = grant(OWNER_ID, f.ship.itemID, CARGO_FLAG, Number(inputTypeID), inputSlot.quantity_per_run);
  assert.notEqual(invoke(service, f, f.processor, "industry_deposit_input", {
    items: { [cargo.itemID]: inputSlot.quantity_per_run },
  }), false);
  assert.equal(creationRuntime.setCreationModuleOnlineState(
    itemStore.findItemById(f.ship.itemID), OWNER_ID, f.processor.itemID, false, f.session,
  ).success, true);
  assertCreationError(() => invoke(service, f, f.processor, "industry_start_production", {
    blueprint_id: PROCESSOR_BLUEPRINT_ID,
    blueprint_hash: blueprint.content_hash,
  }), "CreationError_ModuleOffline");
  assert.equal(totalAt(OWNER_ID, f.processor.itemID, industryRuntime.INDUSTRY_INPUT_FLAG,
    Number(inputTypeID)), inputSlot.quantity_per_run);
  assert.equal(creationRuntime.setCreationModuleOnlineState(
    itemStore.findItemById(f.ship.itemID), OWNER_ID, f.processor.itemID, true, f.session,
  ).success, true);
  assert.equal(creationRuntime.setCreationPowerState(
    itemStore.findItemById(f.ship.itemID), OWNER_ID, true,
  ).success, true);
  assertCreationError(() => invoke(service, f, f.processor, "industry_start_production", {
    blueprint_id: PROCESSOR_BLUEPRINT_ID,
    blueprint_hash: blueprint.content_hash,
  }), "CreationError_ModuleOffline");
  assert.equal(totalAt(OWNER_ID, f.processor.itemID, industryRuntime.INDUSTRY_INPUT_FLAG,
    Number(inputTypeID)), inputSlot.quantity_per_run);
  assertCreationError(() => invoke(
    service,
    f,
    f.processor,
    "industry_withdraw_to_jettison_input",
    { items: { [inputTypeID]: inputSlot.quantity_per_run } },
  ), "CreationError_CannotActivate");
  assert.equal(totalAt(OWNER_ID, f.processor.itemID, industryRuntime.INDUSTRY_INPUT_FLAG,
    Number(inputTypeID)), inputSlot.quantity_per_run);
});

test("in-space modular Industry jettison withdraws the requested escrow and returns the spawned can", t => {
  const f = fixture(t);
  const service = new CreationService();
  const blueprint = industryBlueprints.getBlueprintForFacility(PRINTER_TYPE_ID, PRINTER_BLUEPRINT_ID);
  assert.notEqual(invoke(service, f, f.printer, "industry_load_blueprint", {
    blueprint_id: PRINTER_BLUEPRINT_ID,
  }), false);
  const [inputTypeID, inputSlot] = Object.entries<any>(blueprint.inputs)[0];
  const cargo = grant(OWNER_ID, f.ship.itemID, CARGO_FLAG, Number(inputTypeID), inputSlot.quantity_per_run);
  assert.notEqual(invoke(service, f, f.printer, "industry_deposit_input", {
    items: { [cargo.itemID]: inputSlot.quantity_per_run },
  }), false);

  const fillerTypeID = Number(inputTypeID) === 34 ? 35 : 34;
  const cargoFiller = grant(OWNER_ID, f.ship.itemID, CARGO_FLAG, fillerTypeID, 1_000_000_000);

  const jettisonRuntime = require("../src/services/ship/jettisonRuntime");
  const industryNotifications = require("../src/services/frontier/industryNotifications");
  const itemSnapshots = t.mock.method(
    industryNotifications,
    "publishIndustryItemsChanged",
    () => true,
  );
  const containerID = 9900000000123;
  const jettison = t.mock.method(
    jettisonRuntime,
    "jettisonItemQuantitiesFromSourceForSession",
    (_session, moves, options) => {
      assert.equal(options.sourceLocationID, f.printer.itemID);
      assert.deepEqual(options.allowedSourceFlagIDs, [industryRuntime.INDUSTRY_INPUT_FLAG]);
      const moved = itemStore.moveItemsToLocations(moves.map(move => ({
        ...move,
        destinationLocationID: containerID,
        destinationFlagID: 5,
      })));
      assert.equal(moved.success, true, moved.errorMsg);
      return {
        success: true,
        jettisonedToCanIDs: moved.data.moves.map(move => move.movedItemID),
        containerID,
        changes: moved.data.changes,
      };
    },
  );
  const result = invoke(service, f, f.printer, "industry_withdraw_to_jettison_input", {
    items: { [inputTypeID]: inputSlot.quantity_per_run },
  });
  assert.notEqual(result, false);
  assert.equal(result.can_item_id, containerID);
  assert.equal(jettison.mock.callCount(), 1);
  assert.equal(jettison.mock.calls[0].arguments[1].length, 1);
  assert.equal(totalAt(OWNER_ID, f.printer.itemID, industryRuntime.INDUSTRY_INPUT_FLAG,
    Number(inputTypeID)), 0);
  assert.equal(totalAt(OWNER_ID, f.ship.itemID, CARGO_FLAG, Number(inputTypeID)), 0,
    "escrow must never stage through ship cargo");
  assert.equal(totalAt(OWNER_ID, containerID, 5, Number(inputTypeID)), inputSlot.quantity_per_run);
  assert.equal(itemStore.findItemById(cargoFiller.itemID).stacksize, 1_000_000_000,
    "direct jettison remains available even when ship cargo is already full");
  assert.equal(itemSnapshots.mock.callCount(), 1);
  assert.equal(itemSnapshots.mock.calls[0].arguments[1], f.printer.itemID);
  assert.equal(itemSnapshots.mock.calls[0].arguments[2], "inputs");
  assert.deepEqual(itemSnapshots.mock.calls[0].arguments[3], {},
    "the replacement snapshot removes the withdrawn stack from the client tab");
});

test("authorized source jettison commits atomically and presentation failures stay non-retryable", () => {
  const jettisonRuntime = require("../src/services/ship/jettisonRuntime");
  const sourceLocationID = 9900000000200;
  const containerID = 9900000000201;
  const source = grant(
    OWNER_ID,
    sourceLocationID,
    industryRuntime.INDUSTRY_INPUT_FLAG,
    34,
    5,
  );
  let createCalls = 0;
  let syncCalls = 0;
  let broadcastCalls = 0;
  const result = jettisonRuntime.jettisonItemQuantitiesFromSourceForSession(
    {
      characterID: OWNER_ID,
      _space: { shipID: 9900000000199, systemID: SYSTEM_ID },
    },
    [{ itemID: source.itemID, quantity: 3 }],
    {
      sourceLocationID,
      allowedSourceFlagIDs: [industryRuntime.INDUSTRY_INPUT_FLAG],
      _dependencies: {
        createJetcanForSession: () => {
          createCalls += 1;
          return { success: true, data: { containerID } };
        },
        moveItemsToLocations: itemStore.moveItemsToLocations,
        syncChangesToSession: () => {
          syncCalls += 1;
          throw new Error("notification transport unavailable");
        },
        broadcastJetcanLootRightsSlimUpdate: () => {
          broadcastCalls += 1;
          throw new Error("scene presentation unavailable");
        },
      },
    },
  );
  assert.equal(result.success, true, result.errorMsg);
  assert.equal(result.containerID, containerID);
  assert.equal(createCalls, 1);
  assert.equal(syncCalls, 1);
  assert.equal(broadcastCalls, 1);
  assert.equal(itemStore.findItemById(source.itemID).stacksize, 2);
  assert.equal(totalAt(OWNER_ID, containerID, 0, 34), 3,
    "retail jetcan contents use the container-content flag");

  const invalid = jettisonRuntime.jettisonItemQuantitiesFromSourceForSession(
    {
      characterID: OTHER_OWNER_ID,
      _space: { shipID: 9900000000198, systemID: SYSTEM_ID },
    },
    [{ itemID: source.itemID, quantity: 1 }],
    {
      sourceLocationID,
      allowedSourceFlagIDs: [industryRuntime.INDUSTRY_INPUT_FLAG],
      _dependencies: {
        createJetcanForSession: () => {
          createCalls += 1;
          return { success: true, data: { containerID: containerID + 1 } };
        },
      },
    },
  );
  assert.equal(invalid.success, false);
  assert.equal(invalid.errorMsg, "INVALID_SOURCE");
  assert.equal(createCalls, 1, "invalid authority must be rejected before spawning a can");
  assert.equal(itemStore.findItemById(source.itemID).stacksize, 2);

  let expiredContainerID = 0;
  const failedMove = jettisonRuntime.jettisonItemQuantitiesFromSourceForSession(
    {
      characterID: OWNER_ID,
      _space: { shipID: 9900000000199, systemID: SYSTEM_ID },
    },
    [{ itemID: source.itemID, quantity: 1 }],
    {
      sourceLocationID,
      allowedSourceFlagIDs: [industryRuntime.INDUSTRY_INPUT_FLAG],
      _dependencies: {
        createJetcanForSession: () => ({
          success: true,
          data: { containerID: containerID + 2 },
        }),
        moveItemsToLocations: () => ({ success: false, errorMsg: "WRITE_ERROR" }),
        maybeExpireEmptySpaceContainer: (_session, itemID) => {
          expiredContainerID = itemID;
        },
      },
    },
  );
  assert.equal(failedMove.success, false);
  assert.equal(failedMove.errorMsg, "WRITE_ERROR");
  assert.equal(expiredContainerID, containerID + 2);
  assert.equal(itemStore.findItemById(source.itemID).stacksize, 2,
    "a failed batch move cannot consume any escrow quantity");
});
