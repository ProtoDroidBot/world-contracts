import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path = require("node:path");

const { validateCreationLayout } = require("./creationLayoutValidation");

const catalogText = readFileSync(path.join(__dirname, "data/smartAssemblyLayouts3712181.json"), "utf8")
  .replace(/\r\n/g, "\n");
const catalog = JSON.parse(catalogText);
// Clients can hash the same JSON file with LF line endings before parsing it.
const fingerprint = createHash("sha256").update(catalogText, "utf8").digest("hex");

type LayoutProfile = {
  clientBuild?: number;
  compatibilityProfile?: string;
};

type AssemblyLayoutState = {
  templateTypeID: number;
  modules?: unknown[];
  interiorPlacements?: unknown[];
  hardpoints?: unknown[];
};

export function getAuthoredSmartAssemblyLayout(assemblyTypeID: number, profile: LayoutProfile = {}) {
  const config = require("../../config");
  const build = Number(profile.clientBuild ?? config.clientBuild);
  const compatibilityProfile = profile.compatibilityProfile ?? config.clientCompatibilityProfile;
  if (build !== catalog.build || compatibilityProfile !== catalog.compatibilityProfile ||
      !Number.isSafeInteger(assemblyTypeID) || !Object.hasOwn(catalog.layouts, assemblyTypeID)) {
    return null;
  }
  return {
    ...structuredClone(catalog.layouts[assemblyTypeID]),
    version: catalog.version,
    build,
    fingerprint,
  };
}

export function validateAuthoredSmartAssemblyLayout(state: AssemblyLayoutState, profile: LayoutProfile = {}) {
  const layout = getAuthoredSmartAssemblyLayout(state?.templateTypeID, profile);
  return validateCreationLayout(state, layout?.template, {
    clientBuild: catalog.build,
    compatibilityProfile: catalog.compatibilityProfile,
    // Keep ship templates, modules and locators outside the assembly allowlist.
    getTemplate: () => null,
    getPart: (graphicID: number) => layout?.parts[graphicID] ?? null,
    getModule: (typeID: number) => layout?.modules[typeID] ?? null,
    getHardpointType: () => null,
  });
}
