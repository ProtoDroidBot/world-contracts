function getRemoteRepair3712181Data() {
  const config = require("../../config");
  if (config.clientCompatibilityProfile !== "frontier" || Number(config.clientBuild) !== 3712181) return null;
  return require("./data/remoteRepair3712181.json");
}

// Supply the same type, effect and modifier records to fitting, Godma priming
// and the beam. A configured static store can still supply all other types.
function addRemoteRepairDogma(payload) {
  const repair = getRemoteRepair3712181Data();
  if (!repair) return payload;
  const charge = repair.charge;
  const effects = [repair.onlineEffect, repair.effect, ...charge.effects];
  return {
    ...payload,
    typesByTypeID: {
      ...payload?.typesByTypeID,
      ...repair.fittingDogma,
      [repair.typeID]: { typeID: repair.typeID, attributes: repair.attributes, effectEntries: [
        { effectID: repair.onlineEffect.effectID, isDefault: 0 },
        { effectID: repair.effect.effectID, isDefault: 1 },
      ] },
      [charge.typeID]: { typeID: charge.typeID, attributes: charge.attributes,
        effectEntries: charge.effects.map(effect => ({ effectID: effect.effectID, isDefault: 0 })) },
    },
    attributeTypesByID: { ...payload?.attributeTypesByID, ...repair.attributeDefinitions },
    effectTypesByID: { ...payload?.effectTypesByID, ...repair.fittingEffects,
      ...Object.fromEntries(effects.map(effect => [effect.effectID, effect])) },
  };
}

module.exports = { getRemoteRepair3712181Data, addRemoteRepairDogma };
