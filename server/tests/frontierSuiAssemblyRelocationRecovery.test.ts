import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { bcs } from "@mysten/sui/bcs";
import { ObjectError } from "@mysten/sui/client";
import { TransactionDataBuilder } from "@mysten/sui/transactions";
import { normalizeSuiAddress } from "@mysten/sui/utils";
import {
  CONSTRUCTION_MATERIAL_TYPE_ID as CARGO,
  installMiniStorageFixture,
  MINI_STORAGE_TYPE_ID as STORAGE,
} from "./helpers/miniStorageFixture";
import { createAssemblyGrpcFixture } from "./suiAssemblyGrpcFixture";

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const { createSuiAssemblyChain, assemblyLocationHash } = require("../src/services/frontier/suiAssemblyChain");
const { createAssemblyTransactionExecutor } = require("../src/services/frontier/suiAssemblyTransactions");
const { reconcileSuiAssemblyRelocations } = require("../src/services/frontier/suiAssemblySync");
const { getAssemblyRelocationState, ASSEMBLY_RELOCATION_KEY } = require("../src/services/frontier/smartAssemblyRelocationState");
const { buildSuiAssemblySnapshot } = require("../src/services/frontier/suiAssemblySnapshot");
const { TABLE, readStaticRows } = require("../src/services/_shared/referenceData");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const SmartAssemblyService = require("../src/services/frontier/smartAssemblyService");
const Database = require("better-sqlite3");
const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");

const address = (value: string | number) => normalizeSuiAddress(`0x${BigInt(value).toString(16)}`);
const WORLD = { packageId: address(70), objectRegistryId: address(71), adminAclId: address(72),
  energyConfigId: address(73), fuelConfigId: address(74), locationRegistryId: address(75),
  relocation: { packageId: address(76), typeOrigin: address(77) } };
const UPGRADED_CALL_PACKAGE = address(78);
const DEPLOYMENT = `local:${WORLD.packageId}:${WORLD.objectRegistryId}:${WORLD.adminAclId}:${WORLD.relocation.typeOrigin}`;
const CAP_ID = address(90);
const MARKER_ID = address(91);
const GAS_ID = address(99);
const ADMIN_ID = address(98);
const SYSTEM = 30_000_004;
const OWNER = 140_972_501;
const NODE = 88_092;
const FIELD_STORAGE = 87_566;
const SHIP = 95_276;
const MODULE = 95_302;
const STORAGE_ID = 299_972_500;
const NODE_ID = 299_972_501;
const BLOCKER_ID = 299_972_502;
const MODULE_ID = 299_972_503;
const CARGO_ID = 299_972_504;
const ORIGIN = { x: 20_000, y: 205_000_000_000, z: 305_000_000_000 };
const DESTINATION = { ...ORIGIN, x: ORIGIN.x + 1_500 };
const MARKER_TYPE = `${WORLD.relocation.typeOrigin}::location::RelocationKey`;
const FITTING_KEY = "evejsFrontierAssemblyFitting";

function chainTransitHash(id: string, revision: number) {
  const bytes = Buffer.alloc(8);
  bytes.writeBigUInt64LE(BigInt(revision));
  return [...createHash("sha256").update("evejs:assembly-transit:v1")
    .update(Buffer.from(id.slice(2), "hex")).update(bytes).digest()];
}

function fixture(t: test.TestContext) {
  installMiniStorageFixture(t, [
    { typeID: NODE, name: "Network Node", groupID: 4849, categoryID: 22 },
    { typeID: FIELD_STORAGE, name: "Field Storage", groupID: 4849, categoryID: 22 },
    { typeID: SHIP, name: "Obstruction ship", groupID: 25, categoryID: 6 },
    { typeID: MODULE, name: "Fitted module", groupID: 1, categoryID: 7 },
  ]);

  const dir = fs.mkdtempSync(path.join(process.env.EVEJS_TEST_STORE_ROOT!, "relocation-journal-"));
  const journalPath = path.join(dir, "transactions.json");
  const mirrorPath = path.join(dir, "mirror.json");
  const ids = [STORAGE_ID, NODE_ID, MODULE_ID, CARGO_ID, BLOCKER_ID];
  const previousScene = space.scenes.get(SYSTEM);
  database.ensureTable("items");
  const children = () => Object.values<any>(inventory.getAllItems()).filter(row => row.locationID === STORAGE_ID)
    .sort((left, right) => left.itemID - right.itemID);
  function seed(itemID: number, typeID: number, position, overrides = {}) {
    const row = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID: SYSTEM,
      flagID: 0, singleton: 1, itemName: `Assembly ${itemID}`, spaceState: { systemID: SYSTEM, position },
      customInfo: JSON.stringify({ evejsFrontierConstruction: { assemblyTypeID: typeID, assemblyStatus: 1,
        ownerID: OWNER, solarSystemID: SYSTEM, constructionCost: { [CARGO]: 30 } },
        ...(itemID === STORAGE_ID ? { [FITTING_KEY]: { version: 1, templateTypeID: STORAGE, revision: 3,
          modules: [{ itemID: MODULE_ID, typeID: MODULE }], hardpoints: [], interiorPlacements: [{
            itemID: MODULE_ID, partID: 0, x: 0, y: 0, z: 0, rotation: { x: 0, y: 0, z: 0 },
          }] } } : {}),
      }), ...overrides });
    assert.equal(database.write("items", `/${itemID}`, row).success, true);
  }
  function flushRows() {
    assert.equal(database.flushAllSync().success, true);
    inventory.resetInventoryStoreForTests();
  }
  seed(STORAGE_ID, STORAGE, ORIGIN);
  seed(NODE_ID, NODE, { ...ORIGIN, x: ORIGIN.x + 6_000 });
  seed(MODULE_ID, MODULE, ORIGIN, { locationID: STORAGE_ID, flagID: 183, spaceState: null,
    customInfo: '{"fixture":"unchanged fitted child"}', moduleState: { online: true } });
  seed(CARGO_ID, CARGO, ORIGIN, { locationID: STORAGE_ID, flagID: 66, spaceState: null,
    customInfo: '', singleton: 0, quantity: 17 });
  flushRows();
  const sqlite = new Database(database._sqliteDbPath, { readonly: true });
  const selectItem = sqlite.prepare("SELECT json FROM items WHERE key = ?");
  const onDisk = (itemID = STORAGE_ID) => JSON.parse(selectItem.get(String(itemID)).json);
  t.after(() => {
    sqlite.close();
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    for (const id of ids) if (database.read("items", `/${id}`).success) database.remove("items", `/${id}`);
    flushRows();
    fs.rmSync(dir, { recursive: true, force: true });
  });
  function reloadScene() {
    inventory.resetInventoryStoreForTests();
    const scene = new space._testing.SolarSystemScene(SYSTEM);
    space.scenes.set(SYSTEM, scene);
    assert.ok(scene.getEntityByID(STORAGE_ID));
    return scene;
  }
  const current = () => inventory.findItemById(STORAGE_ID);
  const read = () => getAssemblyRelocationState(current());
  const input = () => ({ items: inventory.getAllItems(), characters: { [OWNER]: { accountId: 1, characterName: "Relocation pilot" } },
    components: readStaticRows(TABLE.SPACE_COMPONENTS_BY_TYPE), itemTypes: readStaticRows(TABLE.ITEM_TYPES),
    networkNodeBindings: { [STORAGE_ID]: String(NODE_ID) } });
  const snapshot = () => {
    const result = buildSuiAssemblySnapshot(input(), { includeStorageInventory: false, relocationItemId: String(STORAGE_ID) });
    assert.equal(result.assemblies.length, 1, JSON.stringify(result.errors));
    return result.assemblies[0];
  };
  const origin = snapshot();
  const chainID = address(STORAGE_ID);
  let marker: { revision: number; released: boolean } | null = null;
  let locationHash = assemblyLocationHash(origin);
  let deploymentKey = DEPLOYMENT;
  let activeCallPackageID = WORLD.relocation.packageId;
  let gasVersion = 1;
  const gasRef = () => ({ objectId: GAS_ID, version: String(gasVersion),
    digest: TransactionDataBuilder.getDigestFromBytes(Buffer.from(`fixture gas ${gasVersion}`)) });
  let mode: "respond" | "response-lost" | "fail-before-commit" | "rejected" | "rejected-response-lost" = "respond";
  const observedMarkerTypes: string[] = [];
  const submitted: Array<{ signature: string[]; digest: string; bytes: string; call: string; callPackageID: string }> = [];
  const receipts = new Map<string, any>();
  const failNext = next => { mode = next; };
  const fixtureClient = createAssemblyGrpcFixture({
    async objectRecord({ id }) {
      if (id === CAP_ID) return { data: { owner: { AddressOwner: address(OWNER) }, content: { fields: { authorized_object_id: chainID } } } };
      assert.equal(id, chainID);
      return { data: { type: `${WORLD.packageId}::storage_unit::StorageUnit`, content: { fields: {
        key: { item_id: String(STORAGE_ID), tenant: "dev" }, type_id: String(STORAGE), owner_cap_id: CAP_ID,
        status: { status: { variant: marker?.released ? "NULL" : "OFFLINE" } }, location: { location_hash: locationHash },
        energy_source_id: { vec: [address(NODE_ID)] }, extension: { vec: [] },
      } } } };
    },
    async dynamicRecord({ name }) {
      assert.deepEqual([name.type, name.value], ["0x2::object::ID", CAP_ID]);
      return { data: { content: { fields: { value: { max_capacity: origin.storageCapacity } } } } };
    },
  });
  const client = {
    ...fixtureClient,
    async getObject(input) {
      if (input.objectId === MARKER_ID) return { object: { objectId: MARKER_ID, json: { value: marker } } };
      if (input.objectId === GAS_ID) return { object: { ...gasRef(),
        owner: { $kind: "AddressOwner", AddressOwner: ADMIN_ID }, json: { balance: "1000000000" } } };
      return fixtureClient.getObject(input);
    },
    async getDynamicField(input) {
      if (input.name.type === "0x2::object::ID") return fixtureClient.getDynamicField(input);
      assert.deepEqual([input.parentId, input.name.type, input.name.bcs], [chainID, MARKER_TYPE, Uint8Array.of(0)]);
      observedMarkerTypes.push(input.name.type);
      if (!marker) throw new ObjectError("notExists", "Relocation marker is absent", { objectId: MARKER_ID, reason: "notFound" });
      return { dynamicField: { fieldId: MARKER_ID, name: input.name } };
    },
    async getTransaction({ digest }) {
      if (!receipts.has(digest)) throw new Error("transaction lookup unavailable");
      return receipts.get(digest);
    },
    async executeTransaction({ transaction, signatures }) {
      const digest = TransactionDataBuilder.getDigestFromBytes(transaction);
      const data = TransactionDataBuilder.fromBytes(transaction);
      assert.equal(data.commands.length, 1);
      const call = data.commands[0].MoveCall!;
      assert.equal(call.module, "storage_unit");
      const released = call.function === "release_for_relocation";
      assert.equal(call.function, released ? "release_for_relocation" : "anchor_after_relocation");
      const argument = (index: number) => {
        const ref = call.arguments[index];
        assert.ok(ref.$kind === "Input", "Relocation argument must be a transaction input");
        return data.inputs[ref.Input];
      };
      const pure = (index: number) => Buffer.from(argument(index).Pure!.bytes, "base64");
      const revisionAt = (index: number) => pure(index).readBigUInt64LE();
      const refs = [0, 1, 2].map(index => argument(index).Object!.SharedObject!.objectId);
      assert.deepEqual(refs, [chainID, WORLD.locationRegistryId, WORLD.adminAclId]);
      submitted.push({ signature: signatures, digest, bytes: Buffer.from(transaction).toString("base64"),
        call: call.function, callPackageID: call.package });
      const outcome = mode;
      mode = "respond";
      if (outcome === "fail-before-commit") throw new Error("transport down before commit");
      assert.deepEqual(data.gasData.payment, [gasRef()]);
      const success = outcome !== "rejected" && outcome !== "rejected-response-lost";
      if (success) {
        assert.equal(revisionAt(3), BigInt(marker?.revision ?? 0));
        const revision = Number(revisionAt(4));
        marker = { released, revision };
        locationHash = released ? chainTransitHash(chainID, revision)
          : assemblyLocationHash({ ...snapshot(), chainRelocationRevision: revision });
        if (!released) {
          assert.deepEqual(bcs.vector(bcs.u8()).parse(pure(5)), locationHash);
          assert.equal(pure(6).readBigUInt64LE(), BigInt(SYSTEM));
          assert.deepEqual([7, 8, 9].map(index => bcs.string().parse(pure(index))),
            Object.values(snapshot().position).map(String));
        }
      }
      const status = { success, error: success ? null : { message: "Move abort" } };
      gasVersion++;
      const gas = gasRef();
      const result = { digest, status, events: [], effects: { status, transactionDigest: digest,
        gasObject: { objectId: gas.objectId, outputState: "ObjectWrite", outputVersion: gas.version,
          outputDigest: gas.digest, outputOwner: { $kind: "AddressOwner", AddressOwner: ADMIN_ID } } } };
      const response = success ? { $kind: "Transaction", Transaction: result }
        : { $kind: "FailedTransaction", FailedTransaction: result };
      receipts.set(digest, response);
      if (outcome === "response-lost") throw new Error("connection lost after commit");
      if (outcome === "rejected-response-lost") throw new Error("connection lost after chain rejection");
      return response;
    },
    async waitForTransaction(input) { return this.getTransaction(input); },
  };

  function openWorker() {
    const state = fs.existsSync(mirrorPath) ? JSON.parse(fs.readFileSync(mirrorPath, "utf8")) : {};
    const save = () => fs.writeFileSync(mirrorPath, JSON.stringify(state));
    const adminSigner = { toSuiAddress: () => ADMIN_ID, signTransaction: async () => ({ signature: "fixture signature" }) };
    const executor = createAssemblyTransactionExecutor({ client, journalPath, chainId: "local", packageId: WORLD.packageId,
      adminSigner, getSigner: () => adminSigner, assertCurrent: async () => {} });
    const world = { ...WORLD, relocation: { ...WORLD.relocation, packageId: activeCallPackageID } };
    const chain = createSuiAssemblyChain({ client, world, tenant: "dev", deriveId: address,
      execute(label, tx, ownerId, assertCurrent) {
        // Resolve known shared fixtures so the real executor can build offline BCS transaction data.
        tx.setGasPrice(1000);
        tx.setGasPayment([gasRef()]);
        tx.addBuildPlugin(async (data, _options, next) => {
          data.inputs = data.inputs.map(entry => !entry.UnresolvedObject ? entry : ({
            $kind: "Object", Object: { $kind: "SharedObject", SharedObject: {
              objectId: entry.UnresolvedObject.objectId, initialSharedVersion: "1", mutable: true,
            } },
          }));
          await next();
        });
        return executor.execute(label, tx, ownerId, assertCurrent);
      },
    });
    return { state, executor, chain, run: () => reconcileSuiAssemblyRelocations(input(), { state, save, executor, chain }, {
      currentRelocationDeploymentKey: () => deploymentKey, validDestination: () => ({ success: true }), trackedNodeDependents: () => [],
    }) };
  }
  let operation = 0;
  function intent(action: "unanchor" | "anchor", position, callPackageID: string | null = activeCallPackageID) {
    const previous = read();
    const saved = inventory.updateInventoryItem(STORAGE_ID, row => {
      const info = JSON.parse(row.customInfo);
      info[ASSEMBLY_RELOCATION_KEY] = { ...previous, phase: action === "unanchor" ? "unanchoring" : "anchoring",
        revision: previous.revision + 1, chainDeploymentKey: DEPLOYMENT, lastExpectedRevision: previous.revision,
        lastOperation: JSON.stringify([action, null]), pendingChain: { action,
          operationID: `00000000-0000-4000-8000-${String(++operation).padStart(12, "0")}`,
          ...(callPackageID ? { callPackageID } : {}),
          deploymentKey: DEPLOYMENT, expectedChainRevision: previous.chainRevision ?? 0 } };
      return { ...row, customInfo: JSON.stringify(info), spaceState: { ...row.spaceState, position, targetPoint: position } };
    }, { durable: true });
    assert.equal(saved.success, true);
    reloadScene();
    return read().pendingChain.operationID;
  }
  function omitLegacyCallPackagePin() {
    const saved = inventory.updateInventoryItem(STORAGE_ID, row => {
      const info = JSON.parse(row.customInfo);
      delete info[ASSEMBLY_RELOCATION_KEY].pendingChain.callPackageID;
      return { ...row, customInfo: JSON.stringify(info) };
    }, { durable: true });
    assert.equal(saved.success, true);
  }
  function blockAnchor(withShip = false) {
    seed(BLOCKER_ID, withShip ? SHIP : FIELD_STORAGE, DESTINATION, withShip ? { customInfo: "" } : {});
    flushRows();
    const scene = reloadScene();
    if (withShip) {
      if (!scene.getEntityByID(BLOCKER_ID)) {
        const ship = space.buildRuntimeSpaceEntityFromItemRecord(inventory.findItemById(BLOCKER_ID), SYSTEM);
        assert.equal(scene.spawnDynamicEntity(ship, { broadcast: false }).success, true);
      }
      assert.equal(scene.getEntityByID(BLOCKER_ID)?.kind, "ship");
    }
  }
  function clearAnchor() {
    assert.equal(database.remove("items", `/${BLOCKER_ID}`).success, true);
    flushRows();
    reloadScene();
  }
  return { openWorker, intent, read, onDisk, current, children, snapshot, reloadScene, journalPath, submitted, observedMarkerTypes,
    failNext, blockAnchor, clearAnchor, omitLegacyCallPackagePin, readChain: () => marker,
    setDeploymentKey: (value: string) => { deploymentKey = value; },
    setActiveCallPackageID: (value: string) => { activeCallPackageID = value; } };
}

const otherBuild = process.env.EVEJS_CLIENT_BUILD && process.env.EVEJS_CLIENT_BUILD !== "3712181";
const exactBuild = { skip: otherBuild ? "Requires build 3712181 runtime and static data" : false };

test("pinned Sui calls survive package changes and interrupted acknowledgements without duplicate transactions", exactBuild, async t => {
  const f = fixture(t);
  const children = f.children();
  const savedFit = JSON.parse(f.current().customInfo)[FITTING_KEY];
  assert.deepEqual(children.map(row => row.itemID), [MODULE_ID, CARGO_ID]);
  const operationID = f.intent("unanchor", ORIGIN);
  f.reloadScene();
  f.setActiveCallPackageID(UPGRADED_CALL_PACKAGE);
  let worker = f.openWorker();
  const pending = f.read();
  assert.equal(getAssemblyRelocationState(f.onDisk()).pendingChain.callPackageID, WORLD.relocation.packageId);
  f.setDeploymentKey(DEPLOYMENT.replace(WORLD.relocation.typeOrigin, address(100)));
  assert.deepEqual(await worker.run(), [`${STORAGE_ID}: Relocation deployment changed`]);
  assert.deepEqual(f.read(), pending);
  assert.equal(worker.executor.hasPending(), false);
  assert.deepEqual(f.submitted, []);
  f.setDeploymentKey(DEPLOYMENT);
  f.failNext("response-lost");
  await assert.rejects(worker.run(), /lost after commit/);
  const journal = JSON.parse(fs.readFileSync(f.journalPath, "utf8"));
  assert.equal(journal.pending.label, `assembly:${STORAGE_ID}:relocation:unanchor:${operationID}`);
  assert.deepEqual([journal.pending.digest, journal.pending.bytes, journal.pending.signatures],
    [f.submitted[0].digest, f.submitted[0].bytes, f.submitted[0].signature]);
  assert.equal(f.submitted[0].callPackageID, WORLD.relocation.packageId);
  assert.deepEqual(f.readChain(), { revision: 1, released: true });
  assert.equal(f.read().phase, "unanchoring");
  assert.equal(worker.state.relocationReleased[STORAGE_ID], operationID);

  f.reloadScene();
  worker = f.openWorker();
  await worker.executor.recover();
  assert.deepEqual(await worker.run(), []);
  assert.deepEqual([f.read().phase, f.read().chainRevision, f.read().lastChainOperationID], ["unanchored", 1, operationID]);
  assert.equal(f.submitted.length, 1);

  const anchorID = f.intent("anchor", DESTINATION);
  assert.equal(getAssemblyRelocationState(f.onDisk()).pendingChain.callPackageID, UPGRADED_CALL_PACKAGE);
  f.setActiveCallPackageID(WORLD.relocation.packageId);
  worker = f.openWorker();
  const update = inventory.updateInventoryItem;
  const failedAcknowledgement = t.mock.method(inventory, "updateInventoryItem", (id, updater, options) =>
    id === STORAGE_ID && options?.durable ? { success: false, errorMsg: "injected local save failure" } : update(id, updater, options));
  try { await assert.rejects(worker.run(), /ASSEMBLY_RELOCATION_PERSIST_FAILED/); }
  finally { failedAcknowledgement.mock.restore(); }
  assert.equal(worker.executor.hasPending(), false);
  assert.equal(f.read().phase, "anchoring");
  assert.equal(getAssemblyRelocationState(f.onDisk()).pendingChain.operationID, anchorID);
  assert.deepEqual(f.readChain(), { revision: 2, released: false });
  assert.equal(f.submitted[1].callPackageID, UPGRADED_CALL_PACKAGE);

  f.blockAnchor(); // The committed operation wins over a later obstacle.
  f.omitLegacyCallPackagePin(); // Pre-pinning intent with an already confirmed anchor.
  worker = f.openWorker();
  await worker.executor.recover();
  assert.deepEqual(await worker.run(), []);
  assert.deepEqual([f.read().phase, f.read().chainRevision, f.read().lastChainOperationID], ["anchored", 2, anchorID]);
  assert.deepEqual(f.read().chainDeploymentKey, DEPLOYMENT);
  assert.equal(worker.state.relocationReleased[STORAGE_ID], undefined);
  assert.deepEqual(f.current().spaceState.position, DESTINATION);
  assert.deepEqual(f.children(), children);
  assert.deepEqual(getAssemblyRelocationState(f.onDisk()), f.read());
  assert.deepEqual(children.map(row => f.onDisk(row.itemID)), children);
  assert.deepEqual(JSON.parse(f.current().customInfo)[FITTING_KEY], savedFit);
  assert.equal(Object.values<any>(inventory.getAllItems()).filter(row =>
    row.typeID === STORAGE && row.ownerID === OWNER && row.locationID === SYSTEM).length, 1);
  assert.deepEqual(f.submitted.map(entry => entry.call), ["release_for_relocation", "anchor_after_relocation"]);
  assert.ok(f.observedMarkerTypes.length >= 4);
  assert.deepEqual([...new Set(f.observedMarkerTypes)], [MARKER_TYPE]);
  const chain = await worker.chain.readAssembly(f.snapshot());
  assert.deepEqual([chain.id, chain.ownerCapId, chain.networkNodeId], [address(STORAGE_ID), CAP_ID, address(NODE_ID)]);
});

test("post-intent obstruction rejects a new anchor submission and the same assembly can recover", exactBuild, async t => {
  const f = fixture(t);
  f.intent("unanchor", ORIGIN);
  let worker = f.openWorker();
  f.failNext("fail-before-commit");
  await assert.rejects(worker.run(), /transport down before commit/);
  assert.equal(f.readChain(), null);
  f.omitLegacyCallPackagePin();
  f.setActiveCallPackageID(UPGRADED_CALL_PACKAGE);
  worker = f.openWorker();
  await worker.executor.recover();
  assert.deepEqual(await worker.run(), []);
  assert.deepEqual(f.submitted[0], f.submitted[1], "uncertain signed work must replay identical bytes");
  assert.equal(f.read().phase, "unanchored");

  const deniedID = f.intent("anchor", DESTINATION);
  f.blockAnchor();
  space.scenes.delete(SYSTEM); // Recovery must also check the saved footprint after a cold scene start.
  assert.deepEqual(await worker.run(), []);
  assert.deepEqual([f.read().phase, f.read().chainRevision, f.read().lastChainOperationID, f.read().lastChainError],
    ["unanchored", 1, deniedID, "ASSEMBLY_PLACEMENT_OCCUPIED"]);
  const read = unwrapMarshalValue(new SmartAssemblyService().Handle_get_assembly_relocation([STORAGE_ID], { characterID: OWNER }));
  assert.equal(read.errorCode, "ASSEMBLY_PLACEMENT_OCCUPIED");
  assert.match(read.error, /anchor again/i);
  assert.deepEqual(f.current().spaceState.position, DESTINATION);
  assert.equal(worker.executor.hasPending(), false);
  assert.equal(f.submitted.length, 2);

  f.clearAnchor();
  f.intent("anchor", DESTINATION);
  f.blockAnchor(true);
  assert.deepEqual(await worker.run(), []);
  assert.deepEqual([f.read().phase, f.read().chainRevision, f.read().lastChainError],
    ["unanchored", 1, "ASSEMBLY_PLACEMENT_OCCUPIED"]);
  assert.equal(f.submitted.length, 2, "a live ship also blocks submission");

  f.clearAnchor();
  f.intent("anchor", DESTINATION);
  f.failNext("rejected");
  assert.deepEqual(await worker.run(), []);
  assert.deepEqual([f.read().phase, f.read().chainRevision, f.read().lastChainError],
    ["unanchored", 1, "ASSEMBLY_RELOCATION_CHAIN_REJECTED"]);
  assert.equal(worker.executor.getLastTransaction().status, "failure");
  f.intent("anchor", DESTINATION);
  assert.deepEqual(await worker.run(), []);
  assert.deepEqual([f.read().phase, f.read().chainRevision, f.read().lastChainError], ["anchored", 2, undefined]);
  assert.deepEqual(f.current().spaceState.position, DESTINATION);
  assert.equal(worker.state.relocationReleased[STORAGE_ID], undefined);
});

test("an unsigned legacy intent without original call package evidence remains pending", exactBuild, async t => {
  const f = fixture(t);
  f.intent("unanchor", ORIGIN, null);
  const pending = f.read();
  f.setActiveCallPackageID(UPGRADED_CALL_PACKAGE);
  const worker = f.openWorker();
  const failures = await worker.run();
  assert.equal(failures.length, 1);
  assert.match(failures[0], /no verified original call package/);
  assert.deepEqual(getAssemblyRelocationState(f.onDisk()), pending);
  assert.equal(worker.executor.hasPending(), false);
  assert.deepEqual(f.submitted, []);
  assert.equal(f.readChain(), null);
});

test("a definitive failure receipt resolves a legacy unpinned signed intent", exactBuild, async t => {
  const f = fixture(t);
  const operationID = f.intent("unanchor", ORIGIN);
  let worker = f.openWorker();
  f.failNext("rejected-response-lost");
  await assert.rejects(worker.run(), /lost after chain rejection/);
  assert.equal(worker.executor.hasPending(), true);
  f.omitLegacyCallPackagePin();
  f.setActiveCallPackageID(UPGRADED_CALL_PACKAGE);
  worker = f.openWorker();
  await assert.rejects(worker.executor.recover(), /Move abort/);
  assert.equal(worker.executor.hasPending(), false);
  const receipt = worker.executor.getLastTransaction();
  assert.equal(receipt.label, `assembly:${STORAGE_ID}:relocation:unanchor:${operationID}`);
  const unrelated = t.mock.method(worker.executor, "getLastTransaction", () => ({ ...receipt, label: "other-operation" }));
  assert.match((await worker.run())[0], /no verified original call package/);
  assert.equal(f.read().phase, "unanchoring");
  unrelated.mock.restore();
  assert.deepEqual(await worker.run(), []);
  assert.deepEqual([f.read().phase, f.read().lastChainOperationID, f.read().lastChainError],
    ["anchored", operationID, "ASSEMBLY_RELOCATION_CHAIN_REJECTED"]);
  assert.equal(f.readChain(), null);
  assert.equal(f.submitted.length, 1);
});
