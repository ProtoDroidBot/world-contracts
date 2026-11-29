import assert from "node:assert/strict";
import test from "node:test";
import { createStorageNetworkBindingRuntime, registerStorageNetworkBindingRuntime } from "../src/services/frontier/storageNetworkBindingRuntime";
import type { AssemblySnapshot } from "../src/services/frontier/suiAssemblySnapshot";

const SmartAssemblyService = require("../src/services/frontier/smartAssemblyService");
const config = require("../src/config");
const sessions = require("../src/services/chat/sessionRegistry");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");

const characterID = 140000001;
const solarSystemID = 31000100;
const assemblyID = 510000001;
const sourceNodeID = 510000002;
const alternativeNodeID = 510000003;

function snapshot(itemID: number, kind: AssemblySnapshot["kind"]): AssemblySnapshot {
  return {
    itemId: String(itemID), ownerId: characterID, kind, typeId: kind === "network_node" ? 88092 : 88066,
    name: `Assembly ${itemID}`, status: 1, solarSystemId: solarSystemID, position: { x: 0, y: 0, z: 0 },
    networkNodeId: kind === "storage_unit" ? String(sourceNodeID) : null, networkBindingRevision: 2,
    destinationGateId: null, gateDistanceMeters: null, gateMaxDistanceMeters: null,
    fuel: { typeId: 0, quantity: 0, unitVolume: "0" }, fuelCapacity: "1000", burnRateMs: "1000",
    maxEnergy: "1000", storageCapacity: "1000", inventory: [],
  };
}

async function withCandidateFixture(action: (fixture: any) => Promise<void>) {
  const previousBuild = config.clientBuild;
  config.clientBuild = 3712181;
  const session = { characterID, solarsystemid2: solarSystemID, socket: { destroyed: false } };
  sessions.register(session);
  const storage = snapshot(assemblyID, "storage_unit");
  const source = snapshot(sourceNodeID, "network_node");
  const alternative = snapshot(alternativeNodeID, "network_node");
  const calls: string[] = [];
  const state = {
    matches: true, available: true, beforeReadback: async () => {}, nodeIDs: [sourceNodeID],
    chainRevision: 2, chainNodeID: undefined as string | null | undefined, destinationMembers: new Set<string>(),
  };
  const context = {
    storageBindingDeploymentKey: "guarded-world",
    synced: { network: "localnet" },
    state: { assemblies: { [assemblyID]: storage } },
    async assertCurrent() { calls.push("world"); },
    getCharacter() { assert.fail("a native eligibility read may not resolve a signing wallet"); },
    save() { assert.fail("a native eligibility read may not save binding state"); },
    chain: { deriveId: (id: string) => id },
    storageBinding: {
      async readTopology(item: AssemblySnapshot, nodes: AssemblySnapshot[]) {
        calls.push("topology");
        assert.equal(item, storage);
        assert.equal(nodes.length, 1);
        const node = nodes[0];
        assert.ok(node === source || node === alternative);
        await state.beforeReadback();
        const member = storage.networkNodeId ? state.matches : state.destinationMembers.has(node.itemId);
        return { revision: state.chainRevision,
          nodeId: state.chainNodeID === undefined ? storage.networkNodeId : state.chainNodeID,
          members: { [node.itemId]: member } };
      },
    },
    executor: {},
  };
  const runtime = createStorageNetworkBindingRuntime({
    runExclusive: async operation => { calls.push("queue"); return operation(); },
    getContext: () => context,
    hasOtherPrepared: () => false,
    listCandidates() { assert.fail("native menu eligibility may not enumerate all candidates"); },
    listNearbyNativeLinkNodes(item) { assert.equal(item, storage); calls.push("nearby"); return state.nodeIDs; },
    captureIntent(request, actor, targeted) {
      calls.push("capture");
      assert.ok(targeted);
      assert.equal(actor.characterID, characterID);
      if (!state.available) throw new Error("the assembly no longer qualifies");
      if (storage.networkNodeId) {
        assert.deepEqual(request, { operationID: "", assemblyID, sourceNodeID, destinationNodeID: null });
        return { operationId: "", expectedRevision: 2, storage, source, destination: null };
      }
      const destinationNodeID = request.destinationNodeID;
      assert.ok(state.nodeIDs.includes(destinationNodeID));
      assert.deepEqual(request, { operationID: "", assemblyID, sourceNodeID: null, destinationNodeID });
      return { operationId: "", expectedRevision: 2, storage, source: null,
        destination: destinationNodeID === sourceNodeID ? source : alternative };
    },
    assertIntentCurrent(_intent, targeted) {
      assert.ok(targeted);
      if (!state.available) throw new Error("the assembly changed during chain readback");
      calls.push("recheck");
    },
    inventoryFingerprint() { assert.fail("an eligibility read may not build an inventory fingerprint"); },
    project() { assert.fail("a native eligibility read may not project a binding"); },
  });
  const unregister = registerStorageNetworkBindingRuntime(runtime);
  const service = new SmartAssemblyService();
  const rpc = async (item: unknown = assemblyID, actor = session, action: "Link" | "Delink" = "Delink") => unwrapMarshalValue(
    await service.callMethod(`GetAssemblyPower${action}Candidate`, [item], actor),
  );
  const link = () => rpc(assemblyID, session, "Link");
  try { await action({ session, storage, context, calls, state, rpc, link }); }
  finally { unregister(); sessions.unregister(session); config.clientBuild = previousBuild; }
}

test("native Delink Power only advertises the exact assembly after targeted worker validation and reciprocal chain readback", async () => {
  await withCandidateFixture(async ({ rpc, calls, state }) => {
    assert.deepEqual(await rpc(), { success: true, data: { assemblyID } });
    assert.deepEqual(calls, ["queue", "world", "capture", "topology", "recheck"]);
    state.matches = false;
    assert.deepEqual(await rpc(), { success: false });
    state.matches = true;
    state.available = false;
    assert.deepEqual(await rpc(), { success: false });
  });
});

test("native Delink Power fails closed for non-owners, detached or online assemblies, wrong systems and unguarded Worlds", async () => {
  await withCandidateFixture(async ({ rpc, calls, session, storage, context }) => {
    for (const input of [0, -1, Number.MAX_SAFE_INTEGER + 1, [assemblyID], "0x1234"]) {
      assert.deepEqual(await rpc(input), { success: false });
    }
    assert.deepEqual(await rpc(assemblyID, { ...session }), { success: false });
    assert.deepEqual(calls, []);
    session.characterID++;
    assert.deepEqual(await rpc(), { success: false });
    session.characterID--;
    storage.networkNodeId = null;
    assert.deepEqual(await rpc(), { success: false });
    storage.networkNodeId = String(sourceNodeID);
    storage.status = 2;
    assert.deepEqual(await rpc(), { success: false });
    storage.status = 1;
    session.solarsystemid2++;
    assert.deepEqual(await rpc(), { success: false });
    session.solarsystemid2--;
    context.storageBindingDeploymentKey = null;
    assert.deepEqual(await rpc(), { success: false });
    assert.equal(calls.includes("topology"), false);
  });
});

test("native Delink Power hides the action when the actor leaves or eligibility changes during chain readback", async () => {
  await withCandidateFixture(async ({ rpc, session, state }) => {
    state.beforeReadback = async () => { session.socket.destroyed = true; };
    assert.deepEqual(await rpc(), { success: false });
    session.socket.destroyed = false;
    state.beforeReadback = async () => { state.available = false; };
    assert.deepEqual(await rpc(), { success: false });
  });
});

test("native Link Power requires a previously confirmed detached binding and an eligible nearby destination", async () => {
  await withCandidateFixture(async ({ link, storage, calls, state, session, context }) => {
    assert.deepEqual(await link(), { success: false });
    storage.networkNodeId = null;
    storage.networkBindingRevision = 0;
    assert.deepEqual(await link(), { success: false });
    assert.equal(calls.includes("nearby"), false);
    storage.networkBindingRevision = 2;
    state.nodeIDs = [];
    assert.deepEqual(await link(), { success: false });
    assert.equal(calls.includes("topology"), false);
    state.nodeIDs = [sourceNodeID];
    calls.length = 0;
    assert.deepEqual(await link(), { success: true, data: { assemblyID } });
    assert.deepEqual(calls, ["queue", "world", "nearby", "capture", "topology", "recheck"]);
    storage.status = 2;
    assert.deepEqual(await link(), { success: false });
    storage.status = 1;
    session.solarsystemid2++;
    assert.deepEqual(await link(), { success: false });
    session.solarsystemid2--;
    context.storageBindingDeploymentKey = null;
    assert.deepEqual(await link(), { success: false });
  });
});

test("native Link Power verifies the detached pointer, revision and reciprocal absence at a viable destination", async () => {
  await withCandidateFixture(async ({ link, storage, state, calls, session }) => {
    storage.networkNodeId = null;
    state.chainNodeID = String(sourceNodeID);
    assert.deepEqual(await link(), { success: false });
    state.chainNodeID = null;
    state.chainRevision = 1;
    assert.deepEqual(await link(), { success: false });
    state.chainRevision = 2;
    state.destinationMembers.add(String(sourceNodeID));
    assert.deepEqual(await link(), { success: false });
    state.nodeIDs.push(alternativeNodeID);
    calls.length = 0;
    assert.deepEqual(await link(), { success: true, data: { assemblyID } });
    assert.deepEqual(calls, ["queue", "world", "nearby", "capture", "topology", "capture", "topology", "recheck"]);
    state.beforeReadback = async () => { session.socket.destroyed = true; };
    assert.deepEqual(await link(), { success: false });
  });
});
