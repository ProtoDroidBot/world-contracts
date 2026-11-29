import assert = require("node:assert/strict");

const { unwrapMarshalValue } = require("../../src/services/_shared/serviceHelpers");
const { validateRefugeFittingAccess } = require("../../src/services/frontier/refugeFittingRuntime");
const { findItemById } = require("../../src/services/inventory/itemStore");
const { readBerthHostIDFromCustomInfo } = require("../../src/services/frontier/berthingRuntime");

type RefugeServiceContext = {
  serviceManager: { lookup(name: string): any };
  session: { shipid: number };
  assemblyID: number;
};

function hasUserNotification(error: any, message: string) {
  const [kind, values] = error?.machoErrorResponse?.payload?.header?.[1] ?? [];
  return kind === "CustomNotify" && unwrapMarshalValue(values)?.notify === message;
}

export function verifyRefugeRestartService({ serviceManager, session, assemblyID, expect }: RefugeServiceContext & {
  expect: "online" | "released" | "out-of-range";
}) {
  const broker = serviceManager.lookup("invbroker");
  const berthing = serviceManager.lookup("berthingSvc");
  assert.ok(broker && berthing, "the server registered both Refuge service consumers");
  const targeted = validateRefugeFittingAccess(session, assemblyID);
  const discovered = broker._getInSpaceFittingServiceAccess(session);
  assert.equal(targeted.item?.itemID, assemblyID);
  if (expect === "online") {
    assert.equal(targeted.success, true, targeted.errorMsg);
    assert.equal(discovered.success, true, discovered.errorMsg);
    assert.equal(discovered.item.itemID, assemblyID);
    assert.equal(targeted.data.rangeMeters, 5_000);
    assert.equal(berthing.Handle_get_my_contract([], session), null, "Refuge also fits visiting ships outside its berth");
    return;
  }

  const reason = expect === "released" ? "REFUGE_NOT_ACTIVE" : "TARGET_TOO_FAR";
  assert.equal(targeted.errorMsg, reason);
  assert.deepEqual([discovered.success, discovered.errorMsg], [false, reason]);
  const message = expect === "released"
    ? "The SmartHangar is not operational." : "Move within SmartHangar access range before docking.";
  assert.throws(() => berthing.Handle_berth([assemblyID], session), error => hasUserNotification(error, message));
}

export function verifyRefugeOccupiedBerth({ serviceManager, session, assemblyID }: RefugeServiceContext) {
  const berthing = serviceManager.lookup("berthingSvc");
  const assembly = serviceManager.lookup("smartAssemblyService");
  assert.ok(berthing && assembly, "the server registered berthing and relocation services");
  const readRelocation = () => unwrapMarshalValue(assembly.Handle_get_assembly_relocation([assemblyID], session));
  const before = readRelocation();
  const contract = unwrapMarshalValue(berthing.Handle_berth([assemblyID], session));
  try {
    assert.deepEqual([contract.host_assembly_id, contract.occupied_ship_id, contract.phase],
      [assemblyID, session.shipid, "berthed"]);
    assert.equal(readBerthHostIDFromCustomInfo(findItemById(session.shipid).customInfo), assemblyID);
    assert.throws(() => assembly.Handle_unanchor_assembly([assemblyID, before.revision], session),
      error => hasUserNotification(error, "This assembly has an active industry job or occupied berth."));
    assert.deepEqual(readRelocation(), before);
  } finally {
    berthing.Handle_undock_berth([assemblyID], session);
  }
  assert.equal(readBerthHostIDFromCustomInfo(findItemById(session.shipid).customInfo), 0);
}
