import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";
const config = require("../src/config");
const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const creation = require("../src/services/frontier/creationRuntime");
const { getCreationPart, getCreationTemplate } = require("../src/services/frontier/creationStaticData");
const catalog = require("../src/services/frontier/data/chemistry3712181.json");
const CreationService = require("../src/services/frontier/creationService");
const SkillShot = require("../src/services/frontier/skillShotService");
const { SkillShotRuntime } = require("../src/services/frontier/skillShotRuntime");
const { marshalEncode, marshalDecodeExact } = require("../src/network/tcp/utils/marshal");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const space = require("../src/space/runtime");
const { SolarSystemScene } = space._testing;

const SYSTEM = 30000001, HULL = 97520, REPAIRER = 98295, CHARGE = 98325;
const SOURCE = 299972100, TARGET = SOURCE + 1, MODULE = SOURCE + 2, MAGAZINE = SOURCE + 3;
const RECEIVER = SOURCE + 4, WEAPON_RECEIVER = 95303;
const REFINERY = SOURCE + 5, HEAVY_REFINERY_TYPE_ID = 88064;
const PILOT = 140972100;
const FORWARD = [1, 0, 0];

function fixture(t, options: { damage?: number; charge?: number; ammo?: number; cargoRepairer?: "crafted" | "packaged"; repairerCount?: number } = {}) {
  for (const table of ["characters", "items"]) db.ensureTable(table);
  const write = (table, key, value) => assert.equal(db.write(table, "/" + key, value).success, true);
  function seed(itemID, typeID, ownerID, locationID, flagID, extra = {}) {
    write("items", itemID, inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...extra }));
  }
  const template = getCreationTemplate(HULL);
  assert.ok(template, "target-build Creation template");
  const plan = creation.buildCreationSeedPlan(template);
  const receiver = plan.find(part => part.typeID === WEAPON_RECEIVER);
  assert.ok(receiver, "Reiver includes its interior Weapon Receiver");
  const parts = plan.map((part, index) => {
    const itemID = part === receiver ? RECEIVER : SOURCE + 100 + index;
    seed(itemID, part.typeID, PILOT, SOURCE, creation.CREATION_FITTING_FLAG_ID,
      { moduleState: { online: part !== receiver || !options.cargoRepairer } });
    return { itemID, typeID: part.typeID };
  });
  const fitting = creation.buildSeededCreationState(template, SOURCE, plan, parts);
  const socket = fitting.hardpoints.find(point => point.interiorItemID === RECEIVER && point.hardpointIndex === 0);
  assert.equal(socket.attachedItemID, null, "Reiver's native weapon hardpoint starts empty");
  if (!options.cargoRepairer) {
    fitting.modules.push({ itemID: MODULE, typeID: REPAIRER, abilities: creation.getCreationModuleAbilities(REPAIRER) });
    socket.attachedItemID = MODULE;
    seed(MODULE, REPAIRER, PILOT, SOURCE, creation.CREATION_FITTING_FLAG_ID, { moduleState: { online: true } });
  }
  let now = Date.now();
  const notes: any[] = [], deliveries: any[] = [], effects: any[] = [];
  const scene = Object.assign(Object.create(SolarSystemScene.prototype), {
    systemID: SYSTEM, staticEntities: [], staticEntitiesByID: new Map(),
    sessions: new Map(), dynamicEntities: new Map(), timeDilation: 1, simTimeMs: now,
    lastWallclockTickAt: now, getCurrentSimTimeMs: () => now,
    canSessionSeeDynamicEntity(session, entity) { return session._space.visibleDynamicEntityIDs.has(entity.itemID); },
    sendDestinyUpdates(session, updates) { deliveries.push({ session, updates }); },
    broadcastSpecialFx(shipID, guid, fx, visibilityEntity) {
      effects.push({ shipID, guid, fx });
      return SolarSystemScene.prototype.broadcastSpecialFx.call(this, shipID, guid, fx, visibilityEntity);
    },
  });
  const previousScene = space.scenes.get(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  t.after(() => previousScene ? space.scenes.set(SYSTEM, previousScene) : space.scenes.delete(SYSTEM));
  function pilot(shipID, characterID, x, damage, charge) {
    write("characters", characterID, { characterID, accountId: characterID, solarSystemID: SYSTEM, shipID });
    const conditionState = { damage, armorDamage: 0.65, shieldCharge: 0.25, charge };
    const customInfo = shipID === SOURCE ? creation.customInfoWithCreationState({}, fitting) : "";
    seed(shipID, HULL, characterID, SYSTEM, 0, { customInfo, conditionState });
    const session = { characterID, charid: characterID, shipid: shipID, solarsystemid2: SYSTEM,
      socket: { destroyed: false }, compatibilityProfile: "frontier", clientBuild: 3712181,
      _space: { systemID: SYSTEM, shipID, bubbleID: 1, initialStateSent: true,
        visibleDynamicEntityIDs: new Set([SOURCE, TARGET]), pendingNativeVisibilityRemovalsByID: new Map() },
      sendNotification(name, idType, args) { notes.push({ characterID, name, idType, args }); } };
    const entity = { kind: "ship", mode: "STOP", itemID: shipID, typeID: HULL, ownerID: characterID,
      pilotCharacterID: characterID, session, systemID: SYSTEM, bubbleID: 1,
      position: { x, y: 0, z: 0 }, direction: { x: 1, y: 0, z: 0 }, radius: 10, collisionRadius: 10,
      structureHP: 1000, armorHP: 100, shieldCapacity: 100, capacitorCapacity: 100,
      capacitorChargeRatio: charge, persistSpaceState: true, conditionState,
      passiveDerivedState: { attributes: { 2116: shipID === TARGET ? 0.5 : 1 } } };
    scene.sessions.set(characterID, session);
    scene.dynamicEntities.set(shipID, entity);
    return entity;
  }
  const source = pilot(SOURCE, PILOT, 0, 0, options.charge ?? 1);
  const target = pilot(TARGET, PILOT + 1, 2000, options.damage ?? 0.03, 1);
  if (options.cargoRepairer) {
    seed(MODULE, REPAIRER, PILOT, SOURCE, inventory.ITEM_FLAGS.CARGO_HOLD,
      options.cargoRepairer === "crafted"
        ? { chemistryVariant: { quantity: 3, properties: catalog.defaultProperties[REPAIRER] } }
        : { singleton: 0, quantity: options.repairerCount ?? 3 });
    seed(MAGAZINE, CHARGE, PILOT, SOURCE, inventory.ITEM_FLAGS.CARGO_HOLD,
      { singleton: 1, chemistryVariant: { quantity: options.ammo, properties: catalog.defaultProperties[CHARGE] } });
  } else {
    seed(MAGAZINE, CHARGE, PILOT, MODULE, 184, { singleton: 0, quantity: options.ammo ?? 10 });
  }
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  t.after(() => {
    for (const shipID of [SOURCE, TARGET]) inventory.removeInventoryItem(shipID, { removeContents: true });
  });
  const pending = new Map<object, { when: number; callback: () => void }>();
  const runtime = new SkillShotRuntime({ now: () => now,
    schedule(callback, delay) { const key = {}; pending.set(key, { when: now + delay, callback }); return key; },
    clearTimer: key => pending.delete(key) });
  const service = new SkillShot({ runtime });
  // HeldBeamController submits module, aim direction, camera ray and cosmetic strokes.
  const state = (direction, moduleID = MODULE) => [[moduleID, direction, [source.position.x, source.position.y, source.position.z], []]];
  return { scene, source, target, notes, deliveries, effects, pending,
    begin: (direction = FORWARD, moduleID = MODULE) => service.Handle_BeginHeldBeam([state(direction, moduleID)], source.session),
    aim: (direction, moduleID = MODULE) => service.Handle_HeldBeamAimUpdate([state(direction, moduleID)], source.session),
    end: (moduleID = MODULE) => service.Handle_EndHeldBeam([moduleID], source.session),
    advance(ms) { now += ms; scene.simTimeMs = now; },
    tick() {
      assert.equal(pending.size, 1, "one held repair cycle is due");
      const [key, task] = pending.entries().next().value;
      pending.delete(key); now = task.when; scene.simTimeMs = now; task.callback();
    },
    ticks: () => notes.filter(n => n.name === "OnRemoteRepairBeamTick").map(n => ({ ...n, args: unwrapMarshalValue(n.args) })),
  };
}

test("3712181 keeps one native repair beam while its aim moves between a target and empty space", t => {
  const f = fixture(t);
  assert.ok(f.begin([0, 1, 0]));
  f.aim(FORWARD);
  assert.equal(f.effects.length, 0, "aim updates cannot start an unpaid beam");
  f.tick();
  f.aim([0, 1, 0]);
  f.aim(FORWARD);
  f.target.position.y = 2000;
  f.tick();
  f.end();

  const marshalOptions = { compatibilityProfile: "frontier" };
  for (const session of [f.source.session, f.target.session]) {
    const actions = f.deliveries.filter(delivery => delivery.session === session)
      .flatMap(delivery => delivery.updates)
      .filter(update => update.payload[0] === "OnSpecialFX")
      .map(({ payload }) => {
        const bytes = marshalEncode(payload, marshalOptions);
        const [, args] = marshalDecodeExact(bytes, marshalOptions);
        const graphicInfo = args[13];
        assert.equal(graphicInfo.type, "objectex2");
        assert.equal(graphicInfo.header[0][0].value, "util.KeyVal");
        return [...args.slice(0, 13), unwrapMarshalValue(graphicInfo.header[1])];
      });
    assert.equal(actions.length, 5);
    const [start, miss, regain, crossing, stop] = actions;
    assert.deepEqual(start.slice(0, 7), [SOURCE, MODULE, REPAIRER, null, CHARGE, "effects.SkillShotWeapon", 0]);
    assert.ok(start[10] > 1, "the native beam stays active across paid cycles");
    for (const action of [start, miss, regain, crossing]) {
      assert.deepEqual(action.slice(0, 7), start.slice(0, 7));
      assert.deepEqual(action.slice(7, 10), [1, 1, 4000]);
    }
    assert.deepEqual([start, miss, regain, crossing].map(args => args[13].targetBallID), [TARGET, null, TARGET, null]);
    assert.deepEqual(miss[13].aimDirection, [0, 1, 0]);
    assert.deepEqual(stop.slice(0, 9), [...start.slice(0, 7), 0, 0]);
  }
});

test("3712181 repairs and persists the damaged hull of a completed Heavy Refinery at 2 km", t => {
  const f = fixture(t);
  const conditionState = { damage: 0.25, armorDamage: 0.5, shieldCharge: 0.75, charge: 1 };
  const customInfo = JSON.stringify({ evejsFrontierConstruction: {
    assemblyStatus: 1, assemblyTypeID: HEAVY_REFINERY_TYPE_ID, completedAtMs: 1, ownerID: PILOT, solarSystemID: SYSTEM,
  } });
  const item = inventory.buildInventoryItem({
    itemID: REFINERY, typeID: HEAVY_REFINERY_TYPE_ID, ownerID: PILOT, locationID: SYSTEM,
    flagID: 0, singleton: 1, spaceState: { position: { x: 2000, y: 0, z: 0 } }, conditionState, customInfo,
  });
  assert.equal(db.write("items", `/${REFINERY}`, item).success, true);
  inventory.resetInventoryStoreForTests();
  t.after(() => inventory.removeInventoryItem(REFINERY));
  const refinery = space._testing.buildRuntimeInventoryEntityForTesting(item, SYSTEM, f.scene.simTimeMs);
  assert.equal(refinery.kind, "deployable");
  assert.equal(refinery.assembly_status, 1);
  refinery.structureHP = 450000; // The isolated store omits the generated Heavy Refinery Dogma table.
  const initialConditionState = { ...refinery.conditionState };
  f.target.position.y = 2000;
  f.scene.dynamicEntities.set(REFINERY, refinery);
  f.source.session._space.visibleDynamicEntityIDs.add(REFINERY);

  assert.ok(f.begin());
  f.tick();
  const damage = conditionState.damage - 54 / refinery.structureHP;
  assert.ok(Math.abs(refinery.conditionState.damage - damage) < 1e-12);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  const persisted = inventory.findItemById(REFINERY);
  assert.deepEqual(persisted.conditionState, { ...initialConditionState, damage: refinery.conditionState.damage });
  assert.equal(persisted.customInfo, customInfo);
  assert.equal(inventory.findItemById(MAGAZINE).stacksize, 9);
  assert.deepEqual(f.ticks().at(-1).args, [MODULE, REFINERY, 1]);
  const update = f.deliveries.filter(({ session }) => session === f.source.session).flatMap(({ updates }) => updates)
    .find(({ payload }) => payload[0] === "OnDamageStateChange" && Number(payload[1][0]) === REFINERY);
  assert.ok(update);
  assert.ok(Math.abs(unwrapMarshalValue(update.payload[1][1])[2] - (1 - damage)) < 1e-12);
  f.end();
});

test("3712181 held repair restores the target's persisted hull and sends the firing pilot its HUD tick", t => {
  const f = fixture(t);
  const ack = f.begin();
  assert.equal(ack?.header[0].value, "frontier.skillshot.common.BeginFireAck");
  assert.equal(f.target.conditionState.damage, 0.03);
  f.tick();
  // Authored 54 HP per cycle, with a recipient remoteRepairImpedance of 0.5.
  assert.ok(Math.abs(f.target.conditionState.damage - 0.003) < 1e-12);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  const durable = inventory.findShipItemById(TARGET).conditionState;
  assert.equal(durable.damage, f.target.conditionState.damage);
  assert.equal(durable.armorDamage, 0.65);
  assert.equal(durable.shieldCharge, 0.25);
  assert.equal(f.source.conditionState.damage, 0);
  assert.equal(inventory.findItemById(MAGAZINE).stacksize, 9);
  assert.equal(space.skillShotInterop.getEntityCapacitorAmount(f.source), 87.5);
  assert.equal(inventory.findShipItemById(SOURCE).conditionState.charge, f.source.capacitorChargeRatio);
  assert.equal(f.source.capacitorChargeRatio, 0.875);
  const hud = f.ticks().at(-1);
  assert.equal(hud.characterID, PILOT);
  assert.deepEqual(hud.args.slice(0, 2), [MODULE, TARGET]);
  assert.ok(Math.abs(hud.args[2] - 0.5) < 1e-8);
  const damage = f.deliveries.filter(d => d.session === f.target.session).flatMap(d => d.updates)
    .find(update => update.payload[0] === "OnDamageStateChange" && Number(update.payload[1][0]) === TARGET);
  assert.ok(damage);
  const [shield, armor, structure] = unwrapMarshalValue(damage.payload[1][1]);
  assert.deepEqual([shield[0], armor, structure], [0.25, 0.35, 0.997]);
  assert.ok(!f.notes.some(n => n.name === "OnDamageMessage"));

  f.aim(FORWARD);
  f.tick();
  assert.equal(inventory.findShipItemById(TARGET).conditionState.damage, 0);
  const requested = 54 * (1 + (1.2963 - 1) * 4000 / 16000);
  assert.ok(Math.abs(f.ticks().at(-1).args[2] - 3 / requested) < 1e-7);
  assert.equal(f.target.conditionState.armorDamage, 0.65);
  assert.equal(f.target.conditionState.shieldCharge, 0.25);
  f.end();
  assert.equal(f.pending.size, 0);
  assert.equal(f.effects.at(-1).fx.active, false);
  assert.deepEqual(f.ticks().at(-1).args, [MODULE, null, null]);
  assert.ok(f.ticks().every(n => n.characterID === PILOT));
});

test("3712181 repair follows aim, respects range and stops when aim expires", t => {
  const f = fixture(t, { damage: 0.5 });
  assert.ok(f.begin([0, 1, 0]));
  f.tick();
  assert.equal(f.target.conditionState.damage, 0.5);
  f.target.position.x = 8000;
  f.aim(FORWARD);
  f.tick();
  assert.equal(f.target.conditionState.damage, 0.5);
  f.target.position.x = 2000;
  f.aim(FORWARD);
  f.tick();
  assert.ok(f.target.conditionState.damage < 0.5);
  const afterHit = f.target.conditionState.damage, ammo = inventory.findItemById(MAGAZINE).stacksize;
  f.tick();
  assert.equal(f.pending.size, 0);
  assert.equal(f.target.conditionState.damage, afterHit);
  assert.equal(inventory.findItemById(MAGAZINE).stacksize, ammo);
  assert.deepEqual(f.ticks().at(-1).args, [MODULE, null, null]);
});

test("3712181 repair cannot restart until the release delay and paid cycle have elapsed", t => {
  const f = fixture(t);
  assert.ok(f.begin());
  f.tick();
  f.advance(3500);
  f.end();
  f.advance(1999);
  assert.equal(f.begin(), null);
  assert.equal(f.pending.size, 0);
  f.advance(1);
  assert.ok(f.begin());
  f.end();
});

test("3712181 repair rejects insufficient capacitor and earlier build profiles", t => {
  const f = fixture(t, { charge: 0.1 });
  assert.equal(f.begin(), null);
  assert.equal(f.pending.size, 0);
  assert.ok(f.notes.some(n => n.name === "OnSkillShotFailed" && n.args[0] === "NotEnoughEnergy"));
  const wrongMagazine = space.skillShotInterop.consumeRemoteRepairResources(f.source, inventory.findItemById(RECEIVER),
    inventory.findItemById(MAGAZINE), 5, f.scene.simTimeMs);
  assert.equal(wrongMagazine.success, false);
  assert.equal(space.skillShotInterop.getEntityCapacitorAmount(f.source), 10);
  assert.equal(inventory.findShipItemById(SOURCE).conditionState.charge, 0.1);
  assert.equal(inventory.findItemById(MAGAZINE).stacksize, 10);
  const original = config.clientBuild;
  t.after(() => { config.clientBuild = original; });
  config.clientBuild = 3693609;
  f.source.capacitorChargeRatio = 1;
  assert.equal(f.begin(), null);
  assert.equal(f.pending.size, 0);
  assert.equal(inventory.findItemById(MAGAZINE).stacksize, 10);
  assert.equal(f.target.conditionState.damage, 0.03);
  assert.deepEqual(f.ticks(), []);
});

test("a solid obstacle blocks repair and a disconnected pilot cannot spend the next cycle", t => {
  const f = fixture(t, { damage: 0.5 });
  const obstacle = { itemID: TARGET + 20, kind: "asteroid", typeID: 1230, mode: "STOP",
    position: { x: 700, y: 0, z: 0 }, radius: 100, collisionRadius: 100, systemID: SYSTEM, bubbleID: 1 };
  f.scene.dynamicEntities.set(obstacle.itemID, obstacle);
  f.source.session._space.visibleDynamicEntityIDs.add(obstacle.itemID);
  assert.ok(f.begin());
  f.tick();
  assert.equal(f.target.conditionState.damage, 0.5);
  assert.deepEqual(f.ticks().at(-1).args, [MODULE, null, null]);
  assert.equal(f.effects[0].fx.graphicInfo.targetBallID, obstacle.itemID);
  f.scene.dynamicEntities.delete(obstacle.itemID);
  f.source.session.socket.destroyed = true;
  f.tick();
  assert.equal(f.pending.size, 0);
  assert.equal(inventory.findShipItemById(TARGET).conditionState.damage, 0.5);
  assert.equal(inventory.findItemById(MAGAZINE).stacksize, 9);
});

test("hull repair cannot heal a removed ball, a destroyed ship, or the firing ship", t => {
  const f = fixture(t, { damage: 0.1 });
  const apply = target => space.skillShotInterop.applyRemoteHullRepair(f.scene, f.source, target, 54, Date.now());
  assert.equal(apply(f.source), 0);
  f.scene.dynamicEntities.delete(TARGET);
  assert.equal(apply(f.target), 0);
  f.scene.dynamicEntities.set(TARGET, f.target);
  f.target.conditionState.damage = 1;
  assert.equal(apply(f.target), 0);
  assert.equal(inventory.findShipItemById(TARGET).conditionState.damage, 0.1);
  assert.equal(f.deliveries.length, 0);
});

test("a remote repair cycle requires a fitted exterior on a powered weapon receiver", t => {
  const f = fixture(t);
  const service = new CreationService();
  const setPower = on => service.Handle_activate_ability([SOURCE, RECEIVER, on ? "online" : "offline"], f.source.session, {});
  assert.ok(f.begin());
  setPower(false);
  assert.equal(inventory.findItemById(RECEIVER).moduleState.online, false);
  f.tick();
  assert.equal(f.pending.size, 0);
  assert.equal(inventory.findShipItemById(TARGET).conditionState.damage, 0.03);
  assert.equal(inventory.findItemById(MAGAZINE).stacksize, 10);
  assert.equal(f.begin(), null);
  setPower(true);
  const detached = inventory.updateInventoryItem(SOURCE, ship => {
    const info = JSON.parse(ship.customInfo);
    info[creation.CREATION_STATE_KEY].hardpoints.find(slot => slot.interiorItemID === RECEIVER).attachedItemID = null;
    return { ...ship, customInfo: JSON.stringify(info) };
  });
  assert.equal(detached.success, true);
  assert.equal(f.begin(), null);
  assert.equal(f.pending.size, 0);
});

test("3712181 Creation fits one crafted repairer on its receiver, reloads its magazine and repairs another ship", t => {
  const f = fixture(t, { ammo: 207, cargoRepairer: "crafted" });
  const service = new CreationService();
  const savedSlot = () => creation.readCreationState(inventory.findShipItemById(SOURCE)).hardpoints
    .find(slot => slot.interiorItemID === RECEIVER && slot.hardpointIndex === 0);
  const commit = change => unwrapMarshalValue(service.Handle_commit_management_draft([SOURCE, [change]], f.source.session));
  assert.equal(savedSlot().attachedItemID, null);
  const placement = creation.readCreationState(inventory.findShipItemById(SOURCE)).interiorPlacements
    .find(part => part.itemID === RECEIVER);
  const move = { op: "move", itemID: RECEIVER, partID: placement.partID, x: placement.x, y: placement.y, z: placement.z,
    rotationX: placement.rotation.x, rotationY: placement.rotation.y, rotationZ: placement.rotation.z };
  assert.ok(commit({ ...move, rotationZ: 45 }).some(error => error.params.reason === "UNSUPPORTED_GRID_TRANSFORM"));
  assert.ok(commit({ ...move, x: 999 }).some(error => error.params.reason === "CELL_OUTSIDE_PART"));
  assert.ok(commit({ op: "attach", interiorItemID: RECEIVER, hardpointIndex: 0, attachedItemID: MODULE,
    typeID: REPAIRER, sourceLocationID: TARGET, sourceFlagID: inventory.ITEM_FLAGS.CARGO_HOLD })
    .some(error => error.code === "item_unavailable"));
  assert.deepEqual(commit({ op: "attach", interiorItemID: RECEIVER, hardpointIndex: 0, attachedItemID: MODULE,
    typeID: REPAIRER, sourceLocationID: SOURCE, sourceFlagID: inventory.ITEM_FLAGS.CARGO_HOLD }), []);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  assert.equal(savedSlot().attachedItemID, MODULE);
  const fitted = inventory.findItemById(MODULE);
  assert.deepEqual([fitted.locationID, fitted.flagID, fitted.singleton], [SOURCE, creation.CREATION_FITTING_FLAG_ID, 1]);
  assert.deepEqual(fitted.chemistryVariant, { quantity: 1, properties: catalog.defaultProperties[REPAIRER] });
  const remainder = inventory.listContainerItems(PILOT, SOURCE, inventory.ITEM_FLAGS.CARGO_HOLD)
    .filter(item => item.typeID === REPAIRER);
  assert.equal(remainder.length, 1);
  assert.deepEqual(remainder[0].chemistryVariant, { quantity: 2, properties: catalog.defaultProperties[REPAIRER] });
  const effectiveOnline = () => creation.getCreationDogmaContext(inventory.findShipItemById(SOURCE), PILOT)
    .data.moduleItems.find(item => item.itemID === MODULE).moduleState.online;
  assert.equal(inventory.findItemById(RECEIVER).moduleState.online, false);
  assert.equal(effectiveOnline(), false);
  const beforePowerOn = f.notes.length;
  service.Handle_activate_ability([SOURCE, RECEIVER, "online"], f.source.session, {});
  assert.equal(inventory.findItemById(RECEIVER).moduleState.online, true);
  assert.equal(effectiveOnline(), true);
  const powerEvents = f.notes.slice(beforePowerOn).filter(notice => notice.name === "OnMultiEvent")
    .flatMap(notice => unwrapMarshalValue(notice.args)[0].map(([event]) => event));
  assert.ok(powerEvents.some(event => event[0] === "OnGodmaShipEffect" &&
    event[1] === MODULE && event[2] === 16 && event[4] === 1 && event[5] === 1));
  const loaded = unwrapMarshalValue(service.Handle_activate_ability([SOURCE, MODULE, "reload"],
    f.source.session, { type_id: CHARGE, ammo_item_ids: [MAGAZINE], ammo_location_id: SOURCE }));
  assert.equal(loaded.qty, 200);
  assert.equal(inventory.findItemById(MAGAZINE).chemistryVariant.quantity, 7);
  const rows = inventory.listContainerItems(PILOT, MODULE, 184);
  assert.equal(rows.length, 1);
  assert.deepEqual([rows[0].typeID, rows[0].stacksize, rows[0].singleton], [CHARGE, 200, 0]);
  assert.ok(f.begin());
  f.tick();
  assert.equal(inventory.findItemById(rows[0].itemID).stacksize, 199);
  assert.equal(inventory.findItemById(MAGAZINE).chemistryVariant.quantity, 7);
  assert.ok(Math.abs(inventory.findShipItemById(TARGET).conditionState.damage - 0.003) < 1e-12);
  assert.deepEqual(f.ticks().at(-1).args, [MODULE, TARGET, 0.5]);
  f.end();
});

test("3712181 Creation maps a packaged repairer drag to a real fitted unit and leaves its source stack in cargo", t => {
  const f = fixture(t, { damage: 0.5, ammo: 2, cargoRepairer: "packaged" });
  const service = new CreationService();
  const cargoFlag = inventory.ITEM_FLAGS.CARGO_HOLD;
  const grant = inventory.grantItemsToCharacterLocation(PILOT + 1, TARGET, cargoFlag, [{ itemType: REPAIRER, quantity: 3 }]);
  assert.equal(grant.success, true);
  const otherStack = grant.data.items[0];
  const drag = { op: "attach", attachedItemID: -1, sourceItemID: MODULE, typeID: REPAIRER,
    interiorItemID: RECEIVER, hardpointIndex: 0, sourceLocationID: SOURCE, sourceFlagID: cargoFlag };
  const commit = (...changes) => unwrapMarshalValue(service.Handle_commit_management_draft([SOURCE, changes], f.source.session));
  const state = () => creation.readCreationState(inventory.findShipItemById(SOURCE));
  const attachedID = () => state().hardpoints.find(point => point.interiorItemID === RECEIVER && point.hardpointIndex === 0).attachedItemID;
  assert.ok(commit(drag, { ...drag, attachedItemID: -2, sourceItemID: otherStack.itemID, sourceLocationID: TARGET })
    .some(error => error.code === "item_unavailable"));
  assert.ok(commit({ ...drag, sourceLocationID: TARGET }).some(error => error.code === "item_unavailable"));
  assert.deepEqual(commit(drag, { op: "detach", attachedItemID: -1, destLocationID: SOURCE, destFlagID: cargoFlag }), []);
  assert.equal(attachedID(), null);
  assert.equal(inventory.findItemById(otherStack.itemID).stacksize, 3);
  assert.equal(inventory.findItemById(MODULE).stacksize, 3);

  assert.deepEqual(commit(drag), []);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  const fittedID = attachedID();
  assert.ok(Number.isSafeInteger(fittedID) && fittedID > 0 && fittedID !== MODULE);
  const fitted = inventory.findItemById(fittedID);
  const source = inventory.findItemById(MODULE);
  assert.deepEqual([source.typeID, source.locationID, source.flagID, source.singleton, source.stacksize],
    [REPAIRER, SOURCE, cargoFlag, 0, 2]);
  assert.deepEqual([fitted.typeID, fitted.locationID, fitted.flagID, fitted.singleton, fitted.stacksize],
    [REPAIRER, SOURCE, creation.CREATION_FITTING_FLAG_ID, 1, 1]);
  assert.deepEqual(state().modules.filter(item => item.typeID === REPAIRER).map(item => item.itemID), [fittedID]);
  service.Handle_activate_ability([SOURCE, RECEIVER, "online"], f.source.session, {});
  const beforeReload = f.notes.length;
  const loaded = unwrapMarshalValue(service.Handle_activate_ability([SOURCE, fittedID, "reload"],
    f.source.session, { type_id: CHARGE, ammo_item_ids: [MAGAZINE], ammo_location_id: SOURCE }));
  assert.equal(loaded.qty, 2);
  const loadedFields = snapshot => {
    const module = unwrapMarshalValue(snapshot).modules[fittedID];
    return [module.loaded_type_id, module.loaded_count];
  };
  const reloadNotices = f.notes.slice(beforeReload);
  const reloadUpdate = reloadNotices.find(n => n.name === "OnCreationChanged");
  assert.ok(reloadUpdate);
  assert.deepEqual(loadedFields(reloadUpdate.args[1]), [null, 0]);
  const prime = reloadNotices.find(n => n.name === "OnGodmaPrimeItem");
  assert.equal(prime?.args[0], fittedID);
  const { invItem } = unwrapMarshalValue(prime.args[1]);
  const primeRow = Object.fromEntries(invItem.header.map((column, index) => [column, invItem.line[index]]));
  const magazine = inventory.listContainerItems(PILOT, fittedID, 184)[0];
  assert.deepEqual([primeRow.itemID, primeRow.typeID, primeRow.locationID, primeRow.flagID, primeRow.stacksize, primeRow.singleton],
    [magazine.itemID, CHARGE, fittedID, 184, 2, 0]);
  assert.deepEqual(loadedFields(service.Handle_get_creation([SOURCE], f.source.session)), [null, 0]);
  const docked = { ...f.source.session, _space: null, stationid: 60000001 };
  assert.deepEqual(loadedFields(service.Handle_get_creation([SOURCE], docked)), [null, 0]);
  const otherActiveShip = { ...docked, shipid: TARGET };
  assert.deepEqual(loadedFields(service.Handle_get_creation([SOURCE], otherActiveShip)), [CHARGE, 2]);
  const previousBuild = { ...f.source.session, clientBuild: 3693609 };
  assert.deepEqual(loadedFields(service.Handle_get_creation([SOURCE], previousBuild)), [CHARGE, 2]);

  assert.equal(f.begin(FORWARD, MODULE), null);
  assert.ok(f.begin(FORWARD, fittedID));
  const beforeFiring = f.notes.length;
  f.tick();
  assert.deepEqual(f.ticks().at(-1).args, [fittedID, TARGET, 0.5]);
  const lastRound = inventory.listContainerItems(PILOT, fittedID, 184)[0];
  assert.equal(lastRound.stacksize, 1);
  const firstShotRows = f.notes.slice(beforeFiring).filter(n => n.characterID === PILOT && n.name === "OnItemsChanged")
    .flatMap(n => n.args[0].items.map(row => row.fields));
  assert.ok(firstShotRows.some(row => row.itemID === lastRound.itemID && row.locationID === fittedID && row.stacksize === 1));
  const beforeLastRound = f.notes.length;
  f.aim(FORWARD, fittedID);
  f.tick();
  assert.equal(inventory.listContainerItems(PILOT, fittedID, 184).length, 0);
  const cleared = f.notes.slice(beforeLastRound).filter(n => n.characterID === PILOT && n.name === "OnItemsChanged")
    .flatMap(n => n.args[0].items.map(row => row.fields));
  assert.ok(cleared.some(row => row.itemID === lastRound.itemID && row.locationID === 6));
  const afterLastRound = inventory.findShipItemById(TARGET).conditionState.damage;
  const capacitor = space.skillShotInterop.getEntityCapacitorAmount(f.source);
  assert.ok(afterLastRound < 0.473);
  f.aim(FORWARD, fittedID);
  f.tick();
  assert.equal(f.pending.size, 0);
  assert.equal(inventory.findShipItemById(TARGET).conditionState.damage, afterLastRound);
  assert.equal(space.skillShotInterop.getEntityCapacitorAmount(f.source), capacitor);
  assert.deepEqual(f.ticks().at(-1).args, [fittedID, null, null]);

  assert.ok(!f.notes.slice(beforeFiring).some(n => n.name === "OnCreationChanged"));
});

test("3712181 rejects a two-receiver draft atomically when only one repairer remains", t => {
  const f = fixture(t, { ammo: 2, cargoRepairer: "packaged", repairerCount: 1 });
  const service = new CreationService();
  const cargoFlag = inventory.ITEM_FLAGS.CARGO_HOLD;
  const commit = (...changes) => unwrapMarshalValue(service.Handle_commit_management_draft([SOURCE, changes], f.source.session));
  const grant = inventory.grantItemsToCharacterLocation(PILOT, SOURCE, cargoFlag, [{ itemType: WEAPON_RECEIVER, quantity: 1 }]);
  assert.equal(grant.success, true);
  const secondReceiver = grant.data.items[0].itemID;
  const mount = getCreationPart(getCreationTemplate(HULL).parts[1].type_id).hardpoints.weapons[0];
  const [x, y, z] = mount.position, [rotationX, rotationY, rotationZ, rotationW] = mount.rotation;
  assert.deepEqual(commit(
    { op: "add", itemID: secondReceiver, typeID: WEAPON_RECEIVER, partID: 2,
      x: -2, y: 6, z: 0, rotationX: 0, rotationY: 0, rotationZ: 0, sourceLocationID: SOURCE, sourceFlagID: cargoFlag },
    { op: "place", interiorItemID: secondReceiver, hardpointIndex: 0, partID: 1, x, y, z, rotationX, rotationY, rotationZ, rotationW },
  ), []);
  const slots = () => creation.readCreationState(inventory.findShipItemById(SOURCE)).hardpoints
    .filter(point => point.interiorItemID === RECEIVER || point.interiorItemID === secondReceiver);
  const attach = (receiverID, draftID) => ({ op: "attach", attachedItemID: draftID, sourceItemID: MODULE, typeID: REPAIRER,
    interiorItemID: receiverID, hardpointIndex: 0, sourceLocationID: SOURCE, sourceFlagID: cargoFlag });
  assert.deepEqual(slots().map(point => point.attachedItemID), [null, null]);
  const rejected = commit(attach(RECEIVER, -1), attach(secondReceiver, -2));
  assert.ok(rejected.some(error => error.code === "item_unavailable" && error.moduleItemID === secondReceiver));
  assert.deepEqual(slots().map(point => point.attachedItemID), [null, null]);
  assert.equal(inventory.findItemById(MODULE).stacksize, 1);
  assert.equal(inventory.findItemById(MODULE).flagID, cargoFlag);
  const restock = inventory.grantItemsToCharacterLocation(PILOT, SOURCE, cargoFlag,
    [{ itemType: REPAIRER, quantity: 1, options: { singleton: 0 } }]);
  assert.equal(restock.success, true);
  assert.equal(inventory.findItemById(MODULE).stacksize, 2);
  assert.deepEqual(commit(attach(RECEIVER, -1),
    { op: "move_attach", attachedItemID: -1, interiorItemID: secondReceiver, hardpointIndex: 0 },
    attach(RECEIVER, -2)), []);
  const realIDs = slots().map(slot => slot.attachedItemID);
  assert.equal(new Set(realIDs).size, 2);
  assert.ok(realIDs.includes(MODULE));
  for (const id of realIDs) {
    assert.ok(id > 0);
    const item = inventory.findItemById(id);
    assert.deepEqual([item.locationID, item.flagID, item.typeID, item.stacksize, item.singleton],
      [SOURCE, creation.CREATION_FITTING_FLAG_ID, REPAIRER, 1, 1]);
  }
  assert.equal(inventory.listContainerItems(PILOT, SOURCE, cargoFlag).filter(item => item.typeID === REPAIRER).length, 0);
});
