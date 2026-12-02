import assert from "node:assert/strict";
import { TransactionDataBuilder } from "@mysten/sui/transactions";
import test from "node:test";
import type { AssemblySnapshot } from "../src/services/frontier/suiAssemblySnapshot";
import type { SuiStorageNetworkBindingIntent } from "../src/services/frontier/suiStorageNetworkBinding";
import type { NetworkBindingAssemblyKind } from "../src/services/frontier/storageNetworkBindingState";
import { createStorageNetworkBindingRuntime, listStorageBindingCandidates, type StorageNetworkBindingActor } from "../src/services/frontier/storageNetworkBindingRuntime";

const operationID = "176c5743-e7b1-4427-8338-53fc96d063dd";
const solarSystemID = 31000100;
const request = { operationID, assemblyID: 51, sourceNodeID: 50, destinationNodeID: 60 };
const signed = { transactionUUID: operationID, bytes: "AQ==", signature: "Ag==" };
const bindingDigest = TransactionDataBuilder.getDigestFromBytes(Buffer.from(signed.bytes, "base64"));

function address(number: number) {
  return `0x${number.toString(16).padStart(64, "0")}`;
}

function actor(characterID: number): StorageNetworkBindingActor {
  return { characterID, walletAddress: address(characterID), session: { solarsystemid2: solarSystemID }, reauthenticate() {} };
}

function snapshot(itemID: number, ownerId: number, kind: AssemblySnapshot["kind"]): AssemblySnapshot {
  return {
    itemId: String(itemID), ownerId, kind, typeId: { network_node: 88092, storage_unit: 88066, turret: 92279, gate: 88086, assembly: 87119 }[kind],
    name: `Assembly ${itemID}`, status: 1, solarSystemId: solarSystemID, position: { x: itemID, y: 0, z: 0 },
    networkNodeId: kind === "network_node" ? null : "50", networkBindingRevision: 0,
    destinationGateId: null, gateDistanceMeters: null, gateMaxDistanceMeters: null,
    fuel: { typeId: 0, quantity: 0, unitVolume: "0" }, fuelCapacity: "1000", burnRateMs: "1000",
    maxEnergy: "1000", storageCapacity: "1000", inventory: [],
  };
}

function fixture(kind: NetworkBindingAssemblyKind = "storage_unit", operationKind?: "attach_additional") {
  const requester = actor(101);
  const sourceOwner = actor(102);
  const destinationOwner = actor(103);
  const stranger = actor(104);
  const intent: SuiStorageNetworkBindingIntent = {
    operationId: operationID, expectedRevision: 0, storage: snapshot(51, requester.characterID, kind === "industry" ? "assembly" : kind),
    source: snapshot(50, sourceOwner.characterID, "network_node"),
    destination: snapshot(60, destinationOwner.characterID, "network_node"),
    ...(operationKind ? { operationKind, additionalNodeIds: [] } : {}),
  };
  const source = { nodeID: 50, grantID: address(500), transactionDigest: "source-digest" };
  const destination = { nodeID: 60, grantID: address(600), transactionDigest: "destination-digest" };
  const grants = new Map([source, destination].map(proof => [proof.nodeID, { ...proof, finalized: true, exactCap: true, revoked: false }]));
  const state = { calls: [] as string[], readbackAvailable: false, now: 1000, afterReadGrants: () => {}, inventory: "unchanged" };
  let journal: { metadata: Record<string, unknown>; digest: string; status: "pending" | "success"; bytes: string } | null = null;
  const tx = {};
  const context = {
    storageBindingDeploymentKey: "guarded-world",
    synced: { network: "localnet" },
    state: {},
    async assertCurrent() {},
    save() { state.calls.push("save"); },
    async getCharacter(characterID: number) { return { address: address(characterID) }; },
    chain: { deriveId: (itemID: string) => address(Number(itemID)) },
    storageBinding: {
      async readTopology() { return { revision: 0, nodeId: address(50), members: { 50: true, 60: false },
        ...(operationKind ? { additionalNodeIds: [], additionalMembers: { 50: false, 60: false },
          additionalSourceMembers: { 50: false, 60: false } } : {}),
      }; },
      async verifyGrant(operation: SuiStorageNetworkBindingIntent, proof: { nodeItemId: string; digest: string; grantId: string }) {
        assert.equal(operation, intent);
        state.calls.push(`verify:${proof.nodeItemId}`);
        const grant = grants.get(Number(proof.nodeItemId));
        if (!grant?.finalized || !grant.exactCap || grant.revoked ||
            proof.digest !== grant.transactionDigest || proof.grantId !== grant.grantID) throw new Error("grant verification failed");
        return { ...proof, expiresAtMs: state.now + 100_000 };
      },
      async readLiveGrants(operation: SuiStorageNetworkBindingIntent, proofs: Parameters<typeof this.verifyGrant>[1][]) {
        const checked = await Promise.allSettled(proofs.map(proof => this.verifyGrant(operation, proof)));
        state.afterReadGrants();
        return checked.flatMap(result => result.status === "fulfilled" ? [result.value] : []);
      },
      async buildBindingTransaction(operation: SuiStorageNetworkBindingIntent, approvals: Array<{ nodeItemId: string }>) {
        assert.equal(operation, intent);
        assert.deepEqual(approvals.map(item => item.nodeItemId), ["50", "60"]);
        state.calls.push("build");
        return { sender: requester.walletAddress, tx, expiresAtMs: state.now + 60_000 };
      },
      async confirmBinding(operation: SuiStorageNetworkBindingIntent, digest: string) {
        assert.equal(operation, intent);
        assert.equal(digest, bindingDigest);
        state.calls.push("readback");
        if (!state.readbackAvailable) throw new Error("chain topology not confirmed");
        return { revision: 1 };
      },
    },
    async simulateSponsored(bytes: string) {
      assert.equal(bytes, signed.bytes);
      state.calls.push("simulate");
    },
    executor: {
      hasPending() { return journal?.status === "pending"; },
      getSponsored(id: string) { return id === operationID ? journal : undefined; },
      getPendingSponsored() { return journal?.status === "pending" ? journal.metadata : undefined; },
      async prepareSponsored(transaction: unknown, walletAddress: string) {
        assert.equal(transaction, tx);
        assert.equal(walletAddress, requester.walletAddress);
        state.calls.push("prepare-sponsored");
        return { bytes: signed.bytes, digest: bindingDigest, sponsorAddress: address(400) };
      },
      async executeSponsored(metadata: Record<string, unknown>, bytes: string, signature: string, assertCurrent: () => void) {
        state.calls.push("execute");
        assert.equal(bytes, signed.bytes);
        assert.equal(signature, signed.signature);
        assertCurrent();
        journal = { metadata, digest: bindingDigest, status: "pending", bytes };
        await runtime.reconcileSponsored(context, metadata, journal.digest);
        journal.status = "success";
      },
      async recover() {
        if (journal?.status !== "pending") return;
        state.calls.push("recover");
        await runtime.reconcileSponsored(context, journal.metadata, journal.digest);
        journal.status = "success";
      },
    },
  };
  const options = {
    runExclusive: <T>(action: () => Promise<T>) => action(),
    getContext: () => context,
    hasOtherPrepared: () => false,
    captureIntent: () => intent,
    listCandidates: (viewer: StorageNetworkBindingActor) => {
      const eligible = viewer.characterID === requester.characterID ? [{
        assemblyID: request.assemblyID, name: intent.storage.name,
        sourceNode: { nodeID: 50, name: "Assembly 50", ownerID: sourceOwner.characterID, distanceMeters: 1 },
        destinations: [{ nodeID: 60, name: "Assembly 60", ownerID: destinationOwner.characterID, distanceMeters: 9 }],
      }] : [];
      return { storageUnits: kind === "storage_unit" ? eligible : [], turrets: kind === "turret" ? eligible : [],
        gates: kind === "gate" ? eligible : [], industryFacilities: kind === "industry" ? eligible : [] };
    },
    assertIntentCurrent() {},
    inventoryFingerprint: () => state.inventory,
    project(_context: unknown, operation: SuiStorageNetworkBindingIntent, revision: number) {
      assert.equal(operation, intent);
      assert.equal(revision, 1);
      state.calls.push("project");
    },
    now: () => state.now,
    async verifySignature(bytes: string, signature: string, walletAddress: string) {
      return bytes === signed.bytes && signature === signed.signature && walletAddress === requester.walletAddress;
    },
  };
  let runtime = createStorageNetworkBindingRuntime(options);
  return {
    get runtime() { return runtime; },
    restart() { runtime = createStorageNetworkBindingRuntime(options); },
    requester, sourceOwner, destinationOwner, stranger, source, destination, grants, state,
  };
}

test("the binding worker cannot build, reserve gas, or fence an operation without all finalized live approvals", async () => {
  const { runtime, requester, sourceOwner, destinationOwner, source, destination, grants, state } = fixture();
  await runtime.request(requester, request);
  grants.get(50)!.finalized = false;
  await assert.rejects(runtime.approve(sourceOwner, operationID, source), { code: "BINDING_APPROVAL_INVALID" });
  await assert.rejects(runtime.prepare(requester, operationID), { code: "BINDING_APPROVAL_REQUIRED" });
  grants.get(50)!.finalized = true;
  await runtime.approve(sourceOwner, operationID, source);
  await assert.rejects(runtime.prepare(requester, operationID), { code: "BINDING_APPROVAL_REQUIRED", params: { nodeID: 60 } });
  await runtime.approve(destinationOwner, operationID, destination);
  grants.get(50)!.revoked = true;
  await assert.rejects(runtime.prepare(requester, operationID), { code: "BINDING_APPROVAL_INVALID", params: { nodeID: 50 } });
  assert.equal(runtime.isFenced(51), false);
  assert.equal(runtime.hasPrepared(), false);
  assert.equal(state.calls.some(call => ["build", "prepare-sponsored", "simulate", "execute", "project"].includes(call)), false);
});

test("additional attachment recovers after restart with the same scoped approvals and journal", async () => {
  const scenario = fixture("storage_unit", "attach_additional");
  const { requester, sourceOwner, destinationOwner, source, destination, state } = scenario;
  const add = { ...request, operationKind: "attach_additional" as const };
  assert.equal((await scenario.runtime.request(requester, add)).operationKind, add.operationKind);
  await assert.rejects(scenario.runtime.request(requester, request), { code: "BINDING_REQUEST_CONFLICT" });
  await scenario.runtime.approve(destinationOwner, operationID, destination);
  await assert.rejects(scenario.runtime.prepare(requester, operationID), { code: "BINDING_APPROVAL_REQUIRED", params: { nodeID: 50 } });
  await scenario.runtime.approve(sourceOwner, operationID, source);
  await scenario.runtime.prepare(requester, operationID);
  await assert.rejects(scenario.runtime.submit(requester, operationID, signed), { code: "TRANSACTION_PENDING" });
  assert.equal(state.calls.includes("project"), false);
  scenario.restart();
  assert.equal(scenario.runtime.isFenced(60), true);
  state.readbackAvailable = true;
  const confirmed = await scenario.runtime.submit(requester, operationID, signed);
  assert.equal(confirmed.status, "confirmed");
  assert.equal(confirmed.operationKind, "attach_additional");
  assert.equal(confirmed.sourceNodeID, 50);
  assert.equal(confirmed.destinationNodeID, 60);
  assert.equal(state.calls.filter(call => call === "execute").length, 1);
  assert.equal(state.calls.filter(call => call === "project").length, 1);
});

test("the binding worker scopes approvals to node owners and rechecks both exact grants before building a direct rebind", async () => {
  const { runtime, requester, sourceOwner, destinationOwner, stranger, source, destination, grants, state } = fixture();
  await runtime.request(requester, request);
  await assert.rejects(runtime.status(stranger, operationID), { code: "BINDING_REQUEST_NOT_FOUND" });
  await assert.rejects(runtime.approve(destinationOwner, operationID, source), { code: "ACCESS_DENIED" });
  await assert.rejects(runtime.approve(sourceOwner, operationID, { ...source, grantID: destination.grantID }), { code: "BINDING_APPROVAL_INVALID" });
  grants.get(50)!.exactCap = false;
  await assert.rejects(runtime.approve(sourceOwner, operationID, source), { code: "BINDING_APPROVAL_INVALID" });
  grants.get(50)!.exactCap = true;
  await runtime.approve(sourceOwner, operationID, source);
  await runtime.approve(destinationOwner, operationID, destination);
  await assert.rejects(runtime.prepare(sourceOwner, operationID), { code: "ACCESS_DENIED" });
  assert.equal(runtime.isFenced(51), false);
  state.calls.length = 0;
  const prepared = await runtime.prepare(requester, operationID);
  assert.equal(prepared.transactionBytes, signed.bytes);
  assert.deepEqual(state.calls, ["verify:50", "verify:60", "build", "prepare-sponsored", "simulate"]);
  assert.deepEqual([50, 51, 60, 65].map(itemID => runtime.isFenced(itemID)), [true, true, true, false]);
});

for (const [kind, title, key] of [
  ["turret", "Smart Turret", "turrets"], ["gate", "Smart Gate power", "gates"], ["industry", "Smart Industry power", "industryFacilities"],
] as const) {
  test(`${title} rebind requires finalized exact grants from both owners before preparation`, async () => {
    const { runtime, requester, sourceOwner, destinationOwner, source, destination, grants, state } = fixture(kind);
    const candidates = await runtime.candidates(requester);
    assert.deepEqual(candidates.storageUnits, []);
    assert.deepEqual(candidates[key].map(candidate => candidate.assemblyID), [51]);
    assert.equal((await runtime.request(requester, request)).assemblyKind, kind);
    await assert.rejects(runtime.prepare(requester, operationID), { code: "BINDING_APPROVAL_REQUIRED", params: { nodeID: 50 } });
    await runtime.approve(sourceOwner, operationID, source);
    const destinationGrant = grants.get(60)!;
    destinationGrant.finalized = false;
    await assert.rejects(runtime.approve(destinationOwner, operationID, destination), { code: "BINDING_APPROVAL_INVALID" });
    destinationGrant.finalized = true;
    destinationGrant.exactCap = false;
    await assert.rejects(runtime.approve(destinationOwner, operationID, destination), { code: "BINDING_APPROVAL_INVALID" });
    const pending = await runtime.status(requester, operationID);
    assert.equal(pending.bindingReady, false);
    assert.deepEqual(pending.approvals.map(grant => grant.verified), [true, undefined]);
    await assert.rejects(runtime.prepare(requester, operationID), { code: "BINDING_APPROVAL_REQUIRED", params: { nodeID: 60 } });
    assert.equal(state.calls.some(call => call === "build" || call === "prepare-sponsored"), false);

    destinationGrant.exactCap = true;
    await runtime.approve(destinationOwner, operationID, destination);
    assert.equal((await runtime.status(requester, operationID)).bindingReady, true);
    state.calls.length = 0;
    assert.equal((await runtime.prepare(requester, operationID)).transactionBytes, signed.bytes);
    assert.deepEqual(state.calls, ["verify:50", "verify:60", "build", "prepare-sponsored", "simulate"]);
  });
}

test("Smart Industry inventory or production changes invalidate prepared binding bytes", async () => {
  const { runtime, requester, sourceOwner, destinationOwner, source, destination, state } = fixture("industry");
  await runtime.request(requester, request);
  await runtime.approve(sourceOwner, operationID, source);
  await runtime.approve(destinationOwner, operationID, destination);
  await runtime.prepare(requester, operationID);
  state.inventory = "changed after signing";
  await assert.rejects(runtime.submit(requester, operationID, signed), { code: "ASSEMBLY_STATE_CHANGED" });
  assert.equal(state.calls.includes("execute"), false);
  assert.equal(state.calls.includes("project"), false);
});

test("submitting a prepared binding rechecks node consent after a revocation", async () => {
  const { runtime, requester, sourceOwner, destinationOwner, source, destination, grants, state } = fixture();
  await runtime.request(requester, request);
  await runtime.approve(sourceOwner, operationID, source);
  await runtime.approve(destinationOwner, operationID, destination);
  await runtime.prepare(requester, operationID);
  grants.get(60)!.revoked = true;
  await assert.rejects(runtime.submit(requester, operationID, signed), { code: "BINDING_APPROVAL_INVALID", params: { nodeID: 60 } });
  assert.equal(state.calls.includes("execute"), false);
  assert.equal(state.calls.includes("project"), false);
});

test("Storage Unit monitor readiness uses live finalized grants for every affected owner", async () => {
  const { runtime, requester, sourceOwner, destinationOwner, source, destination, grants, state } = fixture();
  await runtime.request(requester, request);
  state.calls.length = 0;
  assert.equal((await runtime.status(requester, operationID)).bindingReady, false);
  assert.deepEqual(state.calls, []);
  await runtime.approve(sourceOwner, operationID, source);
  const incomplete = await runtime.status(requester, operationID);
  assert.equal(incomplete.bindingReady, false);
  assert.deepEqual(incomplete.approvals.map(grant => grant.verified), [true, undefined]);
  await runtime.approve(destinationOwner, operationID, destination);
  state.calls.length = 0;
  const [listed] = await runtime.list(requester);
  assert.equal(listed.bindingReady, false);
  assert.deepEqual(listed.approvals.map(grant => grant.verified), [undefined, undefined]);
  assert.deepEqual(state.calls, []);
  const ready = await runtime.status(requester, operationID);
  assert.equal(ready.bindingReady, true);
  assert.deepEqual(ready.approvals.map(grant => grant.verified), [true, true]);
  assert.deepEqual(state.calls, ["verify:50", "verify:60"]);
  const nodeOwner = await runtime.status(destinationOwner, operationID);
  assert.equal(nodeOwner.bindingReady, false);
  assert.deepEqual(nodeOwner.approvals.map(grant => grant.verified), [undefined, true]);

  grants.get(60)!.exactCap = false;
  const wrongCap = await runtime.status(requester, operationID);
  assert.equal(wrongCap.bindingReady, false);
  assert.deepEqual(wrongCap.approvals.map(grant => grant.verified), [true, false]);
  grants.get(60)!.exactCap = true;
  grants.get(50)!.revoked = true;
  assert.deepEqual((await runtime.status(requester, operationID)).approvals.map(grant => grant.verified), [false, true]);
  state.calls.length = 0;
  state.now += 100_001;
  const expired = await runtime.status(requester, operationID);
  assert.equal(expired.bindingReady, false);
  assert.deepEqual(expired.approvals.map(grant => grant.verified), [false, false]);
  assert.deepEqual(state.calls, []);
});

test("Storage Unit monitor status reauthenticates after reading approvals", async () => {
  const { runtime, requester, sourceOwner, source, state } = fixture();
  await runtime.request(requester, request);
  await runtime.approve(sourceOwner, operationID, source);
  state.afterReadGrants = () => {
    requester.reauthenticate = () => { throw Object.assign(new Error("Expired energy session"), { code: "AUTH_EXPIRED" }); };
  };
  await assert.rejects(runtime.status(requester, operationID), { code: "AUTH_EXPIRED" });
});

test("Storage Unit monitor candidates use active identity and nearby viable owner nodes", async () => {
  const { runtime, requester, stranger } = fixture();
  assert.equal((await runtime.candidates(requester)).characterID, 101);
  assert.equal((await runtime.candidates(requester)).storageUnits.length, 1);
  assert.deepEqual(await runtime.candidates(stranger), { characterID: 104, storageUnits: [], turrets: [], gates: [], industryFacilities: [] });

  const storage = { ...snapshot(51, 101, "storage_unit"), energyRequired: 20 };
  const source = snapshot(50, 102, "network_node");
  const validDestination = { ...snapshot(60, 103, "network_node"), position: { x: 80051, y: 0, z: 0 } };
  const detached = { ...snapshot(52, 101, "storage_unit"), networkNodeId: null, networkBindingRevision: 1 };
  const assemblies = [storage, source, validDestination, detached,
    { ...snapshot(53, 101, "storage_unit"), networkNodeId: null },
    { ...snapshot(54, 101, "storage_unit"), status: 2 as const },
    snapshot(55, 999, "storage_unit"),
    { ...snapshot(56, 102, "network_node"), maxEnergy: "19" },
    { ...snapshot(57, 102, "network_node"), position: { x: 80053, y: 0, z: 0 } },
    { ...snapshot(58, 103, "network_node"), solarSystemId: solarSystemID + 1 },
    snapshot(59, 103, "network_node"),
  ];
  const listed = listStorageBindingCandidates(assemblies, 101, solarSystemID, row => row.itemId !== "59");
  assert.deepEqual(listed.map(candidate => candidate.assemblyID), [51, 52]);
  assert.equal(listed[0].sourceNode?.nodeID, 50);
  assert.deepEqual(listed[0].destinations.map(node => node.nodeID), [60]);
  assert.equal(listed[0].destinations[0].distanceMeters, 80_000);
  assert.equal(listed[0].destinations[0].ownerID, 103);
  assert.equal(listed[1].sourceNode, null);
});

test("supplemental candidates for each supported family preserve the source and include nodes without stock capacity", () => {
  const source = snapshot(50, 102, "network_node");
  const existing = snapshot(60, 103, "network_node");
  const newNode = { ...snapshot(61, 104, "network_node"), maxEnergy: "0" };
  for (const [family, kind] of [["turret", "turret"], ["gate", "gate"], ["industry", "assembly"]] as const) {
    const host = { ...snapshot(51, 101, kind), energyRequired: 20 };
    const rows = [host, source, existing, newNode];
    const [candidate] = listStorageBindingCandidates(rows, 101, solarSystemID, () => true, family, () => [60]);
    assert.equal(candidate.sourceNode.nodeID, 50);
    assert.deepEqual(candidate.destinations, []);
    assert.deepEqual(candidate.additionalNodeIDs, [60]);
    assert.deepEqual(candidate.additionalNodes.map(node => node.nodeID), [60]);
    assert.deepEqual(candidate.additionalDestinations.map(node => node.nodeID), [61]);
    const [stockCandidate] = listStorageBindingCandidates(rows, 101, solarSystemID, () => true, family);
    assert.equal(stockCandidate.additionalDestinations, undefined);
    assert.deepEqual(stockCandidate.destinations.map(node => node.nodeID), [60]);
  }
});

test("uncertain binding submission stays fenced across worker restart until confirmed readback projects the new binding", async () => {
  const work = fixture();
  const { requester, sourceOwner, destinationOwner, source, destination, state } = work;
  await work.runtime.request(requester, request);
  await work.runtime.approve(sourceOwner, operationID, source);
  await work.runtime.approve(destinationOwner, operationID, destination);
  await work.runtime.prepare(requester, operationID);
  await assert.rejects(work.runtime.submit(requester, operationID, signed), { code: "TRANSACTION_PENDING" });
  assert.equal(state.calls.includes("project"), false);
  assert.equal((await work.runtime.status(requester, operationID)).status, "pending");
  work.restart();
  assert.equal(work.runtime.hasPrepared(), false);
  assert.equal(work.runtime.isFenced(51), true);
  await assert.rejects(work.runtime.submit(requester, operationID, { ...signed, bytes: "Aw==" }), { code: "TRANSACTION_MISMATCH" });
  state.readbackAvailable = true;
  state.calls.length = 0;
  const result = await work.runtime.submit(requester, operationID, signed);
  assert.equal(result.status, "confirmed");
  assert.deepEqual(state.calls, ["recover", "readback", "project", "save"]);
  assert.equal(result.revision, 1);
  assert.equal(work.runtime.isFenced(51), false);
  assert.equal((await work.runtime.submit(requester, operationID, signed)).status, "confirmed");
  await assert.rejects(work.runtime.submit(requester, operationID, { ...signed, bytes: "Aw==" }), { code: "TRANSACTION_MISMATCH" });
  assert.equal(state.calls.filter(call => call === "project").length, 1);
});
