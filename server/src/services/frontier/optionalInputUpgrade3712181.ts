type OptionalInputUpgrade = {
  typeID: number;
  sourceTypeID: number;
  name: string;
  description: string;
  graphicID: number;
  iconID: number;
  mass: number;
  volume: number;
  occupancy: { length: number; width: number; height: number };
  cpu: number;
  powerGrid: number;
  attributes: Record<number, number>;
  effectEntries: { effectID: number; isDefault: number }[];
};

export const OPTIONAL_INPUT_UPGRADE_3712181: Readonly<OptionalInputUpgrade> =
  require("./data/optionalInputUpgrade3712181.json");

export function getOptionalInputUpgrade3712181() {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && [3712181, 3767371].includes(Number(config.clientBuild))
    ? OPTIONAL_INPUT_UPGRADE_3712181 : null;
}

export function addOptionalInputUpgradeDogma(payload) {
  const upgrade = getOptionalInputUpgrade3712181();
  if (!upgrade) return payload;

  const { typeID, name, attributes, effectEntries } = upgrade;
  return {
    ...payload,
    typesByTypeID: {
      ...payload?.typesByTypeID,
      [typeID]: { typeID, typeName: name, attributes, effectEntries },
    },
  };
}
