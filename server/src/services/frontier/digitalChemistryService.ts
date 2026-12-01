"use strict";
const BaseService = require("../baseService");
const { buildDict, buildList } = require("../_shared/serviceHelpers");
const { MachoWrappedException, buildWrappedObjectPayload } = require("../../common/machoErrors");
const { getDigitalChemistryRuntime } = require("./digitalChemistryRuntime");
const { getDigitalChemistry3712181Runtime, getDigitalChemistry3767371Runtime } = require("./digitalChemistry3712181Runtime");
const { chemistry3767371Catalog } = require("./digitalChemistry3767371Catalog");
const { isRaspBerth3767371Profile } = require("./raspBerth3767371");
const { quantityKind } = require("./digitalChemistry3712181Plan");
const retail3712181Catalog = require("./data/chemistry3712181.json");
const TARGET_LANE_ARITIES = {
  getFacilityJob: 0, discontinue: 0, jettison: 0, preview: 3, start: 3, complete: 2,
  listOptionalInputs: 1, previewWithOptionalInputs: 4, startWithOptionalInputs: 4,
  listOptionalInputSlots: 1, previewWithOptionalInputSlots: 4, startWithOptionalInputSlots: 4,
};
const TARGET_3767371_ACTIONS = new Set([
  "listRecipes", "preview", "start", "getJobLanes", "getFacilityJob", "discontinue", "complete",
]);
function native(value, key = "", catalog = null) {
  if (value == null) return null;
  if (["start_time", "end_time", "completed_time", "discontinued_time"].includes(key)) return BigInt(value);
  if (Array.isArray(value)) return buildList(value.map(entry => native(entry, "", catalog)));
  if (typeof value === "object") return buildDict(Object.entries(value).map(([k, v]) => {
    const numericKey = /^[0-9]+$/.test(k) ? Number(k) : k;
    if (catalog && k === "state" && v === 3 && Number.isSafeInteger(value.recipe_job_id)) {
      // The facility controller hides COMPLETING jobs. It offers Withdraw for
      // an in-flight job at its end time, so keep the previous visible state
      // until the server has actually delivered the outputs.
      return [numericKey, value.discontinued_time == null ? 1 : 2];
    }
    if (catalog && typeof v === "number" && (k === "quantity" || k === "consumed" || k === "remainder")) {
      // outputs_for_runs distinguishes discrete integers from Python floats,
      // including continuous outputs whose current quantity is a whole number.
      const kind = value.quantity_kind ?? (value.type_id == null ? null :
        quantityKind(catalog, value.type_id));
      if (kind === "continuous") return [numericKey, { type: "real", value: v }];
    }
    return [numericKey, native(v, k, catalog)];
  }));
  return value;
}
function reasonFor(error) {
  const reasons = { RECIPE_NOT_FOUND: "DigitalChemistryError_RecipeNotFound", INPUT_NOT_ACCESSIBLE: "DigitalChemistryInputError_AccessDenied",
    INVALID_INPUT_SLOTS: "DigitalChemistryInputError_SlotMismatch", INSUFFICIENT_INPUTS: "DigitalChemistryInputError_NotEnoughMaterial",
    FRACTIONAL_CHEMISTRY_NOT_SUPPORTED: "DigitalChemistryPlanError_MultiplierOutOfRange", OUTPUT_PROPERTY_OUT_OF_RANGE: "DigitalChemistryPlanError_OutputOutOfRange",
    NOT_ENOUGH_CARGO_SPACE: "DigitalChemistryJobError_DestinationFull", DESTINATION_NOT_ACCESSIBLE: "DigitalChemistryInputError_AccessDenied",
    INVALID_DESTINATION: "DigitalChemistryJobError_DestinationRefused", SOURCE_ITEM_CHANGED: "DigitalChemistryInputError_MaterialChanged",
    INSUFFICIENT_ITEMS: "DigitalChemistryInputError_NotEnoughMaterial", SOURCE_ITEM_NOT_ACCESSIBLE: "DigitalChemistryInputError_AccessDenied" };
  const code = error?.code || error?.message;
  return /^DigitalChemistry(?:Input|Plan|Job|Facility)?Error_[A-Za-z]+$/.test(code)
    ? code : reasons[code] || "DigitalChemistryError_Generic";
}
function throwChemistryError(error) {
  const reason = reasonFor(error);
  const { required, free } = error?.details ?? {};
  const details = buildDict(reason === "DigitalChemistryJobError_DestinationFull" &&
    Number.isFinite(required) && required >= 0 && Number.isFinite(free) && free >= 0
    ? [["required", required], ["free", free]] : []);
  const payload = buildWrappedObjectPayload("frontier.digitalchemistry.common.errors.DigitalChemistryError",
    [reason, details], { msg: reason, dict: details });
  throw Object.assign(new MachoWrappedException(payload, reason), { isClientVisible: true });
}
class DigitalChemistryService extends BaseService {
  declare runtime: any;
  constructor(runtime = null) {
    super("digitalChemistry");
    this.runtime = runtime;
    // Service registration re-arms persisted job timers on server startup.
    if (!runtime && this.targetBuild()) {
      if (isRaspBerth3767371Profile()) getDigitalChemistry3767371Runtime();
      else getDigitalChemistry3712181Runtime();
    }
  }
  targetBuild() {
    if (this.runtime) return typeof this.runtime.forFacility === "function";
    const config = require("../../config");
    return isRaspBerth3767371Profile(config) ||
      (config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3712181);
  }
  invoke(action, args, session) {
    try {
      const target3767371 = isRaspBerth3767371Profile();
      if (target3767371 || this.targetBuild()) {
        if (action === "getJobs") return null;
        if (target3767371 && !TARGET_3767371_ACTIONS.has(action)) {
          if (action === "listOptionalInputs" || action === "listOptionalInputSlots") return null;
          if (action === "jettison") throw new Error("DigitalChemistryJobError_DestinationRefused");
          throw new Error("DigitalChemistryFacilityError_NotAFacility");
        }
        const [facilityID, ...parameters] = args;
        const laneArity = TARGET_LANE_ARITIES[action];
        const acceptsLane = laneArity !== undefined;
        const maxParameters = action === "getStorageInventory" ? 1 : acceptsLane ? laneArity + 1 : 0;
        if (parameters.length > maxParameters) throw new Error("DigitalChemistryError_Generic");
        const laneID = acceptsLane && parameters.length === laneArity + 1 ? parameters.pop() : 1;
        const runtime = this.runtime || (target3767371 ? getDigitalChemistry3767371Runtime() : getDigitalChemistry3712181Runtime());
        const facility = runtime.forFacility(session, facilityID, null, laneID);
        const result = facility[action](...parameters);
        const catalog = target3767371 ? chemistry3767371Catalog : retail3712181Catalog;
        return result instanceof Promise
          ? result.then(value => native(value, "", catalog)).catch(throwChemistryError)
          : native(result, "", catalog);
      }
      const runtime = this.runtime || getDigitalChemistryRuntime();
      if (action === "listRecipes") return native(runtime.listRecipes());
      return typeof runtime[action] === "function" ? native(runtime[action](session, ...args)) : null;
    }
    catch (error) { return throwChemistryError(error); }
  }
  Handle_list_recipes(args = [], session = null) { return this.invoke("listRecipes", args, session); }
  Handle_preview(args, session) { return this.invoke("preview", args, session); }
  Handle_start(args, session) { return this.invoke("start", args, session); }
  Handle_list_optional_inputs(args, session) { return this.invoke("listOptionalInputs", args, session); }
  Handle_preview_with_optional_inputs(args, session) { return this.invoke("previewWithOptionalInputs", args, session); }
  Handle_start_with_optional_inputs(args, session) { return this.invoke("startWithOptionalInputs", args, session); }
  Handle_list_optional_input_slots(args, session) { return this.invoke("listOptionalInputSlots", args, session); }
  Handle_preview_with_optional_input_slots(args, session) { return this.invoke("previewWithOptionalInputSlots", args, session); }
  Handle_start_with_optional_input_slots(args, session) { return this.invoke("startWithOptionalInputSlots", args, session); }
  Handle_get_jobs(args, session) { return this.invoke("getJobs", [], session); }
  Handle_get_job_lanes(args, session) { return this.invoke("getJobLanes", args, session); }
  Handle_get_storage_inventory(args, session) { return this.invoke("getStorageInventory", args, session); }
  Handle_discontinue(args, session) { return this.invoke("discontinue", args, session); }
  Handle_get_facility_job(args, session) { return this.invoke("getFacilityJob", args, session); }
  Handle_complete(args, session) { return this.invoke("complete", args, session); }
  Handle_jettison(args, session) { return this.invoke("jettison", args, session); }
}
module.exports = DigitalChemistryService;
module.exports.nativeChemistryValue = native;
module.exports.nativeChemistry3712181Value = value => native(value, "", retail3712181Catalog);
module.exports.nativeChemistry3767371Value = value => native(value, "", chemistry3767371Catalog);
module.exports.chemistryErrorReason = reasonFor;
module.exports.throwChemistryError = throwChemistryError;
