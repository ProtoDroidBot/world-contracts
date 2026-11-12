"use strict";

// The custom server strafing model is disabled for the exact 3693609 port
// while its motion behavior is investigated. Wire format support is separate.
function isCustomStrafingDisabled(runtimeConfig: Record<string, any> = {}) {
  const profile = runtimeConfig.clientCompatibilityProfile ?? runtimeConfig.compatibilityProfile;
  return String(profile || "").trim().toLowerCase() === "frontier" &&
    Number(runtimeConfig.clientBuild) === 3693609;
}

function isStrafeEnabledForProfile(runtimeConfig: Record<string, any> = {}) {
  return runtimeConfig.strafeEnabled !== false && !isCustomStrafingDisabled(runtimeConfig);
}

module.exports = { isCustomStrafingDisabled, isStrafeEnabledForProfile };
