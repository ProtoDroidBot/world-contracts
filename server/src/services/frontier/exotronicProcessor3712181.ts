type ExotronicProcessor = {
  typeID: number;
  sourceTypeID: number;
  name: string;
  description: string;
  graphicID: number;
  iconID: number;
  mass: number;
  volume: number;
  occupancy: { length: number; width: number; height: number };
  attributes: Record<number, number>;
  effectEntries: { effectID: number; isDefault: number }[];
};

export const EXOTRONIC_PROCESSOR_3712181: Readonly<ExotronicProcessor> =
  require("./data/exotronicProcessor3712181.json");

export function getExotronicProcessor3712181() {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && [3712181, 3767371].includes(Number(config.clientBuild))
    ? EXOTRONIC_PROCESSOR_3712181
    : null;
}

export function formatCreationCpuBudgetError(data: { cpuShortfall?: number } = null) {
  const shortfall = Number(data?.cpuShortfall);
  return Number.isFinite(shortfall) && shortfall > 0
    ? `This fit needs ${Number(shortfall.toPrecision(3))} tf more CPU. Switch off a module or fit an Exotronic Processor.`
    : "This fit exceeds the ship's CPU output. Switch off a module or fit an Exotronic Processor.";
}

export function addExotronicProcessorDogma(payload) {
  const processor = getExotronicProcessor3712181();
  if (!processor) return payload;

  const { typeID, name, attributes, effectEntries } = processor;
  return {
    ...payload,
    typesByTypeID: {
      ...payload?.typesByTypeID,
      [typeID]: { typeID, typeName: name, attributes, effectEntries },
    },
  };
}
