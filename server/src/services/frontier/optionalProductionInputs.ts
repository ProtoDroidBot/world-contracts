type OptionalProductionChoice = {
  type_id: number;
  quantity_per_run: number;
  bonus_percent: number;
};

type OptionalProductionDefinition = {
  chemistry_recipe_id: number;
  industry_blueprint_id: number;
  output_type_id: number;
  slot_id: number;
  property_id: number;
  attribute_id: number;
  stat_name: string;
  standard_value: number;
  maximum_value: number;
  material_property_id: number;
  material_per_full_bonus: number;
  choices: readonly OptionalProductionChoice[];
};

type OptionalEffectMaterial = { quantity: number; properties: Record<string, number> };

// Standard values are the 3712181 type Dogma values. Each maximum is the
// authored Chemistry upper bound for the corresponding output property.
const definitions: readonly OptionalProductionDefinition[] = Object.freeze([
  Object.freeze({
    chemistry_recipe_id: 80,
    industry_blueprint_id: 1515,
    output_type_id: 95316,
    slot_id: 1,
    property_id: 114,
    attribute_id: 83,
    stat_name: "Repair amount",
    standard_value: 300,
    maximum_value: 362.626001316889,
    material_property_id: 4, // Density
    material_per_full_bonus: 400000,
    choices: Object.freeze([
      Object.freeze({ type_id: 89259, quantity_per_run: 2, bonus_percent: 4 }),
      Object.freeze({ type_id: 77801, quantity_per_run: 4, bonus_percent: 8 }),
    ]),
  }),
  Object.freeze({
    chemistry_recipe_id: 82,
    industry_blueprint_id: 1512,
    output_type_id: 95317,
    slot_id: 1,
    property_id: 183,
    attribute_id: 77,
    stat_name: "Mining amount",
    standard_value: 13,
    maximum_value: 17.644421215358264,
    material_property_id: 92, // Free silica fraction
    material_per_full_bonus: 8,
    choices: Object.freeze([
      Object.freeze({ type_id: 77803, quantity_per_run: 2, bonus_percent: 10 }),
      Object.freeze({ type_id: 95345, quantity_per_run: 1, bonus_percent: 20 }),
    ]),
  }),
]);

function isOptionalProductionProfile(): boolean {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3712181;
}

function getOptionalProductionDefinition(kind: "chemistry" | "industry", id: number) {
  // Converted Chemistry recipes keep their original Industry blueprint IDs.
  const definition = definitions.find(entry => entry.industry_blueprint_id === id ||
    (kind === "chemistry" && entry.chemistry_recipe_id === id));
  if (!definition) return null;
  if (isOptionalProductionProfile()) return definition;
  if (kind !== "chemistry" || !require("./raspBerth3767371").isRaspBerth3767371Profile()) return null;
  const { propertyRanges } = require("./data/chemistry3767371.json");
  const maximum = propertyRanges[definition.output_type_id]?.[definition.property_id]?.max;
  return Number.isFinite(maximum) ? { ...definition, maximum_value: maximum } : null;
}

function getOptionalIndustryBlueprintIDs(): number[] {
  return isOptionalProductionProfile() ? definitions.map(entry => entry.industry_blueprint_id) : [];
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

function applyOptionalProductionChoice(
  definition: OptionalProductionDefinition,
  choice: OptionalProductionChoice,
  properties: Record<string, number>,
) {
  const baseline = definition.standard_value;
  const value = Math.min(definition.maximum_value, baseline * (100 + choice.bonus_percent) / 100);
  return {
    properties: { ...properties, [definition.property_id]: value },
    stat: { name: definition.stat_name, base_value: baseline, value },
  };
}

function applyOptionalInputEffects(
  definition: OptionalProductionDefinition | null,
  properties: Record<string, number>,
  materials: readonly OptionalEffectMaterial[],
  multiplier: number,
) {
  if (!definition) return { properties, stat: null };
  const bonus = materials.reduce((sum, material) => {
    const property = material.properties[definition.material_property_id];
    const contribution = Number.isFinite(property) && property > 0
      ? (property / definition.material_per_full_bonus) * (material.quantity / multiplier) : 0;
    return sum + contribution;
  }, 0);
  const baseline = definition.standard_value;
  const calculated = Math.round(baseline * (1 + bonus) * 1e6) / 1e6;
  const value = Math.min(definition.maximum_value, calculated);
  return value > baseline ? {
    properties: { ...properties, [definition.property_id]: value },
    stat: { name: definition.stat_name, base_value: baseline, value },
  } : { properties, stat: null };
}

function getOptionalProductionStat(item: any): { name: string; attribute_id: number; value: number } | null {
  const variant = item?.chemistryVariant;
  if (variant?.optionalProduction !== true) return null;
  const definition = definitions.find(entry => entry.output_type_id === item.typeID);
  if (!definition) return null;
  const value = variant.properties?.[definition.property_id];
  if (!Number.isFinite(value) || value < definition.standard_value || value > definition.maximum_value) return null;
  return { name: definition.stat_name, attribute_id: definition.attribute_id, value };
}

module.exports = { getOptionalProductionDefinition, getOptionalIndustryBlueprintIDs, readOptionalProductionSelection,
  applyOptionalProductionChoice, applyOptionalInputEffects, getOptionalProductionStat };
