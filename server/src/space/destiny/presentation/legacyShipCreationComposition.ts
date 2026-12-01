const { buildDict, buildList } = require("../../../services/_shared/serviceHelpers");
const { rotateVectorWxyz } = require("../collision/collisionBundle");

type Vector = [number, number, number];
type Rotation = { x: number; y: number; z: number; w: number };
type Part = {
  type_id: number;
  position: Vector;
  rotation: [number, number, number, number];
  mirrored?: boolean;
};
type CompositionCacheEntry = {
  typeID: number;
  ownerID: number;
  customInfo: string;
  signature: string | undefined;
};

const compositions = new WeakMap<object, CompositionCacheEntry>();

function usesLegacyShipCreationComposition(compatibilityProfile, clientBuild) {
  return [3712181, 3767371].includes(Number(clientBuild)) &&
    String(compatibilityProfile).trim().toLowerCase() === "frontier";
}

function rotationDict(rotation: Rotation) {
  return buildDict([["x", rotation.x], ["y", rotation.y], ["z", rotation.z], ["w", rotation.w]]);
}

function combineRotations(part: Rotation, socket: Rotation): Rotation {
  const { x, y, z, w } = part;
  const result = {
    x: w * socket.x + x * socket.w + y * socket.z - z * socket.y,
    y: w * socket.y - x * socket.z + y * socket.w + z * socket.x,
    z: w * socket.z + x * socket.y - y * socket.x + z * socket.w,
    w: w * socket.w - x * socket.x - y * socket.y - z * socket.z,
  };
  const length = Math.hypot(result.x, result.y, result.z, result.w);
  if (length <= Number.EPSILON) return socket;
  const scale = (result.w < 0 ? -1 : 1) / length;
  return { x: result.x * scale, y: result.y * scale, z: result.z * scale, w: result.w * scale };
}

function buildWeaponHardpoint(point, part: Part, attachedTypeID: number) {
  const [x, y, z, w] = part.rotation;
  const partRotation = { x, y, z, w };
  // Composition sockets use hull-space transforms. The fitting snapshot stores
  // their transforms relative to the authored part, like the native server.
  const position = rotateVectorWxyz(point, partRotation);
  return buildDict([
    ["hardpoint_type", "weapon"],
    ["attached_item_id", point.attachedItemID],
    ["attached_type_id", attachedTypeID],
    ["position", buildList([
      position.x + part.position[0],
      position.y + part.position[1],
      position.z + part.position[2],
    ])],
    ["rotation", rotationDict(combineRotations(partRotation, point.rotation))],
  ]);
}

function buildLegacyShipCreationComposition(shipItem) {
  if (!shipItem?.customInfo || shipItem.singleton !== 1) return undefined;

  const {
    CREATION_WEAPON_RECEIVER_TYPE_ID,
    getLegacyShipCreationCandidate,
    getLegacyShipCreationRevision,
  } = require("../../../services/frontier/reflexCreationCandidate");
  const revision = getLegacyShipCreationRevision(shipItem);
  if (!Number.isSafeInteger(revision) || revision <= 0) return undefined;

  const candidate = getLegacyShipCreationCandidate(shipItem.typeID);
  if (candidate?.revision !== revision) return undefined;

  const { getAttachedExteriorParents, readCreationState } = require("../../../services/frontier/creationRuntime");
  const state = readCreationState(shipItem);
  if (state?.templateTypeID !== shipItem.typeID) return undefined;

  const parts = candidate.template.parts as Record<number, Part>;
  const partRows = Object.entries(parts).map(([partID, part]) => {
    const [x, y, z, w] = part.rotation;
    return buildDict([
      ["part_id", Number(partID)],
      ["type_id", part.type_id],
      ["position", buildList(part.position)],
      ["rotation", rotationDict({ x, y, z, w })],
      ["mirrored", part.mirrored === true],
    ]);
  });

  const hardpointRows = [];
  if (state.hardpoints.some(point => point.attachedItemID)) {
    const { ITEM_FLAGS, listContainerItems } = require("../../../services/inventory/itemStore");
    const fitted = new Map<number, any>(listContainerItems(
      shipItem.ownerID, shipItem.itemID, ITEM_FLAGS.CREATION_FITTING, { readOnly: true },
    ).filter(item => item.singleton === 1).map(item => [item.itemID, item]));
    const parents = getAttachedExteriorParents(shipItem, shipItem.ownerID, state, id => fitted.get(id));
    for (const point of state.hardpoints) {
      const parent = parents.get(point.attachedItemID);
      const part = parts[point.partID];
      if (parent?.typeID === CREATION_WEAPON_RECEIVER_TYPE_ID && part) {
        hardpointRows.push(buildWeaponHardpoint(point, part, fitted.get(point.attachedItemID).typeID));
      }
    }
  }
  return buildDict([["parts", buildList(partRows)], ["hardpoints", buildList(hardpointRows)]]);
}

function refreshLegacyShipCreationComposition(entity, shipItem, compatibilityProfile, clientBuild) {
  if (!usesLegacyShipCreationComposition(compatibilityProfile, clientBuild) || entity?.kind !== "ship") {
    return false;
  }
  const previous = compositions.get(entity);
  const hull = shipItem?.itemID === entity.itemID && shipItem.typeID === entity.typeID ? shipItem : null;
  const typeID = hull?.typeID || 0;
  const ownerID = hull?.ownerID || 0;
  const customInfo = hull?.singleton === 1 ? hull.customInfo : "";
  if (!previous && !customInfo) return false;
  if (previous?.typeID === typeID && previous.ownerID === ownerID && previous.customInfo === customInfo) {
    return false;
  }

  const projected = buildLegacyShipCreationComposition(hull);
  // After an advertised composition, clear it explicitly if the source no
  // longer qualifies. Conventional ships omit the field on every message.
  const value = projected === undefined && entity.legacyShipCreationComposition !== undefined ? null : projected;
  // Moving balls are copied to per-session presentation snapshots before they
  // reach the encoder. Keep the projected, public dictionary on both copies.
  if (value !== undefined) entity.legacyShipCreationComposition = value;
  const signature = JSON.stringify(value);
  compositions.set(entity, { typeID, ownerID, customInfo, signature });
  return signature !== previous?.signature;
}

function getLegacyShipCreationComposition(entity) {
  return entity?.legacyShipCreationComposition;
}

module.exports = {
  getLegacyShipCreationComposition,
  refreshLegacyShipCreationComposition,
  usesLegacyShipCreationComposition,
};
