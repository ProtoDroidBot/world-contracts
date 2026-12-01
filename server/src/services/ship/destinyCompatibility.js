"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
function isFrontierProfile(compatibilityProfile) {
    return String(compatibilityProfile || "").trim().toLowerCase() === "frontier";
}
function buildDestinyConfigurationSettings(compatibilityProfile) {
    if (!isFrontierProfile(compatibilityProfile)) {
        return null;
    }
    return [
        false, // Separate ball IDs
        false, // Just-in-time collision structures
        false, // Convex collisions
    ];
}
function defersUndockBallparkStateUntilBeyonceBind(compatibilityProfile) {
    return isFrontierProfile(compatibilityProfile);
}
function requiresInitialBallparkBind(compatibilityProfile, clientBuild) {
    // These clients call GetFormations before assigning their local ballpark.
    const build = Number(clientBuild);
    return isFrontierProfile(compatibilityProfile) && [3693609, 3712181, 3767371].includes(build);
}
module.exports = {
    buildDestinyConfigurationSettings,
    defersUndockBallparkStateUntilBeyonceBind,
    requiresInitialBallparkBind,
    isFrontierProfile,
};
//# sourceMappingURL=destinyCompatibility.js.map