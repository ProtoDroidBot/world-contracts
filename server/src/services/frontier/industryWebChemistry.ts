import { randomBytes } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { readIndustryWeb, resolveIndustryWebFacility } from "./industryWebRead";

const inventory = require("../inventory/itemStore");
const REVIEW_LIFETIME_MS = 120_000;
const MAX_STACKS_PER_SLOT = 64;
const MAX_INPUT_SLOTS = 32;

type OptionalInput = { module_item_id: number; item_id: number; quantity: number };
type RecipeSelection = {
  laneID: number;
  recipeID: number;
  multiplier: number;
  inputs: Record<string, number[]>;
  optionalInputs: OptionalInput[];
};
type StackSource = { locationID: number; flagID: number };
type RecipeReview = {
  id: string;
  facilityID: number;
  shipID: number;
  expiresAt: number;
  selection: RecipeSelection;
  sources: Map<number, StackSource>;
  prepared: { plan: unknown; consumptions: unknown; optionalProduction?: unknown };
};

const reviews = new WeakMap<object, RecipeReview>();
const recipeErrors = {
  DigitalChemistryFacilityError_FacilityOffline: "Bring the facility online in Digital Chemistry mode before starting a recipe.",
  DigitalChemistryFacilityError_FacilityBusy: "Choose a job lane without a current Chemistry job.",
  DigitalChemistryFacilityError_InvalidJobLane: "Choose an available Chemistry job lane.",
  DigitalChemistryFacilityError_RecipeNotAtFacility: "This recipe is unavailable at the selected facility.",
  DigitalChemistryError_RecipeNotFound: "The selected recipe is unavailable.",
  DigitalChemistryInputError_NotEnoughMaterial: "Choose stacks with enough materials for the recipe.",
  DigitalChemistryInputError_AccessDenied: "Choose input stacks from inventories your pilot can use.",
  DigitalChemistryInputError_OutOfRange: "An input stack is out of range. Read nearby inputs and preview again.",
  DigitalChemistryInputError_SlotMismatch: "The selected materials do not meet the recipe input requirements.",
  DigitalChemistryInputError_SlotEmpty: "Assign materials to every recipe input slot.",
  DigitalChemistryInputError_MixedTypes: "Use a single material type per recipe input slot.",
  DigitalChemistryInputError_DuplicateItem: "Assign each stack to a single recipe input slot.",
  DigitalChemistryInputError_Singleton: "Choose material stacks or Chemistry variants.",
  DigitalChemistryInputError_MaterialChanged: "Input materials changed. Read nearby inputs and preview again.",
  DigitalChemistryPlanError_MultiplierOutOfRange: "Choose a multiplier supported by the facility and available materials.",
  DigitalChemistryPlanError_OutputOutOfRange: "The chosen materials produce a result outside the recipe limits.",
  DigitalChemistryPlanError_NothingProduced: "The chosen materials and multiplier produce no outputs.",
};

function refuse(code: string, message: string): never {
  throw Object.assign(new Error(message), { code });
}

function requireNewReview(): never {
  refuse("INDUSTRY_RECIPE_REVIEW_REQUIRED", "Preview and review the current recipe and input stacks before starting.");
}

function recipeFailure(error): never {
  const code = error?.code;
  if (typeof code === "string" && Object.hasOwn(recipeErrors, code)) {
    refuse("INDUSTRY_RECIPE_UNAVAILABLE", recipeErrors[code]);
  }
  if (typeof code === "string" && /^DigitalChemistry\w*Error_/.test(code)) {
    refuse("INDUSTRY_RECIPE_UNAVAILABLE", "The facility or selected inputs could not be used for this recipe. Refresh and try again.");
  }
  throw error;
}

function exactID(value: unknown) {
  return typeof value === "string" && /^[1-9]\d{0,15}$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : 0;
}

function parseOptionalInputs(value: unknown): OptionalInput[] {
  if (value === undefined) return [];
  if (!Array.isArray(value) || value.length > MAX_INPUT_SLOTS) {
    refuse("INDUSTRY_RECIPE_INVALID", "Provide optional inputs as a list of module, cargo stack, and quantity selections.");
  }
  return value.map(row => {
    const moduleID = exactID(row?.moduleItemID);
    const itemID = exactID(row?.itemID);
    const quantity = row?.quantity;
    if (!moduleID || !itemID || !Number.isFinite(quantity) || quantity <= 0 ||
        Object.keys(row).some(key => !["moduleItemID", "itemID", "quantity"].includes(key))) {
      refuse("INDUSTRY_RECIPE_INVALID", "Each optional input needs exact module and cargo stack IDs and a positive quantity.");
    }
    return { module_item_id: moduleID, item_id: itemID, quantity };
  });
}

function parseSelection(fields): RecipeSelection {
  const { laneID, recipeID: rawRecipeID, requestedMultiplier: multiplier, inputItems } = fields;
  const recipeID = exactID(rawRecipeID);
  if (!Number.isSafeInteger(laneID) || laneID < 1 || !recipeID || !Number.isFinite(multiplier) || multiplier <= 0 ||
      !inputItems || typeof inputItems !== "object" || Array.isArray(inputItems)) {
    refuse("INDUSTRY_RECIPE_INVALID", "Choose a Chemistry lane, recipe, multiplier, and input stacks.");
  }
  const entries = Object.entries(inputItems);
  if (entries.length > MAX_INPUT_SLOTS) refuse("INDUSTRY_RECIPE_INVALID", "Too many Chemistry input slots were selected.");
  const inputs = Object.fromEntries(entries.map(([slot, rawIDs]) => {
    if (!/^(?:0|[1-9]\d?)$/.test(slot) || !Array.isArray(rawIDs) || !rawIDs.length || rawIDs.length > MAX_STACKS_PER_SLOT) {
      refuse("INDUSTRY_RECIPE_INVALID", "Use valid Chemistry input slots with physical stack IDs.");
    }
    const ids = rawIDs.map(exactID);
    if (ids.includes(0)) refuse("INDUSTRY_RECIPE_INVALID", "Use exact decimal stack IDs.");
    return [slot, ids];
  }));
  return { laneID, recipeID, multiplier, inputs, optionalInputs: parseOptionalInputs(fields.optionalInputs) };
}

function getChemistryFacility(session, facilityID: number, laneID: number) {
  const { item, online, visible } = resolveIndustryWebFacility(session, facilityID);
  const { admits3767371Work, getDigitalChemistry3767371Runtime } = require("./digitalChemistry3712181Runtime");
  if (!online || !admits3767371Work(item.typeID, item)) {
    refuse("INDUSTRY_RECIPE_UNAVAILABLE", recipeErrors.DigitalChemistryFacilityError_FacilityOffline);
  }
  return { facility: getDigitalChemistry3767371Runtime().forFacility(session, facilityID, null, laneID), visible };
}

function readSelectedSources(session, shipID: number, visible, { inputs, optionalInputs }: RecipeSelection) {
  if (Number(session._space?.shipID) !== shipID) requireNewReview();
  const ownerID = Number(session.characterID || session.charid);
  const locations = new Set(visible.map(entity => entity?.itemID));
  locations.add(shipID);
  const itemIDs = new Set([...Object.values(inputs).flat(), ...optionalInputs.map(row => row.item_id)]);
  const sources = new Map<number, StackSource>();
  for (const id of itemIDs) {
    const item = inventory.findItemById(id, { readOnly: true });
    if (!item || item.ownerID !== ownerID || !locations.has(item.locationID)) {
      refuse("INDUSTRY_RECIPE_UNAVAILABLE", "Choose input stacks from your pilot’s nearby inventories.");
    }
    sources.set(id, { locationID: item.locationID, flagID: item.flagID });
  }
  return sources;
}

function publicRecipePreview(plan) {
  const slots = rows => Object.fromEntries(Object.entries<any>(rows).map(([index, row]) =>
    [index, { ...row, type_id: String(row.type_id) }]));
  return { ...plan, recipe_id: String(plan.recipe_id), inputs: slots(plan.inputs), outputs: slots(plan.outputs),
    ...(plan.optional_inputs ? { optional_inputs: plan.optional_inputs.map(row => ({
      ...row, module_item_id: String(row.module_item_id), item_id: String(row.item_id), type_id: String(row.type_id),
    })) } : {}),
  };
}

export function previewIndustryWebChemistry(session, facilityID: number, fields) {
  const selection = parseSelection(fields);
  const { laneID, recipeID, inputs, multiplier, optionalInputs } = selection;
  const shipID = Number(session._space?.shipID);
  try {
    const { facility, visible } = getChemistryFacility(session, facilityID, laneID);
    const sources = readSelectedSources(session, shipID, visible, selection);
    const prepared = facility.previewReviewedStart(recipeID, inputs, multiplier, optionalInputs);
    const { plan } = prepared;
    if (plan.multiplier !== multiplier) refuse("INDUSTRY_RECIPE_INVALID", "Use a whole multiplier for this recipe.");
    const id = randomBytes(16).toString("hex");
    reviews.set(session, { id, facilityID, shipID, expiresAt: Date.now() + REVIEW_LIFETIME_MS, selection, sources, prepared });
    return { previewID: id, preview: publicRecipePreview(plan) };
  } catch (error) {
    recipeFailure(error);
  }
}

export async function startIndustryWebChemistry(session, facilityID: number, { previewID }) {
  if (typeof previewID !== "string" || !/^[a-f0-9]{32}$/.test(previewID)) {
    refuse("INDUSTRY_RECIPE_INVALID", "Provide the recipe preview ID.");
  }
  const review = reviews.get(session);
  if (!review || review.id !== previewID || review.facilityID !== facilityID || review.expiresAt <= Date.now()) requireNewReview();
  reviews.delete(session);
  const { laneID, recipeID, inputs, multiplier, optionalInputs } = review.selection;
  let job;
  try {
    const { facility, visible } = getChemistryFacility(session, facilityID, laneID);
    const checkSources = visible => {
      const current = readSelectedSources(session, review.shipID, visible, review.selection);
      if (!isDeepStrictEqual(review.sources, current)) requireNewReview();
    };
    checkSources(visible);
    job = await facility.startReviewed(recipeID, inputs, multiplier, ({ plan, consumptions, optionalProduction }) => {
      checkSources(resolveIndustryWebFacility(session, facilityID).visible);
      if (review.expiresAt <= Date.now() ||
          !isDeepStrictEqual(review.prepared, { plan, consumptions, optionalProduction })) requireNewReview();
    }, optionalInputs);
  } catch (error) {
    recipeFailure(error);
  }
  try {
    return { ...readIndustryWeb(session, facilityID), acknowledged: true, startedJobID: String(job.recipe_job_id) };
  } catch {
    refuse("INDUSTRY_RECIPE_START_UNCONFIRMED", "The recipe started but its updated facility status could not be read. Refresh the facility.");
  }
}
