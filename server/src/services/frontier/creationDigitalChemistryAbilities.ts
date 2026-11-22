const config = require("../../config");
const { registerCreationTypeAbilityHandler } = require("./creationAbilityRuntime");
const { getDigitalChemistry3712181Runtime } = require("./digitalChemistry3712181Runtime");
const { nativeChemistry3712181Value, throwChemistryError } = require("./digitalChemistryService");

// CreationModuleClientFacility reads these result keys. Start reads the job
// fields directly from the ability result alongside Creation's server_time.
const actions = {
  list_recipes: facility => ({ recipes: facility.listRecipes() }),
  preview: (facility, args) => ({ plan: facility.preview(args.recipe_id, args.input_item_ids, args.requested_multiplier) }),
  start: (facility, args) => facility.start(args.recipe_id, args.input_item_ids, args.requested_multiplier,
    args.destination_id, args.destination_flag_id),
  list_jobs: facility => ({ job: facility.getFacilityJob() }),
  discontinue: facility => ({ job: facility.discontinue() }),
  complete: (facility, args) => ({ completed: facility.complete(args.destination_id, args.destination_flag_id) }),
  jettison: facility => ({ can_id: facility.jettison() }),
};

function registerCreationDigitalChemistryAbilities() {
  if (config.clientCompatibilityProfile !== "frontier" || Number(config.clientBuild) !== 3712181) return;
  const catalog = require("./data/chemistry3712181.json");
  for (const type of catalog.types) {
    if (type.categoryID !== 7 || !catalog.facilities[type.typeID]) continue;
    for (const [name, action] of Object.entries(actions)) {
      registerCreationTypeAbilityHandler(type.typeID, "digital_chemistry_" + name, {
        execute({ session, moduleItemID, creationItem, kwargs }) {
          try {
            const facility = getDigitalChemistry3712181Runtime().forFacility(session, moduleItemID, creationItem.itemID);
            const wire = nativeChemistry3712181Value(action(facility, kwargs));
            return { success: true, data: Object.fromEntries(wire.entries) };
          } catch (error) {
            throwChemistryError(error);
          }
        },
      });
    }
  }
}

module.exports = { registerCreationDigitalChemistryAbilities };
