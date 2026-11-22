"use strict";
const BaseService = require("../baseService");
const { buildDict, buildList } = require("../_shared/serviceHelpers");
const { MachoWrappedException, buildWrappedObjectPayload } = require("../../common/machoErrors");
const { getDigitalChemistryRuntime } = require("./digitalChemistryRuntime");
const { getDigitalChemistry3712181Runtime } = require("./digitalChemistry3712181Runtime");
function native(value, key = "", target = false) {
  if (value == null) return null;
  if (["start_time", "end_time", "completed_time", "discontinued_time"].includes(key)) return BigInt(value);
  if (Array.isArray(value)) return buildList(value.map(entry => native(entry, "", target)));
  if (typeof value === "object") return buildDict(Object.entries(value).map(([k, v]) => {
    const numericKey = /^[0-9]+$/.test(k) ? Number(k) : k;
    if (target && typeof v === "number" && (k === "quantity" || k === "consumed" || k === "remainder")) {
      // outputs_for_runs distinguishes discrete integers from Python floats,
      // including continuous outputs whose current quantity is a whole number.
      const kind = value.quantity_kind ?? (value.type_id == null ? null :
        require("./digitalChemistry3712181Plan").quantityKind(require("./data/chemistry3712181.json"), value.type_id));
      if (kind === "continuous") return [numericKey, { type: "real", value: v }];
    }
    return [numericKey, native(v, k, target)];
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
  const details = buildDict([]);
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
    if (!runtime && this.targetBuild()) this.runtime = getDigitalChemistry3712181Runtime();
  }
  targetBuild() {
    if (this.runtime) return typeof this.runtime.forFacility === "function";
    const config = require("../../config");
    return config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3712181;
  }
  invoke(action, args, session) {
    try {
      if (this.targetBuild()) {
        if (action === "getJobs") return null;
        const [facilityID, ...parameters] = args;
        const runtime = this.runtime || getDigitalChemistry3712181Runtime();
        const facility = runtime.forFacility(session, facilityID);
        const arities = { listRecipes: 0, getFacilityJob: 0, discontinue: 0, jettison: 0, preview: 3, start: 3, complete: 2 };
        if (parameters.length > arities[action]) throw new Error("DigitalChemistryError_Generic");
        return native(facility[action](...parameters), "", true);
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
  Handle_get_jobs(args, session) { return this.invoke("getJobs", [], session); }
  Handle_discontinue(args, session) { return this.invoke("discontinue", args, session); }
  Handle_get_facility_job(args, session) { return this.invoke("getFacilityJob", args, session); }
  Handle_complete(args, session) { return this.invoke("complete", args, session); }
  Handle_jettison(args, session) { return this.invoke("jettison", args, session); }
}
module.exports = DigitalChemistryService;
module.exports.nativeChemistryValue = native;
module.exports.nativeChemistry3712181Value = value => native(value, "", true);
module.exports.chemistryErrorReason = reasonFor;
module.exports.throwChemistryError = throwChemistryError;
