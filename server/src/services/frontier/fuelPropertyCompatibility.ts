const { usesFrontier3693609WireProfile } = require("../../space/destiny/stream/frontier3693609WireProfile");

const LEGACY_SHIP_FUEL_ATTRIBUTES = Object.freeze([
  Object.freeze([5607, "fuelEfficiency"]),
  Object.freeze([6123, "fuelThermalInefficiency"]),
  Object.freeze([6124, "fuelContainmentBurden"]),
  Object.freeze([6311, "fuelVolatility"]),
]);
const FRONTIER_3693609_SHIP_FUEL_ATTRIBUTES = Object.freeze([
  Object.freeze([6493, "fuelEfficiency"]),
  Object.freeze([6494, "fuelThermalInefficiency"]),
  Object.freeze([6495, "fuelContainmentBurden"]),
  Object.freeze([6496, "fuelVolatility"]),
]);

// Exact369 fuel items retain attributes 5607/6123/6124/6311. The ship's FIFO
// head properties are separate attributes, consumed as shipFuelImpulse and
// the other shipFuel* fields by ActiveShipFuelTank and CreationDogmaItem.
function getShipFuelPropertyAttributeEntries(options: Record<string, any> = {}) {
  return usesFrontier3693609WireProfile(options)
    ? FRONTIER_3693609_SHIP_FUEL_ATTRIBUTES
    : LEGACY_SHIP_FUEL_ATTRIBUTES;
}

module.exports = { getShipFuelPropertyAttributeEntries };
