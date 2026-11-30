export function isSmartNetworkResourcePilotEnabled(): boolean {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3712181 &&
    process.env.EVEJS_FRONTIER_SMART_NETWORK_RESOURCE_PILOT === "1";
}

export function isSmartNetworkResourceRecipient(assembly): boolean {
  return assembly?.typeID === 87119 && isSmartNetworkResourcePilotEnabled();
}
