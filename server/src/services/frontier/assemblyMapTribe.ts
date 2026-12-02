import { createHash } from "node:crypto";

import {
  listAssemblyMapItems,
  projectAssemblyMapItems,
  readDeployedAssemblyMapRecord,
} from "./assemblyMapProjection";

const itemStore = require("../inventory/itemStore");
const { createTableRepository } = require("../../gameStore/tableRepository");
const { CUSTOM_CORPORATION_ID_START, CUSTOM_ALLIANCE_ID_START } = require("../corporation/corporationIdRanges");

const TABLE = "assemblyMapTribeShares";
type Member = { accountID: number; corporationID: number; joinedAt: string };
type Share = { ownerID: number; accountID: number; joinedAt: string; typeID: number; deployedAt: number };
type Shares = Record<string, Share>;
type MapAssemblyRecord = NonNullable<ReturnType<typeof readDeployedAssemblyMapRecord>>;

let repository: ReturnType<typeof createTableRepository>;
function tribeRepository() {
  return repository ??= createTableRepository("service:map", { strict: true });
}

function validID(id: number): boolean {
  return Number.isSafeInteger(id) && id > 0;
}

function filetime(value: unknown): string | null {
  const text = String(value ?? "");
  return /^[1-9]\d{0,19}$/.test(text) ? text : null;
}

function readMember(characterID: number): Member | null {
  if (!validID(characterID)) return null;
  const record = tribeRepository().read("characters", `/${characterID}`).data;
  const corporationID = Number(record?.corporationID);
  const accountID = Number(record?.accountId);
  const joinedAt = filetime(record?.startDateTime);
  if (!validID(accountID) || !validID(corporationID) || corporationID < CUSTOM_CORPORATION_ID_START ||
      corporationID >= CUSTOM_ALLIANCE_ID_START || !joinedAt) return null;
  return { accountID, corporationID, joinedAt };
}

function resolveTribe(characterID: number, worldKey: string) {
  if (typeof worldKey !== "string" || !worldKey) return null;
  const member = readMember(characterID);
  if (!member) return null;
  // The local Frontier tribe channel uses the gameplay corporation ledger.
  // Its player-created charter and current character affiliation establish membership.
  const { corporationID } = member;
  const charter = tribeRepository().read("corporations", `/records/${corporationID}`).data;
  const charterDate = filetime(charter?.createdAt ?? charter?.createDate);
  if (Number(charter?.corporationID) !== corporationID || charter?.isNPC !== false ||
      Number(charter.deleted ?? 0) !== 0 || !validID(Number(charter.creatorID)) || !charterDate) return null;

  const key = createHash("sha256").update(JSON.stringify([worldKey, corporationID, charterDate])).digest("hex");
  const result = tribeRepository().read(TABLE, `/${key}`);
  if (!result.success && result.errorMsg !== "ENTRY_NOT_FOUND") return null;
  const shares = result.data ?? {};
  if (typeof shares !== "object" || Array.isArray(shares)) return null;
  return { member, key, shares: shares as Shares };
}

function shareMatchesRecord(share: Share | undefined, record: MapAssemblyRecord, member: Member | null): boolean {
  return Boolean(share && member && share.ownerID === record.item.ownerID &&
    share.accountID === member.accountID && share.joinedAt === member.joinedAt &&
    share.typeID === record.item.typeID && share.deployedAt === record.state.createdAtMs);
}

export function getTribeAssemblyMapScope(characterID: number, worldKey: string) {
  const tribe = resolveTribe(characterID, worldKey);
  if (!tribe) return null;
  const { member, shares } = tribe;
  const { corporationID } = member;
  const owners = new Map<number, Member | null>([[characterID, member]]);
  const findItem = (itemID: number) => itemStore.findItemById(itemID, { readOnly: true });
  const readCurrentMember = (ownerID: number) => {
    if (!owners.has(ownerID)) owners.set(ownerID, readMember(ownerID));
    const owner = owners.get(ownerID);
    return owner?.corporationID === corporationID ? owner : null;
  };
  const isTribeRecord = (record: MapAssemblyRecord) => {
    if (record.item.ownerID === characterID) return false;
    if (record.item.ownerID === corporationID) return true;
    const grant = shares[record.item.itemID];
    return Boolean(grant && shareMatchesRecord(grant, record, readCurrentMember(grant.ownerID)));
  };

  return {
    corporationID,
    canSeeAsTribeAsset(itemID: number): boolean {
      const record = readDeployedAssemblyMapRecord(findItem(itemID));
      return Boolean(record && isTribeRecord(record));
    },
    isSharedOwnedAsset(itemID: number): boolean | undefined {
      const record = readDeployedAssemblyMapRecord(findItem(itemID));
      if (!record || record.item.ownerID !== characterID) return undefined;
      return shareMatchesRecord(shares[itemID], record, member);
    },
    project(systemIDs: readonly number[] | null, canDisplaySystem: (systemID: number) => boolean) {
      const items = listAssemblyMapItems(corporationID, systemIDs, canDisplaySystem);
      if (systemIDs === null) {
        for (const itemID of Object.keys(shares).map(Number).filter(validID)) {
          const item = findItem(itemID);
          if (item) items.push(item);
        }
      } else {
        const ownerIDs = new Set([characterID]);
        for (const grant of Object.values(shares)) {
          if (validID(grant?.ownerID) && readCurrentMember(grant.ownerID)) ownerIDs.add(grant.ownerID);
        }
        for (const ownerID of ownerIDs) items.push(...listAssemblyMapItems(ownerID, systemIDs, canDisplaySystem));
      }
      return projectAssemblyMapItems(items, systemIDs, canDisplaySystem, record => {
        if (isTribeRecord(record)) return "primary";
        return systemIDs !== null && record.item.ownerID === characterID ? "context" : null;
      }, true);
    },
  };
}

export function setTribeAssemblyMapShare(input: { characterID: number; itemID: number; shared: boolean; worldKey: string }) {
  const { characterID, itemID, shared, worldKey } = input;
  if (!validID(itemID) || typeof shared !== "boolean") return { success: false as const, errorMsg: "INVALID_MAP_SHARE" };
  const tribe = resolveTribe(characterID, worldKey);
  if (!tribe) return { success: false as const, errorMsg: "TRIBE_MEMBERSHIP_UNAVAILABLE" };
  const record = readDeployedAssemblyMapRecord(itemStore.findItemById(itemID, { readOnly: true }));
  if (!record || record.item.ownerID !== characterID) return { success: false as const, errorMsg: "MAP_SHARE_NOT_OWNED" };

  const { member, key, shares } = tribe;
  if (shared ? shareMatchesRecord(shares[itemID], record, member) : !Object.hasOwn(shares, itemID)) {
    return { success: true as const, shared, changed: false, corporationID: member.corporationID };
  }
  const next = { ...shares };
  if (shared) {
    next[itemID] = {
      ownerID: characterID, accountID: member.accountID, joinedAt: member.joinedAt,
      typeID: record.item.typeID, deployedAt: record.state.createdAtMs,
    };
  } else {
    delete next[itemID];
  }
  const repo = tribeRepository();
  const proposal = repo.prepareAtomicRowWrite(TABLE, key, Object.keys(next).length ? next : undefined);
  const result = repo.commitAtomicRowWrites([proposal]);
  if (!result.success) return { success: false as const, errorMsg: "MAP_SHARE_WRITE_FAILED" };
  return { success: true as const, shared, changed: true, corporationID: member.corporationID };
}
