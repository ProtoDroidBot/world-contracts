import assert = require("node:assert/strict");
import fs = require("node:fs");
import os = require("node:os");
import path = require("node:path");
import test = require("node:test");

const config = require("../src/config");
const characterState = require("../src/services/character/characterState");
const explorationWorld = require("../src/services/frontier/explorationWorld");
const { createFileKnowledgeStore } = require("../src/services/frontier/explorationRuntime");
const destiny = require("../src/space/destiny");
const {
  createAssemblyMapDiscoveryHistory, getAssemblyMapDiscoveryHistory, prepareAssemblyMapDiscoveryAcquisition,
} = require("../src/services/frontier/assemblyMapDiscoveries");

const HERE = 30000001;
const THERE = 30000002;
const VIEWER = { userID: 17, characterID: 140000001 };
const OTHER = { userID: 17, characterID: 140000002 };
const REVISION = "a".repeat(64);
const WORLD = `3767371-${REVISION}`;
const OPEN = () => true;
const NO_LIVE = () => false;

function fixture(t: test.TestContext) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "assembly-map-discovery-"));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

test("persisted discovery facts are isolated, dated, and redacted independently of live state", (t) => {
  const directory = fixture(t);
  const makeHistory = () => createAssemblyMapDiscoveryHistory(createFileKnowledgeStore(directory));
  const asset = {
    itemID: 700, systemID: HERE, typeID: 95627, category: "assembly", name: "Found Catapult",
    position: { x: 1, y: 2, z: 3 }, status: "online", lastObservedAtMs: 200,
  };
  const catapult = {
    id: "catapult:700", kind: "catapult", status: "active", sourceItemID: 700, sourceSystemID: HERE,
    destinationItemID: null, destinationSystemID: THERE, lastObservedAtMs: 200,
  };
  const history = makeHistory();
  history.record(VIEWER, [{ asset, catapult }]);
  history.record(VIEWER, [{ asset: { ...asset, name: "Older event", lastObservedAtMs: 100 } }]);
  const reopened = makeHistory();
  assert.deepEqual(reopened.project(OTHER, null, OPEN, NO_LIVE), { assets: [], links: [] });
  assert.deepEqual(reopened.project({ ...VIEWER, userID: 18 }, null, OPEN, NO_LIVE), { assets: [], links: [] });
  assert.deepEqual(reopened.project(VIEWER, HERE, OPEN, NO_LIVE), { assets: [asset], links: [catapult] });
  assert.deepEqual(reopened.project(VIEWER, HERE, OPEN, () => true), { assets: [], links: [] });
  assert.deepEqual(reopened.project(VIEWER, HERE, id => id === HERE, NO_LIVE).links,
    [{ ...catapult, destinationSystemID: null, status: "unknown" }]);

  reopened.record(VIEWER, [{ asset: { ...asset, lastObservedAtMs: 300, status: "offline" }, reportedDestination: THERE }]);
  assert.equal(reopened.project(VIEWER, HERE, OPEN, NO_LIVE).links[0].lastObservedAtMs, 200);
  reopened.record(VIEWER, [{ asset: { ...asset, lastObservedAtMs: 400 }, catapult: null }]);
  assert.deepEqual(makeHistory().project(VIEWER, HERE, OPEN, NO_LIVE).links, []);
});

test("discovery acquisition records only accepted, current scene presentation and deduplicates bootstrap replay", (t) => {
  const directory = fixture(t);
  const previousBuild = config.clientBuild;
  const previousProfile = config.clientCompatibilityProfile;
  const prior = { ...process.env };
  config.clientBuild = 3767371;
  config.clientCompatibilityProfile = "frontier";
  process.env.EVEJS_GAMESTORE_DATA_DIR = path.join(directory, "data");
  process.env.EVEJS_EXPLORATION_WORLD_PATH = "fixture";
  t.after(() => {
    config.clientBuild = previousBuild;
    config.clientCompatibilityProfile = previousProfile;
    for (const key of ["EVEJS_GAMESTORE_DATA_DIR", "EVEJS_EXPLORATION_WORLD_PATH"]) {
      if (prior[key] === undefined) delete process.env[key];
      else process.env[key] = prior[key];
    }
  });
  t.mock.method(explorationWorld, "getConfiguredExplorationWorld", () => ({ revision: REVISION, systems: new Set([HERE, THERE]) }));
  t.mock.method(characterState, "peekCharacterRecord", () => ({ accountId: VIEWER.userID }));
  let now = 1000;
  t.mock.method(Date, "now", () => now);

  const entity = {
    kind: "deployable", categoryID: 22, typeID: 95627, itemID: 700, systemID: HERE, ownerID: OTHER.characterID,
    itemName: "Found Catapult", mode: "STOP", persistSpaceState: true, assembly_status: 2,
    component_activate: [true, null], position: { x: 1, y: 2, z: 3 }, targetSolarsystemID: THERE, activationState: 2,
  };
  const session = { userid: VIEWER.userID, characterID: VIEWER.characterID, clientID: 9, socket: {},
    _space: { systemID: HERE, visibleDynamicEntityIDs: new Set<number>() } };
  const scene = { systemID: HERE, sessions: new Map([[9, session]]), dynamicEntities: new Map([[700, entity]]) };
  const records = () => getAssemblyMapDiscoveryHistory(WORLD).project(VIEWER, HERE, OPEN, NO_LIVE);
  const acquisition = (entities = [entity], initial = false) => {
    const crData = destiny.buildCrDataUpdate(entity, "frontier", session);
    const updates = [{ payload: ["AddBalls2", [[Buffer.alloc(0), { items: [[entity.itemID, crData]] }]]] }];
    return prepareAssemblyMapDiscoveryAcquisition(scene, session, entities, updates, initial);
  };

  const undelivered = acquisition();
  assert.equal(typeof undelivered, "function");
  undelivered();
  assert.deepEqual(records(), { assets: [], links: [] });
  assert.equal(acquisition([{ ...entity }]), null);
  assert.equal(prepareAssemblyMapDiscoveryAcquisition(scene, session, [entity], []), null);
  const stale = acquisition();
  session._space = { systemID: HERE, visibleDynamicEntityIDs: new Set([700]) };
  stale();
  assert.deepEqual(records(), { assets: [], links: [] });

  const delivered = acquisition([entity], true);
  entity.itemName = "Changed before commit";
  delivered();
  assert.equal(records().assets[0].name, "Found Catapult");
  assert.equal(records().assets[0].status, "online");
  assert.deepEqual(records().assets[0].position, { x: 1, y: 2, z: 3 });
  assert.equal(records().links[0].destinationSystemID, THERE);

  now = 2000;
  session._space = { systemID: HERE, visibleDynamicEntityIDs: new Set([700]) };
  acquisition([entity], true)();
  assert.equal(records().assets[0].lastObservedAtMs, 1000);
  acquisition()();
  assert.equal(records().assets[0].lastObservedAtMs, 2000);
});
