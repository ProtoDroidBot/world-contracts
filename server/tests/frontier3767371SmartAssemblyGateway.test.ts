const assert = require("node:assert/strict");
const test = require("node:test");
const { mountEvejsWebGateway } = require("../src/_secondary/express/evejsWebGateway");
const { createEvejsWebGatewayRuntime } = require("../src/_secondary/express/evejsWebGatewayRuntime");

const TOKEN = "smart-assembly-gateway-test";
const PROFILE = { id: "frontier-3767371", clientBuild: 3767371 };
const PILOT = 140976733;
const ASSEMBLY = 9007199254740990;
const SHIP = 299976751;
const FUEL = "299976752";

function mountRoutes(runtime, profile = PROFILE) {
  const routes = new Map();
  const add = (route, handler) => routes.set(route, handler);
  mountEvejsWebGateway({ get: add, post: add, all() {}, use() {} }, {
    gatewayRuntime: runtime,
    clientBuildProfile: profile,
  });
  return async (route, body = {}, token = TOKEN) => {
    const response: { status?: number; data?: any } = {};
    await routes.get(`/_evejs-web/v1${route}`)({
      headers: { "x-evejs-web-token": token },
      socket: { remoteAddress: "127.0.0.1" },
      body,
    }, {
      status(value) { response.status = value; return this; },
      json(value) { response.data = value; },
    });
    return response;
  };
}

test("the 3767371 Smart Assembly gateway scopes reads and actions to an authenticated held pilot", { timeout: 10000 }, async t => {
  const oldToken = process.env.EVEJS_WEB_GATEWAY_TOKEN;
  process.env.EVEJS_WEB_GATEWAY_TOKEN = TOKEN;
  t.after(() => {
    if (oldToken === undefined) delete process.env.EVEJS_WEB_GATEWAY_TOKEN;
    else process.env.EVEJS_WEB_GATEWAY_TOKEN = oldToken;
  });
  const web = require("../src/services/frontier/smartAssemblyWeb");
  const space = require("../src/space/runtime");
  const capability = {
    version: 1,
    operations: ["assemblies", "assembly", "assembly_fitting", "assembly_fitting_action", "assembly_fuel", "assembly_refuel_sources", "assembly_action"],
    actions: ["refuel"],
    fittingActions: ["fit", "unfit"],
  };
  t.mock.method(web, "getSmartAssemblyWebCapability", () => capability);
  t.mock.method(web, "readSmartAssemblyWeb", (session, operation, id) => {
    assert.equal(session.characterID, PILOT);
    assert.equal(session._space.shipID, SHIP);
    if (id !== null && id !== ASSEMBLY) {
      throw Object.assign(new Error("The assembly is unavailable."), { code: "ASSEMBLY_UNAVAILABLE" });
    }
    if (operation === "assembly_fitting") {
      return { assemblyID: String(id), typeID: "87119", revision: 0, modules: [], compatibleModules: [] };
    }
    return operation === "assemblies" ? { assemblies: [] } : { assembly: { itemID: String(id) } };
  });
  const acquired = { itemID: ASSEMBLY, typeID: 87119, kind: "deployable", ownerID: PILOT };
  const foreign = { ...acquired, itemID: ASSEMBLY - 1, ownerID: PILOT + 1 };
  const scene = { getVisibleEntitiesForSession: () => [acquired, foreign] };
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(web, "readSmartAssemblyScene", (session, liveScene, visible) => {
    assert.equal(session.characterID, PILOT);
    assert.equal(liveScene, scene);
    assert.deepEqual(visible, [acquired, foreign]);
    return new Set([ASSEMBLY]);
  });
  const networkLinks = [{ sourceItemID: String(ASSEMBLY), targetItemID: null, kind: "power", status: "invalid" }];
  const assemblyMarkerStatuses = [{ itemID: String(ASSEMBLY), status: "invalid" }];
  t.mock.method(web, "readSmartAssemblyNetworkScene", (session, liveScene, visible) => {
    assert.equal(session.characterID, PILOT);
    assert.equal(liveScene, scene);
    assert.deepEqual(visible, [acquired, foreign]);
    return { networkLinks, assemblyMarkerStatuses };
  });
  let releaseAction: () => void;
  let enteredAction: () => void;
  const proceed = new Promise<void>(resolve => { releaseAction = resolve; });
  const entered = new Promise<void>(resolve => { enteredAction = resolve; });
  let calls = 0;
  t.mock.method(web, "actOnSmartAssemblyWeb", async (session, id, action, items, ship, assertCurrent) => {
    assert.equal(session.characterID, PILOT);
    assert.equal(id, ASSEMBLY);
    assert.equal(action, "refuel");
    assert.deepEqual(items, { [FUEL]: 2 });
    assert.equal(ship, SHIP);
    assertCurrent();
    if (++calls === 2) {
      throw Object.assign(new Error("Refresh the assembly and cargo before retrying."), { code: "REQUEST_UNCERTAIN" });
    }
    if (calls === 3) {
      enteredAction();
      await proceed;
    }
    assertCurrent();
    return { assembly: { itemID: String(id) }, acknowledged: true };
  });
  t.mock.method(web, "actOnSmartAssemblyFittingWeb", async (session, id, action, fitting, assertCurrent) => {
    assert.equal(session.characterID, PILOT);
    assert.equal(id, ASSEMBLY);
    assert.equal(action, "fit");
    assert.deepEqual(fitting, { moduleItemID: Number(FUEL), sourceShipID: SHIP,
      revision: 0, relocationRevision: 0, placementID: "grid-0-0_0_0-0_0_0" });
    assertCurrent();
    return { assemblyID: String(id), acknowledged: true };
  });

  let held;
  const runtime = createEvejsWebGatewayRuntime({ serviceManager: { lookup: () => ({
    callMethod(_method, _args, session) {
      held = session;
      Object.assign(held, { characterID: PILOT, _space: { shipID: SHIP, systemID: 30000004 } });
    },
  }) } });
  t.after(() => {
    if (held) held._characterControlDisconnected = true;
    runtime.shutdown();
  });
  const selected = await runtime.selectCharacter({ args: [PILOT], session: { userid: 3 } });
  const context = { bridgeSessionID: selected.bridgeSessionID, session: { userid: 3 } };
  const detail = { ...context, assemblyID: String(ASSEMBLY) };
  const action = { ...detail, action: "refuel", sourceShipID: String(SHIP), items: { [FUEL]: 2 } };
  const call = mountRoutes(runtime);

  assert.deepEqual((await call("/status")).data.capabilities.smartAssemblies, capability);
  assert.equal((await call("/assemblies/list", context, "wrong-token")).status, 401);
  assert.equal((await call("/assemblies/list", { bridgeSessionID: context.bridgeSessionID })).status, 400);
  assert.equal((await call("/assemblies/list", { ...context, session: { userid: 4 } })).status, 404);
  assert.equal((await call("/assemblies/list", { ...context, characterID: 7 })).status, 400);
  assert.deepEqual((await call("/assemblies/list", context)).data.assemblies, []);
  assert.equal((await call("/assemblies/details", { ...detail, assemblyID: "9007199254740992" })).status, 400);
  assert.equal((await call("/assemblies/details", { ...detail, assemblyID: ASSEMBLY })).status, 400);
  assert.equal((await call("/assemblies/details", { ...detail, assemblyID: "10" })).data.error, "ASSEMBLY_UNAVAILABLE");
  assert.equal((await call("/assemblies/details", detail)).data.assembly.itemID, String(ASSEMBLY));
  assert.equal((await call("/assemblies/fitting", detail, "wrong-token")).status, 401);
  assert.equal((await call("/assemblies/fitting", { ...detail, characterID: PILOT })).status, 400);
  assert.equal((await call("/assemblies/fitting", { ...detail, assemblyID: "10" })).data.error, "ASSEMBLY_UNAVAILABLE");
  const fitting = await call("/assemblies/fitting", detail);
  assert.equal(fitting.status, 200);
  assert.equal(fitting.data.assemblyID, detail.assemblyID);
  assert.equal(fitting.data.revision, 0);
  const install = { ...detail, action: "fit", moduleItemID: FUEL, sourceShipID: String(SHIP),
    revision: 0, relocationRevision: 0, placementID: "grid-0-0_0_0-0_0_0" };
  const fitPath = "/assemblies/fitting-action";
  assert.equal((await call(fitPath, install, "wrong-token")).status, 401);
  assert.equal((await call(fitPath, { ...install, moduleItemID: Number(FUEL) })).status, 400);
  assert.equal((await call(fitPath, { ...install, revision: "0" })).status, 400);
  assert.equal((await call(fitPath, { ...install, placementID: "" })).status, 400);
  assert.equal((await call(fitPath, { ...install, action: "unfit" })).status, 400);
  assert.equal((await call(fitPath, { ...detail, action: "module_online", moduleItemID: FUEL, sourceShipID: String(SHIP),
    revision: 0, relocationRevision: 0 })).status, 409);
  assert.equal((await call(fitPath, install)).data.acknowledged, true);
  const snapshot = (await call("/space/snapshot", context)).data.space;
  const [ownedRow, foreignRow] = snapshot.entities;
  assert.deepEqual(snapshot.networkLinks, networkLinks);
  assert.deepEqual(snapshot.assemblyMarkerStatuses, assemblyMarkerStatuses);
  assert.equal(ownedRow.ownedSmartAssembly, true);
  assert.equal(ownedRow.smartAssemblyID, String(ASSEMBLY));
  assert.equal(foreignRow.ownedSmartAssembly, undefined);
  assert.equal(foreignRow.smartAssemblyID, undefined);
  assert.equal((await call("/assemblies/action", { ...detail, action: "set_online" })).data.error, "ASSEMBLY_ACTION_UNAVAILABLE");
  assert.equal((await call("/assemblies/action", { ...action, items: { [FUEL]: "2" } })).status, 400);
  assert.equal((await call("/assemblies/action", { ...action, sourceShipID: undefined })).status, 400);
  assert.equal((await call("/assemblies/action", { ...action, items: { "9007199254740992": 2 } })).status, 400);
  assert.equal((await call("/assemblies/action", action)).data.acknowledged, true);
  const uncertain = await call("/assemblies/action", action);
  assert.equal(uncertain.status, 502);
  assert.equal(uncertain.data.error, "REQUEST_UNCERTAIN");

  const otherBuild = mountRoutes(runtime, { id: "frontier-3712181", clientBuild: 3712181 });
  assert.equal((await otherBuild("/status")).data.capabilities.smartAssemblies, undefined);
  const otherSnapshot = (await otherBuild("/space/snapshot", context)).data.space;
  assert.equal(otherSnapshot.networkLinks, undefined);
  assert.equal(otherSnapshot.assemblyMarkerStatuses, undefined);
  assert.equal((await otherBuild("/assemblies/list", context)).status, 503);
  assert.equal((await otherBuild("/assemblies/fitting", detail)).status, 503);
  assert.equal((await otherBuild(fitPath, install)).status, 503);
  delete process.env.EVEJS_WEB_GATEWAY_TOKEN;
  assert.equal((await call("/status")).data.capabilities.smartAssemblies, undefined);
  assert.equal((await call("/assemblies/list", context)).status, 503);
  process.env.EVEJS_WEB_GATEWAY_TOKEN = TOKEN;

  const pending = call("/assemblies/action", action);
  await entered;
  held._characterControlDisconnected = true;
  releaseAction();
  assert.equal((await pending).data.error, "SESSION_NOT_FOUND");
  assert.equal((await call("/assemblies/list", context)).status, 404);
});
