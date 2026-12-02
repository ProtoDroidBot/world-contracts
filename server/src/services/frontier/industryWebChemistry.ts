import { randomBytes } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { readIndustryWeb, resolveIndustryWebFacility } from "./industryWebRead";

const inventory = require("../inventory/itemStore");
const REVIEW_LIFETIME_MS = 120_000;
const MAX_STACKS_PER_SLOT = 64;
const MAX_INPUT_SLOTS = 32;

type RecipeSelection = { laneID: number; recipeID: number; multiplier: number; inputs: Record<string, number[]> };
type RecipeReview = {
  id: string;
  facilityID: number;
  shipID: number;
  expiresAt: number;
  selection: RecipeSelection;
  plan: unknown;
  consumptions: unknown;
};

const reviews = new WeakMap<object, RecipeReview>();
const recipeErrors = {
  DigitalChemistryFacilityError_FacilityOffline: "Bring the facility online in Digital Chemistry mode before starting a recipe.",
  DigitalChemistryFacilityError_FacilityBusy: "Choose a job lane without a current Chemistry job.",
  DigitalChemistryFacilityError_InvalidJobLane: "Choose an available Chemistry job lane.",
  DigitalChemistryFacilityError_RecipeNotAtFacility: "This recipe is unavailable at the selected facility.",
  DigitalChemistryError_RecipeNotFound: "The selected recipe is unavailable.",
  DigitalChemistryInputError_NotEnoughMaterial: "Choose cargo stacks with enough materials for the recipe.",
  DigitalChemistryInputError_SlotMismatch: "The selected materials do not meet the recipe input requirements.",
  DigitalChemistryInputError_SlotEmpty: "Assign cargo to every recipe input slot.",
  DigitalChemistryInputError_MixedTypes: "Use a single material type per recipe input slot.",
  DigitalChemistryInputError_DuplicateItem: "Assign each cargo stack to a single recipe input slot.",
  DigitalChemistryInputError_Singleton: "Choose material stacks or Chemistry variants from active ship cargo.",
  DigitalChemistryInputError_MaterialChanged: "Cargo changed. Refresh and preview the recipe again.",
  DigitalChemistryPlanError_MultiplierOutOfRange: "Choose a multiplier supported by the facility and available cargo.",
  DigitalChemistryPlanError_OutputOutOfRange: "The chosen materials produce a result outside the recipe limits.",
  DigitalChemistryPlanError_NothingProduced: "The chosen materials and multiplier produce no outputs.",
};

function refuse(code: string, message: string): never {
  throw Object.assign(new Error(message), { code });
}

function requireNewReview(): never {
  refuse("INDUSTRY_RECIPE_REVIEW_REQUIRED", "Preview and review the current recipe and cargo before starting.");
}

function recipeFailure(error): never {
  const code = error?.code;
  if (typeof code === "string" && Object.hasOwn(recipeErrors, code)) {
    refuse("INDUSTRY_RECIPE_UNAVAILABLE", recipeErrors[code]);
  }
  if (typeof code === "string" && /^DigitalChemistry\w*Error_/.test(code)) {
    refuse("INDUSTRY_RECIPE_UNAVAILABLE", "The facility or selected cargo could not be used for this recipe. Refresh their current state and try again.");
  }
  throw error;
}

function exactID(value: unknown) {
  return typeof value === "string" && /^[1-9]\d{0,15}$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : 0;
}

function parseSelection(fields): RecipeSelection {
  const { laneID, recipeID: rawRecipeID, requestedMultiplier: multiplier, inputItems } = fields;
  const recipeID = exactID(rawRecipeID);
  if (!Number.isSafeInteger(laneID) || laneID < 1 || !recipeID || !Number.isFinite(multiplier) || multiplier <= 0 ||
      !inputItems || typeof inputItems !== "object" || Array.isArray(inputItems)) {
    refuse("INDUSTRY_RECIPE_INVALID", "Choose a Chemistry lane, recipe, multiplier, and input cargo stacks.");
  }
  const entries = Object.entries(inputItems);
  if (entries.length > MAX_INPUT_SLOTS) refuse("INDUSTRY_RECIPE_INVALID", "Too many Chemistry input slots were selected.");
  const inputs = Object.fromEntries(entries.map(([slot, rawIDs]) => {
    if (!/^(?:0|[1-9]\d?)$/.test(slot) || !Array.isArray(rawIDs) || !rawIDs.length || rawIDs.length > MAX_STACKS_PER_SLOT) {
      refuse("INDUSTRY_RECIPE_INVALID", "Use valid Chemistry input slots with physical cargo stack IDs.");
    }
    const ids = rawIDs.map(exactID);
    if (ids.includes(0)) refuse("INDUSTRY_RECIPE_INVALID", "Use exact decimal cargo stack IDs.");
    return [slot, ids];
  }));
  return { laneID, recipeID, multiplier, inputs };
}

function getChemistryFacility(session, facilityID: number, laneID: number) {
  const { item, online } = resolveIndustryWebFacility(session, facilityID);
  const { admits3767371Work, getDigitalChemistry3767371Runtime } = require("./digitalChemistry3712181Runtime");
  if (!online || !admits3767371Work(item.typeID, item)) {
    refuse("INDUSTRY_RECIPE_UNAVAILABLE", recipeErrors.DigitalChemistryFacilityError_FacilityOffline);
  }
  return getDigitalChemistry3767371Runtime().forFacility(session, facilityID, null, laneID);
}

function checkShipCargo(session, shipID: number, inputs: RecipeSelection["inputs"]) {
  if (Number(session._space?.shipID) !== shipID) requireNewReview();
  const ownerID = Number(session.characterID || session.charid);
  for (const id of Object.values(inputs).flat()) {
    const item = inventory.findItemById(id, { readOnly: true });
    if (!item || item.ownerID !== ownerID || item.locationID !== shipID || item.flagID !== inventory.ITEM_FLAGS.CARGO_HOLD) {
      refuse("INDUSTRY_RECIPE_UNAVAILABLE", "Choose input stacks from your active ship’s cargo.");
    }
  }
}

function publicRecipePreview(plan) {
  const slots = rows => Object.fromEntries(Object.entries<any>(rows).map(([index, row]) =>
    [index, { ...row, type_id: String(row.type_id) }]));
  return { ...plan, recipe_id: String(plan.recipe_id), inputs: slots(plan.inputs), outputs: slots(plan.outputs) };
}

export function previewIndustryWebChemistry(session, facilityID: number, fields) {
  const selection = parseSelection(fields);
  const { laneID, recipeID, inputs, multiplier } = selection;
  const shipID = Number(session._space?.shipID);
  try {
    const facility = getChemistryFacility(session, facilityID, laneID);
    checkShipCargo(session, shipID, inputs);
    const { plan, consumptions } = facility.previewReviewedStart(recipeID, inputs, multiplier);
    if (plan.multiplier !== multiplier) refuse("INDUSTRY_RECIPE_INVALID", "Use a whole multiplier for this recipe.");
    const id = randomBytes(16).toString("hex");
    reviews.set(session, { id, facilityID, shipID, expiresAt: Date.now() + REVIEW_LIFETIME_MS, selection, plan, consumptions });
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
  const { laneID, recipeID, inputs, multiplier } = review.selection;
  let job;
  try {
    const facility = getChemistryFacility(session, facilityID, laneID);
    checkShipCargo(session, review.shipID, inputs);
    job = await facility.startReviewed(recipeID, inputs, multiplier, ({ plan, consumptions }) => {
      resolveIndustryWebFacility(session, facilityID);
      checkShipCargo(session, review.shipID, inputs);
      if (review.expiresAt <= Date.now() || !isDeepStrictEqual(review.plan, plan) ||
          !isDeepStrictEqual(review.consumptions, consumptions)) requireNewReview();
    });
  } catch (error) {
    recipeFailure(error);
  }
  try {
    return { ...readIndustryWeb(session, facilityID), acknowledged: true, startedJobID: String(job.recipe_job_id) };
  } catch {
    refuse("INDUSTRY_RECIPE_START_UNCONFIRMED", "The recipe started but its updated facility status could not be read. Refresh the facility.");
  }
}
