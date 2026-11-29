import assert = require("node:assert/strict");
import { setTimeout as delay } from "node:timers/promises";

const inventory = require("../../src/services/inventory/itemStore");
const PacketDispatcher = require("../../src/network/packetDispatcher");
const { unwrapMarshalValue } = require("../../src/services/_shared/serviceHelpers");
const { createTableRepository } = require("../../src/gameStore/tableRepository");
const { getAssemblyWorkClock } = require("../../src/services/frontier/smartAssemblyRelocationState");
const catalog = require("../../src/services/frontier/data/chemistry3712181.json");

const FIELD_CARGO = 0;
const SCANNER_RECIPE = 87;
const DIRECTIONAL_SCANNER = 95322;
const RESERVE_TYPE = 88335;
const RESERVE_QUANTITY = 17;
const FILETIME_EPOCH_OFFSET = 116444736000000000n;

type WrappedRemoteError = { machoErrorResponse?: { payload?: { header?: [unknown, [string, ...unknown[]]] } } };

function remoteError(reason: string) {
  return (error: unknown) => (error as WrappedRemoteError)?.machoErrorResponse?.payload?.header?.[1]?.[0] === reason;
}

export type FieldStorageRestartCargo = {
  inputs: Record<number, number[]>;
  expectedRemainders: Record<number, number>;
  reserveID: number;
};

function scannerRecipe() {
  const recipe = catalog.recipes.find(row => row.recipe_id === SCANNER_RECIPE);
  assert.ok(recipe);
  return recipe;
}

export function seedFieldStorageRestartCargo({ ownerID, assemblyID }: { ownerID: number; assemblyID: number }): FieldStorageRestartCargo {
  function grant(typeID: number, quantity: number): number {
    const result = inventory.grantItemToCharacterLocation(ownerID, assemblyID, FIELD_CARGO, typeID, quantity,
      { singleton: 0, forceNewStack: true });
    assert.equal(result.success, true, result.errorMsg);
    assert.equal(result.data.items.length, 1);
    return result.data.items[0].itemID;
  }

  const inputs = {};
  const expectedRemainders = {};
  for (const { index, typeID, quantity } of scannerRecipe().inputs) {
    const stack = Math.ceil(quantity) * 2;
    const itemID = grant(typeID, stack);
    inputs[index] = [itemID];
    expectedRemainders[itemID] = stack - quantity;
  }
  const reserveID = grant(RESERVE_TYPE, RESERVE_QUANTITY);
  return { inputs, expectedRemainders, reserveID };
}

export function fieldStorageRestartScenario(serviceManager, session, assemblyID: number, moduleID: number,
  cargo: FieldStorageRestartCargo) {
  const creation = serviceManager.lookup("creation");
  const broker = serviceManager.lookup("invbroker");
  assert.ok(creation && broker, "the booted server must register the Creation and inventory services");
  const dispatcher = new PacketDispatcher(serviceManager);
  const ownerID = Number(session.characterID ?? session.charid);
  const cargoIDs = [...Object.values(cargo.inputs).flat(), cargo.reserveID];
  const destination = { destination_id: assemblyID, destination_flag_id: FIELD_CARGO };
  let openCargoBinding: string | null = null;

  function callBoundInventory(oid: string, method: string, args: unknown[]) {
    const prior = session.currentBoundObjectID;
    session.currentBoundObjectID = oid;
    try {
      assert.equal(serviceManager.lookup(oid), broker);
      return broker.callMethod(method, args, session, {});
    } finally {
      session.currentBoundObjectID = prior;
    }
  }

  function assertStockCargo(expectedIDs: number[]) {
    // Field Storage's native cargo controller binds the assembly's invbroker and lists flag zero.
    const bound = broker.callMethod("GetInventoryFromId", [assemblyID], session, {});
    dispatcher._scanAndRegisterOIDs(bound, broker);
    openCargoBinding = broker._extractBoundObjectId(bound);
    assert.ok(openCargoBinding);
    const rows = callBoundInventory(openCargoBinding, "List", [FIELD_CARGO]).items.map(row => row.fields);
    assert.equal(rows.length, expectedIDs.length);
    assert.deepEqual(new Set(rows.map(row => Number(row.itemID))), new Set(expectedIDs));
    for (const row of rows) {
      assert.deepEqual([Number(row.ownerID), Number(row.locationID), Number(row.flagID)], [ownerID, assemblyID, FIELD_CARGO]);
    }
  }

  async function chemistry(action: string, kwargs = {}) {
    return unwrapMarshalValue(await creation.callMethod("activate_ability",
      [assemblyID, moduleID, `digital_chemistry_${action}`], session, { type: "dict", entries: Object.entries(kwargs) },
    ));
  }

  function assertCargoAfterDebit() {
    for (const [itemID, quantity] of Object.entries(cargo.expectedRemainders)) {
      const row = inventory.findItemById(Number(itemID));
      assert.ok(row);
      assert.deepEqual([row.ownerID, row.locationID, row.flagID, row.chemistryVariant?.quantity ?? row.stacksize],
        [ownerID, assemblyID, FIELD_CARGO, quantity]);
    }
    const reserve = inventory.findItemById(cargo.reserveID);
    assert.ok(reserve);
    assert.deepEqual([reserve.typeID, reserve.ownerID, reserve.locationID, reserve.flagID, reserve.stacksize],
      [RESERVE_TYPE, ownerID, assemblyID, FIELD_CARGO, RESERVE_QUANTITY]);
  }

  function assertJob(job, jobID: number) {
    assert.ok(job, "the paid Emergency Printer job should remain available");
    assert.deepEqual([job.recipe_job_id, job.recipe_id, job.facility_id, job.location_id, job.destination_id, job.destination_flag_id],
      [jobID, SCANNER_RECIPE, moduleID, assemblyID, assemblyID, FIELD_CARGO]);
  }

  return {
    async start(): Promise<number> {
      const snapshot = unwrapMarshalValue(await creation.callMethod("get_creation", [assemblyID], session));
      assert.deepEqual(snapshot.onboard_cargo, { location_id: assemblyID, flag_id: FIELD_CARGO, capacity: 30000,
        allow_take: true, allow_add: true, inventory_kind: "field_storage" });
      assertStockCargo(cargoIDs);
      const order = { ...destination, recipe_id: SCANNER_RECIPE, input_item_ids: cargo.inputs, requested_multiplier: 1 };
      const preview = await chemistry("preview", order);
      assert.equal(preview.plan.duration, scannerRecipe().duration);
      const job = await chemistry("start", order);
      assert.ok(Number.isSafeInteger(job.recipe_job_id));
      assertJob(job, job.recipe_job_id);
      assertCargoAfterDebit();
      return job.recipe_job_id;
    },

    async assertSuspended(jobID: number): Promise<void> {
      assert.throws(() => broker.callMethod("GetInventoryFromId", [assemblyID], session, {}), remoteError("FakeItemNotFound"));
      if (openCargoBinding) {
        const previousBinding = openCargoBinding;
        assert.throws(() => callBoundInventory(previousBinding, "List", [FIELD_CARGO]), remoteError("CustomNotify"));
      }
      await assert.rejects(chemistry("list_jobs"), remoteError("CreationError_UnknownCreation"));
      const workClock = getAssemblyWorkClock(inventory.findItemById(moduleID));
      assert.equal(workClock.paused, true);
      const repo = createTableRepository("service:frontier-economy", { strict: true });
      assertJob(repo.read("digitalChemistryState", `/3712181:facility:${moduleID}`).data, jobID);
      assertCargoAfterDebit();
    },

    async assertRestored(jobID: number): Promise<void> {
      assertStockCargo(cargoIDs);
      const { recipes } = await chemistry("list_recipes");
      assert.ok(recipes.some(recipe => recipe.recipe_id === SCANNER_RECIPE));
      const { job } = await chemistry("list_jobs");
      assertJob(job, jobID);
      assertCargoAfterDebit();
    },

    async collect(jobID: number): Promise<number> {
      const deadline = Date.now() + (scannerRecipe().duration + 5) * 1000;
      const { job } = await chemistry("list_jobs");
      assertJob(job, jobID);
      const readyAtMs = Number((BigInt(job.end_time) - FILETIME_EPOCH_OFFSET) / 10_000n);
      assert.ok(readyAtMs <= deadline, "the restored timer should finish within one production run");
      if (readyAtMs > Date.now()) await delay(readyAtMs - Date.now());
      for (;;) {
        let completed;
        try {
          ({ completed } = await chemistry("complete", destination));
        } catch (error) {
          if (!/TimerNotReached/.test(error.message) || Date.now() >= deadline) throw error;
          await delay(300);
          continue;
        }
        assertJob(completed, jobID);
        assert.equal(completed.state, 4);
        const minted = Object.values<number>(completed.minted_item_ids);
        assert.equal(minted.length, 1);
        const item = inventory.findItemById(minted[0]);
        assert.deepEqual([item.ownerID, item.locationID, item.flagID, item.typeID], [ownerID, assemblyID, FIELD_CARGO, DIRECTIONAL_SCANNER]);
        await assert.rejects(chemistry("complete", destination), /NothingToComplete/);
        assertStockCargo([...cargoIDs, item.itemID]);
        assertCargoAfterDebit();
        return item.itemID;
      }
    },
  };
}
