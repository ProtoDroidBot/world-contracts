type OptionalProductionChoice = {
  type_id: number;
  quantity_per_run: number;
  bonus_percent: number;
};

const HULL_REPAIRER_TYPE_ID = 95316;
const REPAIR_AMOUNT_PROPERTY_ID = 114;
const HULL_REPAIR_AMOUNT_ATTRIBUTE_ID = 83;
// Build 3712181 uses this Dogma value for a standard, unmodified Hull Repairer.
const STANDARD_REPAIR_AMOUNT = 300;
const MAX_CRAFTED_REPAIR_AMOUNT = 362.626001316889;
const repairer = Object.freeze({
  slot_id: 1,
  stat_name: "Repair amount",
  output_type_id: HULL_REPAIRER_TYPE_ID,
  property_id: REPAIR_AMOUNT_PROPERTY_ID,
  choices: Object.freeze([
    Object.freeze({ type_id: 89259, quantity_per_run: 2, bonus_percent: 4 }),
    Object.freeze({ type_id: 77801, quantity_per_run: 4, bonus_percent: 8 }),
  ]),
});

function getOptionalProductionDefinition(kind: "chemistry" | "industry", id: number) {
  if (id !== (kind === "chemistry" ? 80 : 1515)) return null;
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3712181 ? repairer : null;
}

function readOptionalProductionSelection(value: unknown): number | null {
  if (value == null) return null;
  if (typeof value !== "number" && typeof value !== "bigint") throw new Error("INVALID_OPTIONAL_INPUT");
  const itemID = Number(value);
  if (!Number.isSafeInteger(itemID) || itemID <= 0) {
    throw new Error("INVALID_OPTIONAL_INPUT");
  }
  return itemID;
}

function repairAmount(choice: OptionalProductionChoice): number {
  return Math.min(MAX_CRAFTED_REPAIR_AMOUNT, STANDARD_REPAIR_AMOUNT * (100 + choice.bonus_percent) / 100);
}

function applyOptionalProductionChoice(
  definition: typeof repairer,
  choice: OptionalProductionChoice,
  properties: Record<string, number>,
) {
  const value = repairAmount(choice);
  return {
    properties: { ...properties, [definition.property_id]: value },
    stat: { name: definition.stat_name, base_value: STANDARD_REPAIR_AMOUNT, value },
  };
}

function getOptionalProductionRepairAmount(item: any): number | null {
  const variant = item?.chemistryVariant;
  if (item?.typeID !== HULL_REPAIRER_TYPE_ID || variant?.optionalProduction !== true) return null;
  const value = variant.properties?.[REPAIR_AMOUNT_PROPERTY_ID];
  return Number.isFinite(value) && value >= STANDARD_REPAIR_AMOUNT && value <= MAX_CRAFTED_REPAIR_AMOUNT ? value : null;
}

module.exports = { getOptionalProductionDefinition, readOptionalProductionSelection,
  applyOptionalProductionChoice, getOptionalProductionRepairAmount, HULL_REPAIR_AMOUNT_ATTRIBUTE_ID };
