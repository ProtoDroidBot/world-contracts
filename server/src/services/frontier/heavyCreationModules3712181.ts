type HeavyCreationModule = {
  typeID: number;
  sourceTypeID: number;
  assemblyTypeID: number;
  name: string;
  description: string;
  graphicID: number;
  iconID: number;
  mass: number;
  volume: number;
  occupancy: { length: number; width: number; height: number };
  powerGrid: number;
};

export const HEAVY_CREATION_MODULES_3712181: readonly HeavyCreationModule[] =
  require("./data/heavyCreationModules3712181.json");

export function getHeavyCreationModules3712181() {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && [3712181, 3767371].includes(Number(config.clientBuild))
    ? HEAVY_CREATION_MODULES_3712181 : [];
}

export function addHeavyCreationModuleDogma(payload) {
  const modules = getHeavyCreationModules3712181();
  if (!modules.length) return payload;

  const typesByTypeID = { ...payload?.typesByTypeID };
  for (const { typeID, name, powerGrid } of modules) {
    typesByTypeID[typeID] = {
      typeID,
      typeName: name,
      attributes: { 30: powerGrid, 50: 0 },
      effectEntries: [{ effectID: 16, isDefault: 0 }],
    };
  }
  return { ...payload, typesByTypeID };
}
