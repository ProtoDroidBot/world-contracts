type Occupancy = Readonly<{ length: number; width: number; height: number }>;

type ModuleGeometry = Readonly<{
  occupancy?: Occupancy;
  placement?: { must_be_in_root?: number };
  system?: string;
}>;

const catalog = require("./data/legacyCreationBoxes3712181.json") as {
  revision: number;
  mesh_type_id: number;
  graphic_id: number;
  legacy_box_type_ids: number[];
};

export const LEGACY_CREATION_BOX_REVISION = catalog.revision;
export const LEGACY_CREATION_BOX_MESH_TYPE_ID = catalog.mesh_type_id;
export const LEGACY_CREATION_BOX_TYPE_IDS: readonly number[] = Object.freeze(catalog.legacy_box_type_ids);
const legacyBoxTypeIDs = new Set(LEGACY_CREATION_BOX_TYPE_IDS);

export function isLegacyCreationBoxType(typeID: number): boolean {
  return legacyBoxTypeIDs.has(typeID);
}

export function getLegacyCreationBoxModule(typeID: number, capacitor: ModuleGeometry) {
  const occupancy = capacitor?.occupancy;
  if (!isLegacyCreationBoxType(typeID) || !occupancy ||
      ![occupancy.length, occupancy.width, occupancy.height].every(dimension =>
        Number.isSafeInteger(dimension) && dimension > 0)) {
    return null;
  }

  // Copy the box geometry without adding any of the capacitor's gameplay.
  return {
    _key: typeID,
    typeID,
    graphicID: catalog.graphic_id,
    occupancy: { length: occupancy.length, width: occupancy.width, height: occupancy.height },
    placement: { must_be_in_root: capacitor.placement?.must_be_in_root ?? 0 },
    system: capacitor.system,
  };
}
