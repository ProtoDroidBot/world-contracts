"use strict";

// Recovered from the exact _destiny.pyd field table (RVA 0x15d6570), stream
// reader (RVA 0x31fd30) and native Ballpark constructor getters. These values
// deliberately follow the native defaults, not the navigation UI fallbacks.
// Receipt: docs/client-builds/E6C7mc-Stillness-3693609/destiny-native-evidence.json
const FRONTIER_3693609_NATIVE_SHA256 = "5367befd73c9bcaddb7c2471fee2a3e87d8d87d58a5ac95df70c84fc0b87f780";
const FRONTIER_3693609_STATE_HEADER_BYTES = 141;
const FRONTIER_3693609_REPLICATED_GLOBALS = Object.freeze(([
  ["maxBankAngle", 1.5009831567151233],
  ["bankAgility", 1],
  ["relevelAgility", 1],
  ["manualStopTimescale", 0.53],
  ["bankGain", 1],
  ["strafeOnsetTimescale", 0],
  ["bankTurnTimescale", 0.4],
  ["bankReleaseTimescale", 0.4],
  ["bankLandingTimescale", 0],
  ["brakeForwardScale", 1],
  ["brakeLateralScale", 1],
  ["brakeOnsetTimescale", 0],
] as Array<[string, number]>).map(entry => Object.freeze(entry)));

function isFrontierClient(options: Record<string, any>) {
  return String(options.compatibilityProfile || "").trim().toLowerCase() === "frontier";
}

// Retain the 3693609 selection for callers with behavior specific to that build.
function usesFrontier3693609WireProfile(options: Record<string, any> = {}) {
  return isFrontierClient(options) && Number(options.clientBuild) === 3693609;
}

// The 3712181 native reader uses the same replicated field registry and
// frame parameters, including the constructor defaults and mode trailers.
// Both native Ballpark APIs also take the same tuple for strafing thrust.
function usesFrontierNativeDestinyWireProfile(options: Record<string, any> = {}) {
  const build = Number(options.clientBuild);
  return isFrontierClient(options) && (build === 3693609 || build === 3712181);
}

function writeFrontier3693609StateExtension(buffer) {
  if (!Buffer.isBuffer(buffer) || buffer.length < FRONTIER_3693609_STATE_HEADER_BYTES) {
    throw new TypeError("3693609 Destiny state header requires 141 bytes");
  }
  buffer.writeInt32LE(1, 41); // Native autoBankEnabled is a 4-byte bool.
  FRONTIER_3693609_REPLICATED_GLOBALS.forEach(([, value], index) => {
    buffer.writeDoubleLE(value, 45 + index * 8);
  });
}

module.exports = {
  FRONTIER_3693609_NATIVE_SHA256,
  FRONTIER_3693609_STATE_HEADER_BYTES,
  FRONTIER_3693609_REPLICATED_GLOBALS,
  usesFrontier3693609WireProfile,
  usesFrontierNativeDestinyWireProfile,
  writeFrontier3693609StateExtension,
};
