import assert = require("node:assert/strict");
import test = require("node:test");

import type { AssemblyMapAsset, AssemblyMapLink } from "../src/services/frontier/assemblyMapProjection";

const config = require("../src/config");
const { marshalDecode, marshalEncode } = require("../src/network/tcp/utils/marshal");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const characterState = require("../src/services/character/characterState");
const projection = require("../src/services/frontier/assemblyMapProjection");
const explorationRuntime = require("../src/services/frontier/explorationRuntime");
const explorationWorld = require("../src/services/frontier/explorationWorld");
const MapService = require("../src/services/map/mapService");

const SESSION = { userid: 55, characterID: 140000001, solarsystemid2: 30000001 };
const CURRENT = SESSION.solarsystemid2;
const VISITED = 30000002;
const CHARTED = 30000003;
const WIRE = { compatibilityProfile: "frontier" };

function asset(itemID: number, fields: Partial<AssemblyMapAsset> = {}): AssemblyMapAsset {
  return { itemID, typeID: 88092, systemID: CURRENT, category: "node", name: "Node", status: "online", position: null, ...fields };
}

function setup(t: test.TestContext, assets: AssemblyMapAsset[] = [], links: AssemblyMapLink[] = []) {
  const oldBuild = config.clientBuild;
  const oldProfile = config.clientCompatibilityProfile;
  const oldWorld = process.env.EVEJS_EXPLORATION_WORLD_PATH;
  config.clientCompatibilityProfile = "frontier";
  config.clientBuild = 3767371;
  process.env.EVEJS_EXPLORATION_WORLD_PATH = "fixture";
  t.after(() => {
    config.clientBuild = oldBuild;
    config.clientCompatibilityProfile = oldProfile;
    if (oldWorld === undefined) delete process.env.EVEJS_EXPLORATION_WORLD_PATH;
    else process.env.EVEJS_EXPLORATION_WORLD_PATH = oldWorld;
  });
  t.mock.method(characterState, "peekCharacterRecord", () => ({ accountId: SESSION.userid }));
  const world = { revision: "map-fixture", systems: new Set([CURRENT, VISITED, CHARTED]) };
  t.mock.method(explorationWorld, "getConfiguredExplorationWorld", () => world);
  t.mock.method(explorationRuntime, "getExplorationRuntime", () => ({
    hasVisitedSystem: (identity, id, revision) => identity.characterID === SESSION.characterID &&
      id === VISITED && revision === world.revision,
  }));
  const readProjection = t.mock.method(projection, "getOwnedAssemblyMapProjection", (characterID, systemIDs, canDisplay) => {
    return {
      assets: assets.filter(row => canDisplay(row.systemID) && (!systemIDs || systemIDs.includes(row.systemID))),
      links,
    };
  });
  const service = new MapService();
  const roundTrip = (value) => marshalDecode(marshalEncode(value, WIRE), WIRE);
  const query = (args: unknown[], session = SESSION) => unwrapMarshalValue(roundTrip(
    service.callMethod("GetAssemblyMapChannel", roundTrip(args), session, null),
  ));
  return { query, readProjection, world };
}

test("map channel requires the selected pilot and applies the native system open scope", (t) => {
  const { query, readProjection } = setup(t, [asset(100), asset(200, { systemID: CHARTED })]);
  assert.equal(query(["galaxy", "owned"], { ...SESSION, characterID: 0 }), null);
  assert.equal(query(["galaxy", "owned"], { ...SESSION, userid: 99 }), null);
  assert.equal(query(["galaxy", "tribe"]), null);
  assert.equal(query(["system", "ownedActive", CHARTED]), null);
  assert.equal(readProjection.mock.callCount(), 0);

  assert.deepEqual(query(["system", "ownedActive", VISITED]), { assets: [], links: [], nextCursor: null });
  assert.equal(query(["system", "ownedActive", BigInt(CURRENT)]).assets[0].itemID, "100");
  const result = query(["galaxy", "owned"]);
  assert.deepEqual(result.systems.map(row => row.systemID), [CURRENT, CHARTED]);
  assert.deepEqual(result.systems[0].counts, {
    node: { online: 1, offline: 0, unknown: 0 }, assembly: { online: 0, offline: 0, unknown: 0 },
  });
  config.clientBuild = 3693609;
  assert.equal(query(["galaxy", "owned"]), null);
});

test("inactive system links include their active context without making it a primary asset", (t) => {
  const power: AssemblyMapLink = {
    id: "power:100:200", kind: "power", sourceItemID: 100, sourceSystemID: CURRENT,
    destinationItemID: 200, destinationSystemID: CURRENT, status: "inactive",
  };
  const { query } = setup(t, [asset(100), asset(200, { status: "offline", category: "assembly" })], [power]);
  const active = query(["system", "ownedActive", CURRENT]);
  assert.deepEqual(active.assets.map(row => [row.itemID, row.context]), [["100", false]]);
  assert.deepEqual(active.links, []);
  const inactive = query(["system", "ownedInactive", CURRENT]);
  assert.deepEqual(inactive.assets.map(row => [row.itemID, row.context]), [["100", true], ["200", false]]);
  assert.deepEqual(inactive.links, [{ ...power, sourceItemID: "100", destinationItemID: "200" }]);
  assert.deepEqual(query(["galaxy", "owned"]).links, []);
});

test("map pages stay scoped to the pilot, channel, world and authorized rows", (t) => {
  const assets = Array.from({ length: 129 }, (_, index) => asset(index + 100));
  const { query, world } = setup(t, assets);
  const args = ["system", "ownedActive", CURRENT];
  const first = query(args);
  assert.equal(first.assets.length, 128);
  assert.equal(typeof first.nextCursor, "string");
  const next = [...args, first.nextCursor];
  assert.deepEqual(query(next).assets.map(row => row.itemID), ["228"]);
  assert.equal(query(next, { ...SESSION, characterID: SESSION.characterID + 1 }), null);
  assert.equal(query(["system", "ownedInactive", CURRENT, first.nextCursor]), null);
  world.revision = "second-world";
  assert.equal(query(next), null);
  world.revision = "map-fixture";
  assets[0].status = "offline";
  assert.equal(query(next), null);
});
