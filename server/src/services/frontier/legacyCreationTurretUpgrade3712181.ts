import { isLegacyCreationTurretType } from "./legacyCreationBoxes3712181";

const WEAPON_RECEIVER_TYPE_ID = 95303;

type Hardpoint = Readonly<{
  interiorItemID: number;
  hardpointIndex: number;
  attachedItemID: number | null;
}>;

type CreationLayout = Readonly<{
  modules: readonly Readonly<{ itemID: number; typeID: number }>[];
  interiorPlacements: readonly Readonly<{ itemID: number }>[];
  hardpoints: readonly Hardpoint[];
}>;

type UpgradeBlocker = {
  code: "LEGACY_TURRET_UPGRADE_LAYOUT_INVALID" | "LEGACY_TURRET_HARDPOINT_UNAVAILABLE";
  itemID: number;
};

export function planLegacyCreationTurretUpgrade<State extends CreationLayout>(
  state: State,
  turretItemIDs: readonly number[],
): { state: State; blockers: UpgradeBlocker[] } {
  if (turretItemIDs.length === 0) return { state, blockers: [] };

  const orderedTurretIDs = [...turretItemIDs].sort((left, right) => left - right);
  const turretIDs = new Set<number>();
  for (const itemID of orderedTurretIDs) {
    const modules = state.modules.filter(module => module.itemID === itemID);
    if (turretIDs.has(itemID) || modules.length !== 1 ||
        !isLegacyCreationTurretType(modules[0].typeID) ||
        state.interiorPlacements.filter(placement => placement.itemID === itemID).length !== 1 ||
        state.hardpoints.some(point => point.attachedItemID === itemID || point.interiorItemID === itemID)) {
      return { state, blockers: [{ code: "LEGACY_TURRET_UPGRADE_LAYOUT_INVALID", itemID }] };
    }
    turretIDs.add(itemID);
  }

  const placedIDs = new Set(state.interiorPlacements.map(placement => placement.itemID));
  const receiverIDs = new Set(state.modules
    .filter(module => module.typeID === WEAPON_RECEIVER_TYPE_ID && placedIDs.has(module.itemID))
    .map(module => module.itemID));
  const receiverSlots = state.hardpoints
    .map((point, index) => ({ point, index }))
    .filter(({ point }) => point.hardpointIndex === 0 && receiverIDs.has(point.interiorItemID));
  if (new Set(receiverSlots.map(({ point }) => point.interiorItemID)).size !== receiverSlots.length) {
    return { state, blockers: [{ code: "LEGACY_TURRET_UPGRADE_LAYOUT_INVALID", itemID: orderedTurretIDs[0] }] };
  }
  const available = receiverSlots
    .filter(({ point }) => point.attachedItemID === null)
    .sort((left, right) => left.point.interiorItemID - right.point.interiorItemID);
  if (available.length < orderedTurretIDs.length) {
    return { state, blockers: [{
      code: "LEGACY_TURRET_HARDPOINT_UNAVAILABLE",
      itemID: orderedTurretIDs[available.length],
    }] };
  }

  const attachments = new Map(orderedTurretIDs.map((itemID, index) => [available[index].index, itemID]));
  return {
    state: {
      ...state,
      interiorPlacements: state.interiorPlacements.filter(placement => !turretIDs.has(placement.itemID)),
      hardpoints: state.hardpoints.map((point, index) => attachments.has(index)
        ? { ...point, attachedItemID: attachments.get(index) }
        : point),
    },
    blockers: [],
  };
}
