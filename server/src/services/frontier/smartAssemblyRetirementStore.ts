import { getAssemblyRelocationState } from "./smartAssemblyRelocationState";

const { createTableRepository } = require("../../gameStore/tableRepository");
const TABLE = "smartAssemblyRetirements";
let repository: ReturnType<typeof createTableRepository>;

function retirementRepository() {
  return repository ??= createTableRepository("service:frontier", { strict: true });
}

export type AssemblyRetirementOutcome = "retired" | "never-created";

type DestroyedReleasedAssembly = {
  itemID: number;
  ownerID: number;
  typeID: number;
  solarSystemID: number;
  relocationRevision: number;
  chainRevision: number;
  deploymentKey: string;
  destroyedAtMs: number;
  outcome?: AssemblyRetirementOutcome;
};

export function isDestroyedSuiRetirementCandidate(item): boolean {
  const state = getAssemblyRelocationState(item);
  return state.phase === "unanchored" && typeof state.chainDeploymentKey === "string" &&
    state.chainDeploymentKey.length > 0 && Number.isSafeInteger(state.chainRevision) && state.chainRevision >= 0 &&
    [item?.itemID, item?.ownerID, item?.typeID, item?.locationID].every(id => Number.isSafeInteger(id) && id > 0) &&
    require("./deploymentRuntime").getBuildDefinition(item.typeID)?.createOnChain === true;
}

export function getDestroyedReleasedAssembly(itemID: number): DestroyedReleasedAssembly | null {
  return retirementRepository().read(TABLE, `/${itemID}`).data ?? null;
}

export function listDestroyedReleasedAssemblies(): DestroyedReleasedAssembly[] {
  return Object.values(retirementRepository().read(TABLE, "/").data ?? {});
}

export function prepareReleasedAssemblyDestruction(item) {
  if (!isDestroyedSuiRetirementCandidate(item)) return null;
  const state = getAssemblyRelocationState(item);
  const existing = getDestroyedReleasedAssembly(item.itemID);
  if (existing) throw new Error(`Assembly ${item.itemID} already has a destruction receipt`);
  const row: DestroyedReleasedAssembly = {
    itemID: item.itemID, ownerID: item.ownerID, typeID: item.typeID, solarSystemID: item.locationID,
    relocationRevision: state.revision, chainRevision: state.chainRevision, deploymentKey: state.chainDeploymentKey,
    destroyedAtMs: Date.now(),
  };
  return retirementRepository().prepareAtomicRowWrite(TABLE, row.itemID, row);
}

export function acknowledgeReleasedAssemblyRetirement(itemID: number, outcome: AssemblyRetirementOutcome) {
  const row = getDestroyedReleasedAssembly(itemID);
  if (!row || (row.outcome && row.outcome !== outcome)) return false;
  if (row.outcome) return true;
  const repo = retirementRepository();
  return repo.commitAtomicRowWrites([repo.prepareAtomicRowWrite(TABLE, itemID, { ...row, outcome })]).success === true;
}
