const config = require("../../config");
const { registerCreationTypeAbilityHandler } = require("./creationAbilityRuntime");
const { getConfiguredDigitalChemistryRuntime } = require("./digitalChemistry3712181Runtime");
const { nativeChemistry3712181Value, nativeChemistry3767371Value, throwChemistryError } = require("./digitalChemistryService");
const { getHeavyCreationModules3712181 } = require("./heavyCreationModules3712181");

// CreationModuleClientFacility reads these result keys. Start reads the job
// fields directly from the ability result alongside Creation's server_time.
const actions = {
  list_recipes: facility => ({ recipes: facility.listRecipes() }),
  list_optional_inputs: (facility, args) => ({ optional_inputs: facility.listOptionalInputs(args.recipe_id) }),
  list_optional_input_slots: (facility, args) => ({ optional_input_slots: facility.listOptionalInputSlots(args.recipe_id) }),
  preview: (facility, args) => facility.previewFitted(args.recipe_id, args.input_item_ids, args.requested_multiplier,
    args.optional_input_item_id, args.optional_input_slots),
  start: (facility, args) => facility.start(args.recipe_id, args.input_item_ids, args.requested_multiplier,
    args.destination_id, args.destination_flag_id, args.optional_input_item_id, args.hardpoint_quote, args.optional_input_slots),
  list_jobs: facility => ({ job: facility.getFacilityJob() }),
  discontinue: facility => ({ job: facility.discontinue() }),
  complete(facility, args) {
    const result = facility.complete(args.destination_id, args.destination_flag_id);
    return result instanceof Promise ? result.then(completed => ({ completed })) : { completed: result };
  },
  jettison: facility => ({ can_id: facility.jettison() }),
};

function registerCreationDigitalChemistryAbilities() {
  const build = Number(config.clientBuild);
  if (config.clientCompatibilityProfile !== "frontier" || (build !== 3712181 && build !== 3767371)) return;
  const catalog = build === 3767371 ? require("./digitalChemistry3767371Catalog").chemistry3767371Catalog :
    require("./data/chemistry3712181.json");
  const toNative = build === 3767371 ? nativeChemistry3767371Value : nativeChemistry3712181Value;
  const moduleTypes = catalog.types.filter(type => type.categoryID === 7 && catalog.facilities[type.typeID]);
  for (const { typeID } of [...moduleTypes, ...getHeavyCreationModules3712181()]) {
    for (const [name, action] of Object.entries(actions)) {
      registerCreationTypeAbilityHandler(typeID, "digital_chemistry_" + name, {
        execute({ session, moduleItemID, creationItem, assemblyHostID, kwargs }) {
          const fittedHost = assemblyHostID === undefined
            ? creationItem.itemID
            : { assemblyID: assemblyHostID };
          const execute = () => {
            const facility = getConfiguredDigitalChemistryRuntime().forFacility(session, moduleItemID, fittedHost);
            const result = action(facility, kwargs);
            const toWire = value => {
              const wire = toNative(value);
              return { success: true, data: Object.fromEntries(wire.entries) };
            };
            return result instanceof Promise ? result.then(toWire) : toWire(result);
          };
          const reject = error => throwChemistryError(["ASSEMBLY_STATE_PENDING", "ASSEMBLY_STATE_UNAVAILABLE"].includes(error?.code)
            ? { code: "DigitalChemistryFacilityError_FacilityOffline" }
            : error);
          try {
            // Fitted starts and withdrawals can include Smart Storage. Their
            // runtime acquires the host and every touched storage together.
            const result = assemblyHostID === undefined || name === "start" || name === "complete"
              ? execute() : require("./smartAssemblyFittingRuntime").runWithSmartAssemblyFittingState(assemblyHostID, execute);
            return result instanceof Promise ? result.catch(reject) : result;
          } catch (error) {
            return reject(error);
          }
        },
      });
    }
  }
}

module.exports = { registerCreationDigitalChemistryAbilities };
