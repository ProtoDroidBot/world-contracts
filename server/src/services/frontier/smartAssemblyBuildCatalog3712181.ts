const config = require("../../config");

export const SMART_ASSEMBLY_TEST_MATERIAL_TYPE_ID = 89794;
export const SHARED_SMART_ASSEMBLY_CONSTRUCTION_SITE_TYPE_ID = 91713;

// The exact 3712181 finished assembly rows below still have authored models,
// components and activation timers. They have no dedicated construction site
// or chain creation record. Footprints round up the cached collision bounds.
const LEGACY_ASSEMBLIES: Readonly<Record<number, { groupID: number; footprintRadius: number }>> = Object.freeze({
  87033: { groupID: 4855, footprintRadius: 1963 }, // Hedgehog
  87097: { groupID: 4854, footprintRadius: 184 }, // Legacy Refuge
  87568: { groupID: 4852, footprintRadius: 100 }, // Sepulchre
  88084: { groupID: 4849, footprintRadius: 418 }, // Large Storage Unit
  88095: { groupID: 4849, footprintRadius: 89 }, // Small Crude Silo
  88096: { groupID: 4849, footprintRadius: 183 }, // Crude Silo
  88097: { groupID: 4849, footprintRadius: 458 }, // Large Crude Silo
  88102: { groupID: 4856, footprintRadius: 67 }, // Small Crude Lift
  88103: { groupID: 4856, footprintRadius: 306 }, // Crude Lift
  88104: { groupID: 4856, footprintRadius: 1497 }, // Large Crude Lift
});

export function usesLocalSmartAssemblyBuildCatalog(): boolean {
  return Number(config.clientBuild) === 3712181 ||
    (config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3767371);
}

export function getLegacySmartAssemblyBuild(typeID: number) {
  return usesLocalSmartAssemblyBuildCatalog() ? LEGACY_ASSEMBLIES[typeID] : undefined;
}

export function getLocalSmartAssemblyAuthoredCollisionRadius(typeID: number): number {
  if (!usesLocalSmartAssemblyBuildCatalog()) return 0;
  // Network Node's graphics resolve to a 861.208 m bound in bundle.collision.
  return typeID === 88092 ? 862 : LEGACY_ASSEMBLIES[typeID]?.footprintRadius || 0;
}

function isUsableBuildMaterial(typeID: number, getItemMetadata: (typeID: number) => any): boolean {
  const material = getItemMetadata(typeID);
  return !!material && material.typeID === typeID && (material.categoryID === 4 || material.categoryID === 25) &&
    material.groupID > 0 && material.published !== false && Number.isFinite(material.volume) && material.volume > 0;
}

export function getEffectiveSmartAssemblyBuildCost(rawCost: unknown, getItemMetadata: (typeID: number) => any) {
  const entries = rawCost && typeof rawCost === "object" && !Array.isArray(rawCost) ? Object.entries(rawCost) : [];
  if (entries.length && entries.every(([key, quantity]) => {
    const typeID = Number(key);
    return Number.isSafeInteger(typeID) && typeID > 0 && typeof quantity === "number" &&
      Number.isSafeInteger(quantity) && quantity > 0 &&
      isUsableBuildMaterial(typeID, getItemMetadata);
  })) {
    return Object.fromEntries(entries);
  }
  return isUsableBuildMaterial(SMART_ASSEMBLY_TEST_MATERIAL_TYPE_ID, getItemMetadata)
    ? { [SMART_ASSEMBLY_TEST_MATERIAL_TYPE_ID]: 1 } : {};
}
