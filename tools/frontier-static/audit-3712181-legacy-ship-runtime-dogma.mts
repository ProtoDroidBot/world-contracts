import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

const scriptPath = fileURLToPath(import.meta.url);
const repo = path.resolve(path.dirname(scriptPath), "../..");
const require = createRequire(import.meta.url);
const runtimePath = "server/src/";
const fittingPath = runtimePath + "services/fitting/liveFittingState.js";
const creationPath = runtimePath + "services/frontier/creationRuntime.js";
const migrationPath = runtimePath + "services/frontier/reflexCreationMigration.js";
const dogmaPath = runtimePath + "services/dogma/dogmaService.js";
const spacePath = runtimePath + "space/runtime.js";
const catalogPath = runtimePath + "services/frontier/data/";
const localRequire = name => require(path.join(repo, name));
const hash = filename => createHash("sha256").update(readFileSync(filename)).digest("hex");
const BUILD = 3712181;
const STATION = 64000001;
const SYSTEM = 30000004;
const FUEL_TYPE = 77818;
const STARTUP_ORDER = [95318, 95325, 95320, 97359, 97360];
const FITTED_CASES = [
  { typeID: 84213, name: "Crawler with Embark", fit: [[77753, "ENGINE_SLOT"]] },
  { typeID: 87847, name: "Reflex with Embark and Autocannon", fit: [[77753, "ENGINE_SLOT"], [92402, "HI_SLOT_0"]] },
];

function diffAttributes(before, after) {
  const count = { equal: 0, changed: 0, added: 0, removed: 0 };
  const differences = {};
  const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
  for (const id of keys) {
    const previous = before[id];
    const current = after[id];
    if (previous === current || (typeof previous === "number" && typeof current === "number" &&
        Math.abs(previous - current) <= Math.max(1e-9, Math.max(Math.abs(previous), Math.abs(current)) * 1e-10))) {
      count.equal++;
      continue;
    }
    count[previous === undefined ? "added" : current === undefined ? "removed" : "changed"]++;
    differences[id] = [previous ?? null, current ?? null];
  }
  return { count, differences };
}

function requireIsolatedStore() {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const storeRoot = realpathSync(process.env.EVEJS_TEST_STORE_ROOT);
  assert.equal(path.dirname(storeRoot), realpathSync(os.tmpdir()));
  assert.ok(path.basename(storeRoot).startsWith("evejs-test-store-"));
  const attestationFile = realpathSync(process.env.EVEJS_TEST_STORE_ATTESTATION);
  assert.equal(path.dirname(attestationFile), storeRoot);
  const attestation = JSON.parse(readFileSync(attestationFile, "utf8"));
  assert.equal(attestation.kind, "evejs-test-store");
  assert.equal(attestation.createdBy, "server/tests/helpers/isolatedGameStore.js");
  assert.equal(realpathSync(attestation.storeRoot), storeRoot);
  const dataDir = realpathSync(process.env.EVEJS_GAMESTORE_DATA_DIR);
  assert.equal(dataDir, path.join(storeRoot, "data"));
  assert.equal(dataDir, realpathSync(attestation.dataDir));
  assert.equal(realpathSync(process.env.EVEJS_CONFIG_DIR), path.join(storeRoot, "config"));
  return storeRoot;
}

function runIsolated(output) {
  const storeRoot = requireIsolatedStore();
  localRequire("server/tests/helpers/isolatedGameStore.js").markTestProcessForIsolatedStore();
  const config = localRequire(runtimePath + "config");
  assert.equal(config.clientBuild, BUILD);
  assert.equal(config.clientCompatibilityProfile, "frontier");
  const database = localRequire(runtimePath + "gameStore");
  assert.equal(realpathSync(database._dataDir), path.join(storeRoot, "data"));
  assert.equal(realpathSync(database._sqliteDbPath), path.join(storeRoot, "gamestore.sqlite"));
  const inventory = localRequire(runtimePath + "services/inventory/itemStore.js");
  const reference = localRequire(runtimePath + "services/_shared/referenceData.js");
  const catalog = localRequire(runtimePath + "services/frontier/creationStaticData.js");
  const fitting = localRequire(fittingPath);
  const creation = localRequire(creationPath);
  const migration = localRequire(migrationPath);
  const space = localRequire(spacePath);
  const DogmaService = localRequire(dogmaPath);
  const dogma = new DogmaService();
  const published = localRequire(catalogPath + "legacyShipCreations3712181.json");
  const unpublished = localRequire(catalogPath + "unpublishedLegacyShipCreations3712181.json");
  const convertIDs = new Set([87847, ...Object.keys(published.ships).map(Number), ...Object.keys(unpublished.ships).map(Number)]);
  const shipRows = reference.readStaticRows(reference.TABLE.SHIP_TYPES);
  assert.equal(convertIDs.size, 72);
  assert.equal(shipRows.length, 88);
  const nativeTable = database.read(reference.TABLE.CREATION_TEMPLATES, "/");
  assert.equal(nativeTable.success, true, nativeTable.errorMsg);
  const nativeIDs = new Set(Object.values<{ _key?: number; typeID?: number }>(nativeTable.data.templates)
    .map(row => Number(row._key ?? row.typeID)));
  assert.equal(nativeIDs.size, 11);
  const scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  database.ensureTable("items");
  const definitions = {};
  const dogmaTable = reference.readStaticTable(reference.TABLE.TYPE_DOGMA);
  for (const [id, entry] of Object.entries<{ name: string; attributeName: string }>(dogmaTable.attributeTypesByID)) {
    definitions[id] = entry.name || entry.attributeName;
  }

  function capture(ship, character, session) {
    const docked = dogma._buildShipAttributes(character, ship, session);
    const inSpace = { ...session, stationID: null, stationid: null, _space: { systemID: SYSTEM, shipID: ship.itemID } };
    const entity = space._testing.buildShipEntityForTesting(inSpace, ship, SYSTEM);
    scene.dynamicEntities.set(ship.itemID, entity);
    let spaceDogma;
    try {
      assert.equal(space.getShipAttributeSnapshot(inSpace)?.itemID, ship.itemID);
      spaceDogma = dogma._buildShipAttributes(character, ship, inSpace);
    } finally {
      scene.dynamicEntities.delete(ship.itemID);
    }
    const { conditionState } = inventory.findShipItemById(ship.itemID);
    return {
      itemDogma: fitting.buildEffectiveItemAttributeMap(ship),
      dockedDogma: docked,
      spacePassiveDogma: entity.passiveDerivedState.attributes,
      spaceDogma,
      flight: {
        baseMass: entity.baseMass,
        mass: entity.mass,
        dogmaMaxVelocity: entity.dogmaMaxVelocity,
        maxVelocity: entity.maxVelocity,
        warpSpeedAU: entity.warpSpeedAU,
        inertia: entity.inertia,
        alignTime: entity.alignTime,
      },
      conditionState,
      creationCapacities: catalog.getCreationTemplateForItem(ship)
        ? creation.getCreationStateCapacities(ship, character.characterID, creation.readCreationState(ship))
        : null,
      modules: inventory.listContainerItems(character.characterID, ship.itemID).map(item => ({
        itemID: item.itemID, typeID: item.typeID, flagID: item.flagID, moduleState: item.moduleState,
        dogma: fitting.buildEffectiveItemAttributeMap(item),
      })),
    };
  }

  function setFixtureFuel(ship, condition, quantity) {
    const nextCondition = quantity ? {
      ...condition, fuelCharge: quantity, fuelTypeID: FUEL_TYPE, fuelQueue: [{ fuelTypeID: FUEL_TYPE, quantity }],
    } : condition;
    assert.ok(inventory.updateShipItem(ship.itemID, item => ({ ...item, conditionState: nextCondition })).success);
  }

  function enableStockModules(ship, characterID) {
    const changes = [];
    const moduleItems = inventory.listContainerItems(characterID, ship().itemID);
    const powerable = moduleItems.filter(item =>
      item.moduleState?.online === false &&
      fitting.getTypeDogmaEffects(item.typeID).has(16) &&
      creation.getCreationModuleAbilities(item.typeID).length);
    const priority = typeID => STARTUP_ORDER.includes(typeID) ? STARTUP_ORDER.indexOf(typeID) : STARTUP_ORDER.length;
    powerable.sort((left, right) => priority(left.typeID) - priority(right.typeID));
    for (const item of powerable) {
      const result = creation.setCreationModuleOnlineState(ship(), characterID, item.itemID, true);
      changes.push({ typeID: item.typeID, itemID: item.itemID, success: result.success, errorMsg: result.errorMsg });
    }
    return changes;
  }

  function auditShip(metadata, index, fit = []) {
    const { typeID } = metadata;
    const cohort = convertIDs.has(typeID) ? "conversion" : nativeIDs.has(typeID) ? "retail-creation" : "excluded";
    assert.ok(cohort !== "excluded" || Object.hasOwn(unpublished.excluded, typeID));
    const characterID = 990372000 + index;
    const shipID = 9943720000000 + 10 * index;
    const character = { characterID, accountId: 1, characterName: "Dogma audit",
      corporationID: 1000442, solarSystemID: SYSTEM, stationID: STATION, shipID };
    const session = { characterID, shipID, shipid: shipID, stationid: STATION, stationID: STATION,
      compatibilityProfile: "frontier", clientBuild: BUILD };
    assert.ok(database.write("characters", String(characterID), character, { transient: true }).success);
    const seed = (itemID, itemTypeID, locationID, flagID, state) => {
      const item = inventory.buildInventoryItem({
        itemID, typeID: itemTypeID, ownerID: characterID, locationID, flagID, singleton: 1, ...state,
      });
      assert.ok(database.write("items", String(itemID), item).success);
    };
    seed(shipID, typeID, STATION, inventory.ITEM_FLAGS.HANGAR, {
      conditionState: { charge: 0.25, shieldCharge: 0.5, armorDamage: 0.1, damage: 0.2 },
    });
    for (const [offset, [moduleID, flag]] of fit.entries()) {
      const flagID = inventory.ITEM_FLAGS[flag] ?? (flag === "HI_SLOT_0" ? 27 : undefined);
      assert.ok(Number.isInteger(flagID), flag);
      seed(shipID + offset + 1, moduleID, shipID, flagID, { moduleState: { online: true } });
    }
    inventory.resetInventoryStoreForTests();
    const ship = () => inventory.findShipItemById(shipID);
    assert.ok(ship(), `missing seeded hull ${typeID}`);
    const evidence = { typeID, name: metadata.name, cohort, testFit: fit,
      states: {} as Record<string, ReturnType<typeof capture>>,
      powerOnAttempts: [] as ReturnType<typeof enableStockModules>,
      errors: {} as Record<string, unknown>,
      comparisons: {} as Record<string, Record<string, ReturnType<typeof diffAttributes>>>,
    };
    if (cohort === "conversion") {
      assert.equal(catalog.getCreationTemplateForItem(ship()), null);
      evidence.states.legacy = capture(ship(), character, session);
      const { conditionState } = evidence.states.legacy;
      const fuel = Math.min(10, Math.floor(evidence.states.legacy.dockedDogma[5633] || 0));
      if (fuel > 0) {
        setFixtureFuel(ship(), conditionState, fuel);
        evidence.states.legacyFueled = capture(ship(), character, session);
        setFixtureFuel(ship(), conditionState, 0);
      }
      const activation = migration.activateLegacyShipCreation(characterID, shipID);
      if (!activation.success) {
        evidence.errors = { activation };
        return evidence;
      }
      assert.equal(activation.data.item.itemID, shipID);
      assert.equal(activation.data.item.typeID, typeID);
      evidence.states.creation = capture(ship(), character, session);
    } else if (catalog.getCreationTemplateForItem(ship())) {
      const activation = creation.ensureCreationState(ship(), characterID);
      if (!activation.success) {
        evidence.errors = { activation };
        return evidence;
      }
      evidence.states.creation = capture(ship(), character, session);
    } else {
      evidence.states.legacy = capture(ship(), character, session);
    }
    if (evidence.states.creation) {
      const fuel = Math.min(evidence.states.legacyFueled?.conditionState.fuelCharge ?? 10,
        Math.floor(evidence.states.creation.creationCapacities?.fuelCapacity || 0));
      evidence.powerOnAttempts = enableStockModules(ship, characterID);
      setFixtureFuel(ship(), inventory.findShipItemById(shipID).conditionState, fuel);
      evidence.states.poweredStock = capture(ship(), character, session);
      const powerOff = creation.setCreationPowerState(ship(), characterID, true);
      if (powerOff.success) {
        evidence.states.poweredOff = capture(ship(), character, session);
      } else {
        evidence.errors = { powerOff };
      }
    }
    const comparisons = [
      ["legacyToCreation", "legacy", "creation"],
      ["legacyToPoweredStock", evidence.states.legacyFueled ? "legacyFueled" : "legacy", "poweredStock"],
      ["poweredToPoweredOff", "poweredStock", "poweredOff"],
    ];
    for (const [label, before, after] of comparisons) {
      if (!evidence.states[before] || !evidence.states[after]) continue;
      evidence.comparisons[label] = Object.fromEntries(
        ["itemDogma", "dockedDogma", "spacePassiveDogma", "spaceDogma"].map(surface => [
          surface, diffAttributes(evidence.states[before][surface], evidence.states[after][surface]),
        ]),
      );
    }
    return evidence;
  }

  const hulls = shipRows.map((row, index) => auditShip(row, index));
  const fitted = FITTED_CASES.map(({ typeID, name, fit }, index) => ({
    ...auditShip(shipRows.find(row => row.typeID === typeID), shipRows.length + index, fit),
    name,
  }));
  const fingerprints = [fittingPath, creationPath, migrationPath, dogmaPath, spacePath,
    catalogPath + "legacyShipCreations3712181.json", catalogPath + "unpublishedLegacyShipCreations3712181.json",
    catalogPath + "reflexCreation3712181.json"];
  mkdirSync(path.dirname(output), { recursive: true });
  writeFileSync(output, JSON.stringify({
    build: BUILD, systemID: SYSTEM, stationID: STATION,
    inputs: Object.fromEntries(fingerprints.map(name => [name, hash(path.join(repo, name))])),
    baselineManifest: hash(path.join(process.env.EVEJS_TEST_STORE_BASELINE_ROOT, "manifest.json")),
    definitions, hulls, fitted,
  }, null, 2) + "\n");
  const failures = [...hulls, ...fitted].filter(row => Object.keys(row.errors).length).map(row => [row.typeID, row.errors]);
  console.log(JSON.stringify({ output, hulls: hulls.length, converted: hulls.filter(row =>
    row.cohort === "conversion" && row.states.creation).length, fitted: fitted.length, failures }));
}

const { values: args } = parseArgs({ options: {
  baseline: { type: "string", default: "_local/frontier-gameStore/3712181" },
  output: { type: "string", default: "_local/legacy-ship-dogma-parity-3712181/runtime-audit.json" },
  isolated: { type: "boolean" },
} });
const output = path.resolve(args.output);
if (args.isolated) {
  runIsolated(output);
} else {
  const { createIsolatedGameStore } = localRequire("server/tests/helpers/isolatedGameStore.js");
  const store = await createIsolatedGameStore({ baselineRoot: path.resolve(args.baseline) });
  try {
    const child = spawnSync(process.execPath, [scriptPath, "--isolated", "--output", output], {
      cwd: repo, stdio: "inherit", env: { ...process.env, ...store.env,
        EVEJS_CLIENT_BUILD: String(BUILD), EVEJS_CLIENT_BUILD_PROFILE: "frontier-3712181" },
    });
    if (child.error) throw child.error;
    process.exitCode = child.status ?? 1;
  } finally {
    store.cleanup();
  }
}
