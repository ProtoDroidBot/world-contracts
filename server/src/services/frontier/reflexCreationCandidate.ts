type Placement = {
  part_id: number;
  position: [number, number, number];
  rotation: [number, number, number];
};

type InteriorModule = Placement & {
  type_id: number;
  hardpoints: Array<{
    part_id: number;
    position: [number, number, number];
    rotation: [number, number, number, number];
    exterior_type_id?: number | null;
  }>;
};

type LegacyFittedItem = { itemID: number; typeID: number; flagID: number };

type ShipLayout = {
  template: { _key: number; parts: Record<string, { type_id: number }>; interior_modules: InteriorModule[] };
  parts: Record<number, unknown>;
  legacyLayout: {
    limits: Record<string, number>;
    repairerPlacement?: Placement | null;
  };
};

type ShipCandidate = ShipLayout & { build: number; revision: number };

const reflex = require("./data/reflexCreation3712181.json") as ShipCandidate;
type ShipRoster = {
  build: number;
  revision: number;
  ships: Record<number, ShipLayout>;
};

export const REFLEX_CREATION_TYPE_ID = reflex.template._key;
export const REFLEX_CREATION_CANDIDATE_REVISION = reflex.revision;
export const REFLEX_CREATION_REPAIRER_TYPE_ID = 95316;
export const CREATION_WEAPON_RECEIVER_TYPE_ID = 95303;
export const REFLEX_CREATION_REVISION_KEY = "evejsReflexCreationRevision";
export const LEGACY_SHIP_CREATION_REVISION_KEY = "evejsLegacyShipCreationRevision";
const PUBLISHED_LEGACY_SHIP_CREATION_TYPES = new Set([
  81609, 81611, 81808, 81904, 82424, 82425, 82426, 82430,
  87698, 87846, REFLEX_CREATION_TYPE_ID, 87848, 91106, 91107,
]);

function getUnpublishedShipRoster(): ShipRoster {
  return require("./data/unpublishedLegacyShipCreations3712181.json");
}

const validationProfile = {
  clientBuild: reflex.build,
  compatibilityProfile: "frontier",
};

export function supportsLegacyShipCreationFitting() {
  const config = require("../../config");
  const build = Number(config.clientBuild);
  return (build === validationProfile.clientBuild || build === 3767371) &&
    config.clientCompatibilityProfile === validationProfile.compatibilityProfile;
}

export function isLegacyShipCreationPublicationType(typeID: number) {
  return Object.hasOwn(getUnpublishedShipRoster().ships, typeID);
}

export function isLegacyShipCreationType(typeID: unknown) {
  const id = Number(typeID);
  return Number.isSafeInteger(id) && id > 0 &&
    (PUBLISHED_LEGACY_SHIP_CREATION_TYPES.has(id) || isLegacyShipCreationPublicationType(id));
}

export function getLegacyShipCreationCandidate(typeID: number): ShipCandidate | null {
  if (typeID === REFLEX_CREATION_TYPE_ID) return reflex;
  if (!Number.isSafeInteger(typeID) || typeID <= 0) return null;
  const roster: ShipRoster = PUBLISHED_LEGACY_SHIP_CREATION_TYPES.has(typeID)
    ? require("./data/legacyShipCreations3712181.json")
    : getUnpublishedShipRoster();
  const layout = roster.ships[typeID];
  return layout ? { ...layout, build: roster.build, revision: roster.revision } : null;
}

export function getLegacyShipCreationRevision(item: { typeID?: unknown; customInfo?: unknown }) {
  if (typeof item?.customInfo !== "string" || item.customInfo.length === 0) {
    return undefined;
  }
  let info;
  try {
    info = JSON.parse(item.customInfo);
  } catch {
    return undefined;
  }
  const revision = info?.[LEGACY_SHIP_CREATION_REVISION_KEY] ?? (
    Number(item.typeID) === REFLEX_CREATION_TYPE_ID ? info?.[REFLEX_CREATION_REVISION_KEY] : undefined
  );
  return revision !== undefined && isLegacyShipCreationType(item.typeID) ? revision : undefined;
}

export function isLegacyShipCreationFitting(item: { typeID?: unknown; customInfo?: unknown }) {
  const revision = getLegacyShipCreationRevision(item);
  return Number.isSafeInteger(revision) && revision > 0;
}

const MODULE_PROVIDED_SHIP_ATTRIBUTES = [
  11,   // powerOutput
  37,   // maxVelocity
  38,   // capacity
  48,   // cpuOutput
  600,  // warpSpeedMultiplier
  1281, // baseWarpSpeed
  5633, // fuelCapacity
  6250, // thrust
];

export function usesConvertedCreationModuleCapabilities(item: { typeID?: unknown; customInfo?: unknown }) {
  return supportsLegacyShipCreationFitting() && isLegacyShipCreationFitting(item);
}

export function buildConvertedCreationModuleBaseEntries(item: { typeID?: unknown; customInfo?: unknown }) {
  return usesConvertedCreationModuleCapabilities(item)
    ? MODULE_PROVIDED_SHIP_ATTRIBUTES.map(modifiedAttributeID => ({
      modifiedAttributeID, operation: -1, value: 0, stackingPenalized: false,
    }))
    : [];
}

export const supportsReflexCreationPreview = supportsLegacyShipCreationFitting;

export function isReflexCreationFitting(item: { typeID?: unknown; customInfo?: unknown }) {
  return Number(item?.typeID) === REFLEX_CREATION_TYPE_ID && isLegacyShipCreationFitting(item);
}

export function previewLegacyShipCreationLayout(
  typeID: number,
  repairerItemID?: number,
  boxItems: LegacyFittedItem[] = [],
  turretItems: LegacyFittedItem[] = [],
) {
  const { validateCreationTemplateLayout } = require("./creationLayoutValidation");
  const { getCreationModuleForTemplate } = require("./creationStaticData");
  const { planLegacyCreationBoxPlacements } = require("./legacyCreationPlacement3712181");
  const candidate = getLegacyShipCreationCandidate(typeID);
  if (!candidate) return null;
  const { limits, repairerPlacement } = candidate.legacyLayout;
  const template = structuredClone(candidate.template);
  const reusedModules: Array<Placement & { itemID: number; interiorIndex: number; type_id: number }> = [];
  const reusedTurrets: Array<InteriorModule["hardpoints"][number] & {
    itemID: number; interiorIndex: number; hardpointIndex: number; type_id: number;
  }> = [];
  const reusedModule = repairerItemID === undefined || !repairerPlacement ? null : {
    ...structuredClone(repairerPlacement),
    itemID: repairerItemID,
    type_id: REFLEX_CREATION_REPAIRER_TYPE_ID,
  };
  if (reusedModule) {
    reusedModules.push({ ...reusedModule, interiorIndex: template.interior_modules.length });
    template.interior_modules.push({
      ...structuredClone(repairerPlacement),
      type_id: reusedModule.type_id,
      hardpoints: [],
    });
  }
  const getModule = (moduleTypeID: number) => getCreationModuleForTemplate(moduleTypeID, typeID);
  const { placements, blockers: placementBlockers } = planLegacyCreationBoxPlacements(
    template, candidate.parts, boxItems, getModule,
  );
  for (const { itemID, ...placement } of placements) {
    reusedModules.push({ ...placement, itemID, interiorIndex: template.interior_modules.length });
    template.interior_modules.push(placement);
  }
  const receivers = template.interior_modules.flatMap((interior, interiorIndex) => {
    if (interior.type_id !== CREATION_WEAPON_RECEIVER_TYPE_ID) return [];
    const hardpoint = interior.hardpoints[0];
    return hardpoint && !hardpoint.exterior_type_id ? [{ interiorIndex, hardpoint }] : [];
  });
  if (turretItems.length > receivers.length) {
    for (const { itemID, typeID, flagID } of turretItems.slice(receivers.length)) {
      placementBlockers.push({ code: "LEGACY_TURRET_RECEIVER_UNAVAILABLE", itemID, typeID, flagID });
    }
  } else {
    [...turretItems].sort((left, right) => left.flagID - right.flagID || left.itemID - right.itemID)
      .forEach(({ itemID, typeID }, index) => {
        const { interiorIndex, hardpoint } = receivers[index];
        hardpoint.exterior_type_id = typeID;
        reusedTurrets.push({ ...hardpoint, itemID, interiorIndex, hardpointIndex: 0, type_id: typeID });
      });
  }

  // Preview the candidate without classifying an unconverted inventory item.
  const diagnostics = validateCreationTemplateLayout(template, {
    ...validationProfile,
    getPart: (typeID: number) => candidate.parts[typeID] ?? null,
    getModule,
  });
  return {
    build: candidate.build,
    revision: candidate.revision,
    status: "draft",
    template,
    parts: structuredClone(candidate.parts),
    reusedModule,
    reusedModules,
    reusedTurrets,
    placementBlockers,
    limits: { ...limits },
    diagnostics,
  };
}

export function previewReflexCreationLayout(repairerItemID?: number, boxItems: LegacyFittedItem[] = [], turretItems: LegacyFittedItem[] = []) {
  return previewLegacyShipCreationLayout(REFLEX_CREATION_TYPE_ID, repairerItemID, boxItems, turretItems);
}
