import assert = require("node:assert/strict");
import test = require("node:test");

test("3712181 Dogma keeps manual firing and conventional ammunition changes exclusive", {
  skip: process.env.EVEJS_CLIENT_BUILD !== "3712181",
}, t => {
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const items = require("../src/services/inventory/itemStore");
  const DogmaService = require("../src/services/dogma/dogmaService");
  const skillShotRuntime = require("../src/services/frontier/skillShotRuntime");
  const spaceRuntime = require("../src/space/runtime");
  const ownerID = 140973292;
  const shipID = 299883292;
  const turretID = shipID + 1;
  const repairerID = shipID + 2;
  const session: Record<string, any> = { characterID: ownerID, shipid: shipID };
  const oldBuild = config.clientBuild;
  const oldProfile = config.clientCompatibilityProfile;
  config.clientBuild = 3712181;
  config.clientCompatibilityProfile = "frontier";
  t.after(() => {
    config.clientBuild = oldBuild;
    config.clientCompatibilityProfile = oldProfile;
    DogmaService._testing.clearPendingModuleReloads();
    items.removeInventoryItem(turretID);
    items.removeInventoryItem(repairerID);
  });

  database.ensureTable("items");
  for (const [itemID, typeID, flagID] of [[turretID, 92402, 27], [repairerID, 95316, 19]]) {
    const row = items.buildInventoryItem({
      itemID, typeID, ownerID, locationID: shipID, flagID, singleton: 1,
      moduleState: { online: true },
    });
    assert.equal(database.write("items", String(itemID), row).success, true);
  }
  items.resetInventoryStoreForTests();

  const dogma = new DogmaService();
  const fired: number[] = [];
  t.mock.method(spaceRuntime, "activateGenericModule", (_session, item) => {
    fired.push(item.itemID);
    return { success: true };
  });
  const power = t.mock.method(dogma, "_setModuleOnlineState", () => ({ success: true }));

  for (const effectName of ["projectileFired", "", "unknownEffectName"]) {
    assert.throws(() => dogma.Handle_Activate([turretID, effectName, 9001, 1], session), (error: any) => {
      const args = error.machoErrorResponse?.payload?.header?.[1];
      return args?.[0] === "CustomNotify" &&
        args[1]?.entries.find(([key]) => key === "notify")?.[1] === "Use the aiming controls to fire this module.";
    });
  }
  assert.deepEqual(fired, []);
  assert.equal(dogma.Handle_Activate([turretID, "online"], session), 1);
  assert.deepEqual(power.mock.calls[0].arguments, [shipID, turretID, true, session]);

  assert.equal(dogma.Handle_Activate([repairerID, "structureRepair"], session), 1);
  const pendingReloads = DogmaService._testing.getPendingModuleReloads();
  pendingReloads.set(turretID, { moduleTypeID: 92402, completeAtMs: Date.now() - 10 });
  pendingReloads.set(repairerID, { moduleTypeID: 95316, completeAtMs: Date.now() + 10 });
  assert.equal(DogmaService.hasPendingLegacyTurretReload(turretID), true);
  assert.equal(DogmaService.hasPendingLegacyTurretReload(repairerID), false);
  assert.equal(pendingReloads.has(turretID), true, "aiming cannot consume or prune a reload");
  pendingReloads.delete(turretID);
  assert.equal(DogmaService.hasPendingLegacyTurretReload(turretID), false);

  session._space = { systemID: 30000004, shipID };
  const firing = t.mock.method(skillShotRuntime, "isModuleFiring", (_session, moduleID) => moduleID === turretID);
  const isBusy = (error: any) => error.machoErrorResponse?.payload?.header?.[1]?.[0] === "EffectAlreadyActive2";
  assert.throws(() => dogma.Handle_LoadAmmo([shipID, [repairerID, turretID], [], shipID], session), isBusy);
  assert.throws(() => dogma.Handle_UnloadAmmo([shipID, [repairerID, turretID], shipID], session), isBusy);
  assert.deepEqual(firing.mock.calls.map(call => call.arguments), [[session, turretID], [session, turretID]]);

  delete session._space;
  config.clientBuild = 3693609;
  assert.equal(DogmaService.hasPendingLegacyTurretReload(turretID), false);
  assert.equal(dogma.Handle_Activate([turretID, "projectileFired", 9001, 1], session), 1);
  assert.deepEqual(fired, [repairerID, turretID]);
});
