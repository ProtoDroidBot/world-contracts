import { createHash } from "node:crypto";

const { applyOptionalInputEffects, applyOptionalProductionChoice, getOptionalProductionDefinition,
  readOptionalProductionSelection } = require("./optionalProductionInputs");
const { unwrapMarshalValue } = require("../_shared/serviceHelpers");

type Properties = Record<string, number>;
type Material = { type_id: number; quantity_kind: string; quantity: number; properties: Properties };
type Member = Material & { item: any };
type Slot = { typeID: number; kind: string; properties: Properties; available: number; members: Member[] };
type Term = { value: number; weight: number; coefficient?: number };
type Consumption = { itemID: number; typeID: number; quantity: number; slotIndex?: number; properties?: Properties;
  plainStack?: boolean; allowSingleton?: boolean; expected: { locationID: number; flagID: number } };

const UNIT_SCALE = 10000;
const FLOAT32_EPSILON = 2 ** -23;

function roundDiscrete(value: number) {
  const lower = Math.floor(value);
  return value - lower === 0.5 ? lower + Math.abs(lower % 2) : Math.round(value);
}

function floorToRealUnits(value: number) {
  return Math.floor(value * UNIT_SCALE + 1e-5) / UNIT_SCALE;
}

function reject(reason: string): never {
  throw Object.assign(new Error(reason), { code: reason });
}
const inputError = (reason: string): never => reject("DigitalChemistryInputError_" + reason);
const planError = (reason: string): never => reject("DigitalChemistryPlanError_" + reason);

function isNeotype(catalog, typeID) {
  return catalog.types.some(type => type.typeID === typeID && type.quantityKind != null);
}

function quantityKind(catalog, typeID) {
  return catalog.types.find(type => type.typeID === typeID)?.quantityKind ?? "discrete";
}

function defaultProperties(catalog, typeID): Properties {
  return { ...catalog.defaultProperties[typeID] };
}

function getChemistryMaterialFacts(catalog, item): Material | null {
  if (!item || !isNeotype(catalog, item.typeID)) return null;
  const variant = item.chemistryVariant;
  return {
    type_id: item.typeID,
    quantity_kind: quantityKind(catalog, item.typeID),
    quantity: variant?.quantity ?? (item.singleton ? 1 : item.stacksize ?? item.quantity),
    properties: variant?.properties ? { ...variant.properties } : defaultProperties(catalog, item.typeID),
  };
}

function optionalInputStackQuantity(catalog, item): number {
  const quantity = item.stacksize ?? item.quantity;
  return !item.singleton && !item.chemistryVariant && quantityKind(catalog, item.typeID) === "discrete" &&
    Number.isSafeInteger(quantity) && quantity > 0 ? quantity : 0;
}

function quantitySteps(quantity: number, kind: string): number {
  if (kind !== "continuous") return Number.isSafeInteger(quantity) && quantity > 0 ? quantity : 0;
  const raw = quantity * UNIT_SCALE;
  const steps = Math.round(raw);
  return steps > 0 && Number.isSafeInteger(steps) && Math.abs(raw - steps) <= 1e-5 ? steps : 0;
}

function requiredInputMaterial(catalog, item, quantityOverride?: number): Material | null {
  if (item.singleton && !item.chemistryVariant) return null;
  const material = getChemistryMaterialFacts(catalog, item);
  const quantity = quantityOverride ?? material?.quantity ?? item.stacksize ?? item.quantity;
  const kind = material?.quantity_kind ?? quantityKind(catalog, item.typeID);
  const steps = quantity * (kind === "continuous" ? UNIT_SCALE : 1);
  if (!(quantity > 0) || !Number.isSafeInteger(Math.round(steps)) ||
      Math.abs(steps - Math.round(steps)) > 1e-5) return null;
  return { quantity, type_id: item.typeID, quantity_kind: kind, properties: material?.properties ?? {} };
}

function optionalInputMaterial(catalog, item): Material | null {
  const material = getChemistryMaterialFacts(catalog, item);
  if (!material || !Object.values(material.properties).every(Number.isFinite)) return null;
  if (!item.chemistryVariant && item.singleton) {
    return item.singleton === 1 ? { ...material, quantity_kind: "discrete" } : null;
  }
  return quantitySteps(material.quantity, material.quantity_kind) ? material : null;
}

function readOptionalInputSlots(value) {
  if (value == null) return [];
  const rows = unwrapMarshalValue(value);
  if (!Array.isArray(rows)) inputError("SlotMismatch");
  return rows;
}

function chemistryVariantID(material: Material): bigint {
  // Identical materials retain their variant identity across stack splits.
  const properties = Object.entries(material.properties)
    .map(([key, value]): [number, number] => [Number(key), value]).sort(([a], [b]) => a - b);
  const digest = createHash("sha256").update(JSON.stringify([material.type_id, properties])).digest();
  return (digest.readBigUInt64BE() & 0x7fffffffffffffffn) || 1n;
}

function inside(value: number, min: number | null, max: number | null) {
  return Number.isFinite(value) &&
    (min == null || value >= min || min - value <= FLOAT32_EPSILON * Math.max(Math.abs(value), Math.abs(min))) &&
    (max == null || value <= max || value - max <= FLOAT32_EPSILON * Math.max(Math.abs(value), Math.abs(max)));
}

function matchingTraits(catalog, _typeID, properties: Properties): number[] {
  const matching: number[] = [];
  for (const [traitID, bounds] of Object.entries<any>(catalog.traitProperties)) {
    const passed = Object.entries<any>(bounds).every(([propertyID, range]) => {
      const definition = catalog.properties[propertyID];
      return inside(properties[propertyID], range.min ?? definition.naturalMin, range.max ?? definition.naturalMax);
    });
    if (passed) matching.push(Number(traitID));
  }
  return matching.sort((a, b) => a - b);
}

function recipesAtFacility(catalog, facilityTypeID) {
  const assigned = catalog.facilities[facilityTypeID];
  if (!assigned) reject("DigitalChemistryFacilityError_NotAFacility");
  return catalog.recipes.filter(recipe => Object.hasOwn(assigned, recipe.recipe_id));
}

// The client counts identical property vectors once for an unweighted average.
// Splitting an inventory stack must not change a material's blended properties.
function mergeProperties(catalog, members: Member[]): Properties {
  if (members.length === 1) return members[0].properties;
  const variants = new Map<string, { properties: Properties; quantity: number }>();
  const keys = Object.keys(members[0].properties).sort();
  for (const member of members) {
    if (Object.keys(member.properties).length !== keys.length || keys.some(key => !Number.isFinite(member.properties[key]))) {
      inputError("NoVariantDetails");
    }
    const signature = JSON.stringify(keys.map(key => member.properties[key]));
    const existing = variants.get(signature);
    if (existing) existing.quantity += member.quantity;
    else variants.set(signature, { properties: member.properties, quantity: member.quantity });
  }
  const all = [...variants.values()];
  const result: Properties = {};
  for (const key of keys) {
    const values = all.map(v => v.properties[key]);
    switch (catalog.properties[key]?.mergeMethod) {
      case "weighted_average":
        result[key] = all.reduce((sum, v) => sum + v.properties[key] * v.quantity, 0) / all.reduce((sum, v) => sum + v.quantity, 0);
        break;
      case "average": result[key] = values.reduce((sum, n) => sum + n, 0) / values.length; break;
      case "min": result[key] = Math.min(...values); break;
      case "max": result[key] = Math.max(...values); break;
      default: planError("TransformFailed");
    }
  }
  return result;
}

function parseSlots(value): Map<number, any> {
  const entries = value instanceof Map ? [...value] : value?.type === "dict" ? value.entries :
    value && (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null) ? Object.entries(value) : null;
  if (!Array.isArray(entries)) inputError("SlotMismatch");
  const slots = new Map<number, any>();
  for (const row of entries) {
    if (!Array.isArray(row) || row.length !== 2 || !/^\d+$/.test(String(row[0]))) inputError("SlotMismatch");
    const key = Number(row[0]);
    if (!Number.isSafeInteger(key) || slots.has(key)) inputError("SlotMismatch");
    slots.set(key, row[1]);
  }
  return slots;
}

function resolveMember(catalog, rawID, resolveItem, used: Set<number>): Member {
  const id = Number(rawID);
  if (!Number.isSafeInteger(id) || id <= 0 || !["number", "bigint"].includes(typeof rawID)) inputError("ItemNotFound");
  if (used.has(id)) inputError("DuplicateItem");
  used.add(id);
  const resolved = resolveItem(id);
  const item = resolved?.item;
  if (!item || item.itemID !== id) inputError("ItemNotFound");
  if (item.singleton && !item.chemistryVariant) inputError("Singleton");
  const material = requiredInputMaterial(catalog, item, resolved.quantity);
  if (!material) inputError("NotEnoughMaterial");
  return { ...material, item, properties: resolved.properties ?? material.properties };
}

function resolveSlots(catalog, recipe, inputs, resolveItem, used: Set<number>): Map<number, Slot> {
  const entries = parseSlots(inputs);
  if (entries.size !== recipe.inputs.length) inputError("SlotMismatch");
  const slots = new Map<number, Slot>();
  for (const input of recipe.inputs) {
    const value = entries.get(input.index);
    const ids = value?.type === "list" ? value.items : value;
    if (!Array.isArray(ids) || ids.length === 0) inputError("SlotEmpty");
    if (ids.length > 64) inputError("TooManyStacks");
    const members: Member[] = ids.map(rawID => resolveMember(catalog, rawID, resolveItem, used));
    const first = members[0];
    if (members.some(m => m.type_id !== first.type_id)) inputError("MixedTypes");
    if (input.typeID == null ? first.quantity_kind === "discrete" : input.typeID !== first.type_id) inputError("SlotMismatch");
    const properties = mergeProperties(catalog, members);
    const required = recipe.inputTraits.filter(trait => trait.inputIndex === input.index);
    if (required.length) {
      const fits = (values: Properties) => {
        const traits = matchingTraits(catalog, first.type_id, values);
        return required.every(row => traits.includes(row.traitID));
      };
      if (!members.every(m => fits(m.properties)) || !fits(properties)) inputError("SlotMismatch");
    }
    const available = members.reduce((sum, member) => sum + member.quantity, 0);
    if (!Number.isSafeInteger(Math.round(available * (first.quantity_kind === "continuous" ? UNIT_SCALE : 1)))) inputError("NotEnoughMaterial");
    slots.set(input.index, { typeID: first.type_id, kind: first.quantity_kind, properties, available, members });
  }
  return slots;
}

// Largest-remainder allocation on the client's quantity grid. Integer arithmetic
// avoids overdraw and preserves deterministic ties even for large stacks.
function apportion(consumed: number, members: Member[], kind: string) {
  const scale = kind === "continuous" ? UNIT_SCALE : 1;
  const steps = members.map(m => BigInt(roundDiscrete(m.quantity * scale)));
  const total = steps.reduce((a, b) => a + b, 0n);
  const draw = BigInt(roundDiscrete(consumed * scale));
  if (draw <= 0n || draw > total) inputError("NotEnoughMaterial");
  const parts = steps.map(n => draw * n / total);
  const order = steps.map((n, i) => ({ i, rem: draw * n % total }))
    .sort((a, b) => a.rem === b.rem ? a.i - b.i : a.rem > b.rem ? -1 : 1);
  const extra = Number(draw - parts.reduce((a, b) => a + b, 0n));
  for (const { i } of order.slice(0, extra)) parts[i] += 1n;
  return parts.map(n => Number(n) / scale);
}

function interpolate(x: number, points) {
  const sorted = [...points].sort((a, b) => a.x - b.x);
  if (!sorted.length) planError("TransformMissing");
  if (x <= sorted[0].x) return sorted[0].y;
  for (let i = 1; i < sorted.length; i++) {
    const low = sorted[i - 1], high = sorted[i];
    if (x <= high.x) return low.y + (high.y - low.y) * ((x - low.x) / (high.x - low.x));
  }
  return sorted.at(-1).y;
}

function evaluate(transform, sources, points, consumed): number {
  const terms: Term[] = sources.map(source => {
    const slot = consumed.get(source.inputIndex);
    let value = slot?.properties[source.sourcePropertyID];
    if (source.log10) value = Math.log10(source.log10Floor == null ? value : Math.max(value, source.log10Floor));
    if (!Number.isFinite(value)) planError("TransformFailed");
    return { value, weight: slot.quantity, coefficient: source.coefficient };
  });
  let result: number;
  switch (transform.op) {
    case "fixed": result = transform.fixedValue; break;
    case "linearCombination": result = terms.reduce((n, term) => n + term.value * term.coefficient, transform.linearConstant ?? 0); break;
    case "multiply": result = terms.reduce((n, term) => n * term.value * (term.coefficient ?? 1), 1); break;
    case "breakpointTable":
      if (terms.length !== 1) planError("TransformFailed");
      result = interpolate(terms[0].value, points);
      break;
    default: planError("TransformFailed");
  }
  if (transform.exp10) result = 10 ** result;
  if (!Number.isFinite(result)) planError("TransformFailed");
  return result;
}

function addVirtualInputs(recipe, consumed) {
  for (const [index, spec] of Object.entries<any>(recipe.virtualInputs || {})) {
    const terms = spec.members.map(member => consumed.get(member));
    const sumQuantity = terms.reduce((sum, term) => sum + term.quantity, 0);
    const values = terms.map(term => term.properties[spec.propertyID]);
    let result: number;
    switch (spec.reduce) {
      case "sum": result = values.reduce((a, b) => a + b, 0); break;
      case "min": result = Math.min(...values); break;
      case "max": result = Math.max(...values); break;
      case "average": result = terms.reduce((sum, term) => sum + term.properties[spec.propertyID] * term.quantity, 0) / sumQuantity; break;
      default: planError("TransformFailed");
    }
    consumed.set(Number(index), { quantity: sumQuantity, properties: { [spec.propertyID]: result } });
  }
}

function applyOptionalInput(catalog, recipe, rawItemID, resolveItem, used: Set<number>, multiplier: number, outputs) {
  let itemID: number | null;
  try {
    itemID = readOptionalProductionSelection(rawItemID);
  } catch {
    inputError("ItemNotFound");
  }
  if (itemID === null) return null;
  const definition = getOptionalProductionDefinition("chemistry", recipe.recipe_id);
  if (!definition) inputError("SlotMismatch");
  const member = resolveMember(catalog, itemID, resolveItem, used);
  const choice = definition.choices.find(row => row.type_id === member.type_id);
  const stock = optionalInputStackQuantity(catalog, member.item);
  if (!choice || !stock) inputError("SlotMismatch");
  const quantity = Math.ceil(choice.quantity_per_run * multiplier);
  if (!Number.isSafeInteger(quantity) || quantity <= 0 || quantity > stock) inputError("NotEnoughMaterial");

  const outputIndex = recipe.outputs.find(row => row.typeID === definition.output_type_id)?.index;
  const output = outputs[outputIndex];
  if (!output) planError("NothingProduced");
  const { properties, stat } = applyOptionalProductionChoice(definition, choice, output.properties);
  const bounds = catalog.propertyRanges[output.type_id]?.[definition.property_id];
  if (!bounds || !inside(properties[definition.property_id], bounds.min, bounds.max)) planError("OutputOutOfRange");
  output.properties = properties;
  return {
    consumption: { itemID, typeID: member.type_id, quantity, plainStack: true,
      expected: { locationID: member.item.locationID, flagID: member.item.flagID } },
    frozen: { outputIndex, quantityPerRun: choice.quantity_per_run },
    preview: { item_id: itemID, type_id: member.type_id, quantity, stat },
  };
}

function applyOptionalSlots(catalog, recipe, selections, enabledModuleIDs, resolveItem, multiplier, outputs,
  consumptions: Consumption[]) {
  if (!selections.length) return null;
  if (selections.length > enabledModuleIDs.length) inputError("SlotMismatch");
  const availableModules = new Set(enabledModuleIDs);
  const charges = new Map(consumptions.map(entry => [entry.itemID, entry]));
  const refunds = new Map();
  const materials = [], preview = [];
  for (const selection of selections) {
    const { module_item_id: rawModuleID, item_id: rawItemID, quantity: rawQuantity } = selection ?? {};
    let moduleID: number, itemID: number;
    try {
      moduleID = readOptionalProductionSelection(rawModuleID);
      itemID = readOptionalProductionSelection(rawItemID);
    } catch {
      inputError("SlotMismatch");
    }
    if (!availableModules.delete(moduleID) || !itemID) inputError("SlotMismatch");
    const item = resolveItem(itemID)?.item;
    if (!item || item.itemID !== itemID) inputError("ItemNotFound");
    const material = optionalInputMaterial(catalog, item);
    if (!material) inputError("SlotMismatch");
    const { type_id, quantity_kind, properties } = material;
    const scale = quantity_kind === "continuous" ? UNIT_SCALE : 1;
    const steps = typeof rawQuantity === "number" || typeof rawQuantity === "bigint"
      ? quantitySteps(Number(rawQuantity), quantity_kind) : 0;
    const previous = charges.get(itemID);
    const total = steps + (previous ? quantitySteps(previous.quantity, quantity_kind) : 0);
    if (!steps || total > quantitySteps(material.quantity, quantity_kind)) inputError("NotEnoughMaterial");

    if (previous) previous.quantity = total / scale;
    else {
      const debit: Consumption = { itemID, typeID: type_id, quantity: steps / scale,
        plainStack: !item.chemistryVariant && (quantity_kind === "discrete" || steps % scale === 0),
        ...(item.singleton && !item.chemistryVariant ? { allowSingleton: true } : {}),
        expected: { locationID: item.locationID, flagID: item.flagID } };
      consumptions.push(debit);
      charges.set(itemID, debit);
    }
    if (previous?.plainStack && total % scale !== 0) previous.plainStack = false;
    const refund = refunds.get(itemID) ?? { itemID, typeID: type_id, quantityKind: quantity_kind, steps: 0,
      properties, variant: item.chemistryVariant && structuredClone(item.chemistryVariant),
      singleton: item.singleton && !item.chemistryVariant ? structuredClone(item) : undefined };
    refund.steps += steps;
    refunds.set(itemID, refund);
    materials.push({ moduleID, quantity: steps / scale, properties });
    preview.push({ module_item_id: moduleID, item_id: itemID, type_id, quantity: steps / scale, quantity_kind });
  }

  const definition = getOptionalProductionDefinition("chemistry", recipe.recipe_id);
  const outputIndex = definition && recipe.outputs.find(row => row.typeID === definition.output_type_id)?.index;
  const output = outputs[outputIndex];
  let stat = null;
  if (output) {
    const effect = applyOptionalInputEffects(definition, output.properties,
      materials.sort((a, b) => a.moduleID - b.moduleID), multiplier);
    if (effect.stat) {
      const bounds = catalog.propertyRanges[output.type_id]?.[definition.property_id];
      if (!bounds || !inside(effect.properties[definition.property_id], bounds.min, bounds.max)) planError("OutputOutOfRange");
      output.properties = effect.properties;
      stat = effect.stat;
    }
  }
  return { preview: preview.sort((a, b) => a.module_item_id - b.module_item_id), stats: stat ? [stat] : [],
    frozen: { outputIndex: stat ? outputIndex : null, debits: [...refunds.values()] } };
}

function preparePlan(catalog, { recipeID, facilityTypeID, inputs, multiplier: requested, resolveItem, wholeUnitStack = null,
  optionalInputItemID = null, optionalInputSlots = null, optionalInputModuleIDs = [], resolveOptionalItem = resolveItem }) {
  const recipe = catalog.recipes.find(r => r.recipe_id === Number(recipeID));
  if (!recipe) reject("DigitalChemistryError_RecipeNotFound");
  const facility = catalog.facilities[facilityTypeID];
  if (!facility) reject("DigitalChemistryFacilityError_NotAFacility");
  const cap = facility[recipe.recipe_id];
  if (!Object.hasOwn(facility, recipe.recipe_id)) reject("DigitalChemistryFacilityError_RecipeNotAtFacility");
  const used = new Set<number>();
  const slots = resolveSlots(catalog, recipe, inputs, resolveItem, used);
  const discrete = [...slots.values()].some(slot => slot.kind === "discrete") ||
    recipe.outputs.some(output => quantityKind(catalog, output.typeID) === "discrete");
  const ratios = recipe.inputs.map(input => {
    const available = slots.get(input.index).available;
    return discrete ? Math.floor(roundDiscrete(available * UNIT_SCALE) / Math.max(1, roundDiscrete(input.quantity * UNIT_SCALE))) :
      available / input.quantity;
  });
  const maximum = Math.min(cap, ...ratios);
  if (!(maximum > 0) || !Number.isFinite(maximum)) inputError("NotEnoughMaterial");
  let multiplier = maximum;
  if (requested != null) {
    if (typeof requested !== "number" && typeof requested !== "bigint") planError("MultiplierOutOfRange");
    multiplier = discrete ? Math.floor(Number(requested)) : Number(requested);
    if (!(multiplier > 0 && multiplier <= maximum)) planError("MultiplierOutOfRange");
  }
  const consumed = new Map<number, {quantity: number; properties: Properties}>();
  const consumptions: Consumption[] = [];
  const inputPlan = {};
  for (const input of recipe.inputs) {
    const slot = slots.get(input.index);
    const quantity = input.quantity * multiplier;
    const wholeUnitDebit = wholeUnitStack && slot.kind === "continuous" && Number.isSafeInteger(quantity) &&
      slot.members.some(member => wholeUnitStack(member.item)) &&
      slot.members.every(member => Number.isSafeInteger(member.quantity));
    const draws = apportion(quantity, slot.members, wholeUnitDebit ? "discrete" : slot.kind);
    consumed.set(input.index, { quantity, properties: slot.properties });
    inputPlan[input.index] = { consumed: quantity, remainder: Math.max(0, slot.available - quantity),
      type_id: slot.typeID, quantity_kind: slot.kind, properties: slot.properties };
    slot.members.forEach((member, i) => {
      if (draws[i] > 0) consumptions.push({ slotIndex: input.index, itemID: member.item.itemID, typeID: slot.typeID, quantity: draws[i],
        expected: { locationID: member.item.locationID, flagID: member.item.flagID }, properties: member.properties });
    });
  }
  addVirtualInputs(recipe, consumed);
  const outputs = {}, skipped_outputs = [];
  for (const output of recipe.outputs) {
    const atOutput = row => row.outputIndex === output.index;
    const yieldValue = output.yieldOp ? evaluate({ op: output.yieldOp, linearConstant: output.yieldLinearConstant },
      recipe.yieldSources.filter(atOutput), recipe.yieldBreakpoints.filter(atOutput), consumed) : 1;
    if (yieldValue < -1e-9 || yieldValue > 1 + 1e-9) planError("YieldOutOfRange");
    const raw = output.quantity * multiplier * yieldValue;
    const quantity = quantityKind(catalog, output.typeID) === "continuous" ? floorToRealUnits(raw) : roundDiscrete(raw);
    if (!quantity) { skipped_outputs.push(output.index); continue; }
    const properties: Properties = {};
    const transforms = recipe.transforms.filter(atOutput);
    for (const [key, range] of Object.entries<any>(catalog.propertyRanges[output.typeID] || {})) {
      const propertyID = Number(key);
      const transform = transforms.find(t => t.propertyID === propertyID);
      if (!transform) planError("TransformMissing");
      const forProperty = t => atOutput(t) && t.propertyID === propertyID;
      const value = evaluate(transform, recipe.sources.filter(forProperty), recipe.breakpoints.filter(forProperty), consumed);
      if (!inside(value, range.min, range.max)) planError("OutputOutOfRange");
      properties[key] = value;
    }
    outputs[output.index] = { type_id: output.typeID, properties, quantity, yield: yieldValue };
  }
  if (!Object.keys(outputs).length) planError("NothingProduced");
  const optionalSlots = readOptionalInputSlots(optionalInputSlots);
  if (optionalSlots.length && optionalInputItemID != null) inputError("SlotMismatch");
  const optional = applyOptionalInput(catalog, recipe, optionalInputItemID, resolveOptionalItem, used, multiplier, outputs);
  if (optional) consumptions.push(optional.consumption);
  const selected = applyOptionalSlots(catalog, recipe, optionalSlots, optionalInputModuleIDs,
    resolveOptionalItem, multiplier, outputs, consumptions);
  return { consumptions, plan: { recipe_id: recipe.recipe_id, multiplier, max_multiplier: maximum,
    duration: recipe.duration * multiplier, inputs: inputPlan, outputs, skipped_outputs,
    ...(optional ? { optional_input: optional.preview } : {}),
    ...(selected ? { optional_inputs: selected.preview, optional_stats: selected.stats } : {}) },
    ...(optional || selected ? { optionalProduction: (selected ?? optional).frozen } : {}) };
}

module.exports = { preparePlan, defaultProperties, matchingTraits, isNeotype, getChemistryMaterialFacts, quantityKind, requiredInputMaterial,
  recipesAtFacility, roundDiscrete, floorToRealUnits, chemistryVariantID, optionalInputStackQuantity,
  optionalInputMaterial, readOptionalInputSlots };
