const LEGACY_SHIP_FUEL_ATTRIBUTES = Object.freeze([
  Object.freeze([5607, "fuelEfficiency"]),
  Object.freeze([6123, "fuelThermalInefficiency"]),
  Object.freeze([6124, "fuelContainmentBurden"]),
  Object.freeze([6311, "fuelVolatility"]),
]);
const NATIVE_SHIP_FUEL_ATTRIBUTES = Object.freeze([
  Object.freeze([6493, "fuelEfficiency"]),
  Object.freeze([6494, "fuelThermalInefficiency"]),
  Object.freeze([6495, "fuelContainmentBurden"]),
  Object.freeze([6496, "fuelVolatility"]),
]);

function usesNativeShipFuelPropertyAttributes(options: Record<string, any> = {}) {
  const build = Number(options.clientBuild);
  return String(options.compatibilityProfile || "").trim().toLowerCase() === "frontier" &&
    [3693609, 3712181, 3767371].includes(build);
}

// The supported native clients read the ship's FIFO head through the shipFuel* fields.
// Fuel items continue to use their own fuel attributes.
function getShipFuelPropertyAttributeEntries(options: Record<string, any> = {}) {
  return usesNativeShipFuelPropertyAttributes(options)
    ? NATIVE_SHIP_FUEL_ATTRIBUTES
    : LEGACY_SHIP_FUEL_ATTRIBUTES;
}

module.exports = { getShipFuelPropertyAttributeEntries, usesNativeShipFuelPropertyAttributes };
